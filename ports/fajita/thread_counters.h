/* A bounded list of local clients. Never emit comm, an executable path,
 * kernel symbols, input data, registers or command lines. */
#include <sys/stat.h>

enum thread_role { TH_HOME, TH_X, TH_BRIDGE, TH_UI, TH_PLAYER, TH_IME, TH_FIRST_APP };
static const char *const thread_exe[] = {
    "/usr/bin/meegotouchhome", "/usr/bin/Xvfb", "/bin/xbridge", "/usr/bin/sysuid",
    "/usr/bin/qmafw-dbus-wrapper", "/usr/bin/meego-im-uiserver",
    "/usr/bin/calc", "/usr/bin/notes", "/usr/bin/clock", "/usr/bin/organiser",
    "/usr/bin/fajita-settings", "/usr/bin/duicontrolpanel.launch", "/usr/bin/contacts",
    "/usr/bin/gallery", "/usr/bin/userguide", "/usr/bin/music-suite"
};
#define THREAD_ROLES ((int)(sizeof thread_exe / sizeof thread_exe[0]))

/* A lock can outlive a client. Confirm its numeric PID against the fixed
 * executable before reading counters. Refuse symlinks and special files. */
static int thread_pid(int role, const int known[5]) {
    int pid = 0;
    char path[128], buf[128];
    if (role < TH_IME)
        pid = known[role];
    else {
        if (role == TH_IME)
            snprintf(path, sizeof path, PERF_ROOT "/tmp/ime.pid");
        else
            snprintf(path, sizeof path, PERF_ROOT "/tmp/%s.lock", strrchr(thread_exe[role], '/') + 1);
        int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        if (fd < 0)
            return 0;
        struct stat st;
        int n = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size < 24 ? read(fd, buf, 24) : -1;
        close(fd);
        if (n <= 0 || n != st.st_size || memchr(buf, 0, n))
            return 0;
        /* session.h writes the IME PID without the invoker lock's newline. */
        if (buf[n-1] == '\n')
            --n;
        else if (role != TH_IME)
            return 0;
        buf[n] = 0;
        if (!number(buf, &pid))
            return 0;
    }
    if (pid <= 1)
        return 0;
    snprintf(path, sizeof path, PERF_ROOT "/proc/%d/exe", pid);
    ssize_t n = readlink(path, buf, sizeof buf);
    return n == (ssize_t)strlen(thread_exe[role]) && !memcmp(buf, thread_exe[role], n) ? pid : 0;
}

struct thread_stat {
    long born, cpu, run, queue, slices;
    int core, sleep;
};

/* Linux stat fields 14, 15, 22 and 39. The parenthesized comm can contain
 * whitespace, newlines and closing parentheses. Times on the wire use us. */
static int thread_stat_read(int dir, struct thread_stat *s) {
    char buf[1024];
    int fd = openat(dir, "stat", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0 || n == (ssize_t)sizeof buf - 1)
        return 0;
    buf[n] = 0;
    char *p = strrchr(buf, ')');
    if (!p || p[1] != ' ' || !p[2] || p[3] != ' ')
        return 0;
    s->sleep = p[2] == 'S' || p[2] == 'D';
    p += 4;
    long hz = sysconf(_SC_CLK_TCK), ticks = 0;
    if (hz <= 0)
        return 0;
    for (int i = 4; i <= 39; i++) {
        char *end = strchr(p, ' ');
        if (!end || end == p)
            return 0;
        if (i == 14 || i == 15 || i == 22 || i == 39) {
            char *tail;
            long v = strtol(p, &tail, 10);
            if (tail != end || v < 0 || v > 1000000000L)
                return 0;
            if (i == 39) {
                if (v >= 8)
                    return 0;
                s->core = (int)v;
            } else if (i == 22)
                s->born = v * 1000000 / hz;
            else
                ticks += v;
        }
        p = end + 1;
    }
    s->cpu = ticks * 1000000 / hz;
    return 1;
}

static int thread_read(int process, int tid, struct thread_stat *s) {
    char name[48];
    snprintf(name, sizeof name, "task/%d", tid);
    int dir = openat(process, name, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dir < 0)
        return 0;
    int ok = thread_stat_read(dir, s);
    if (ok) {
        int fd = openat(dir, "schedstat", O_RDONLY | O_CLOEXEC);
        char buf[128];
        int n = fd < 0 ? -1 : read(fd, buf, sizeof buf - 1);
        if (fd >= 0)
            close(fd);
        buf[n > 0 ? n : 0] = 0;
        long run, wait, times;
        if (sscanf(buf, "%18ld %18ld %18ld", &run, &wait, &times) == 3 &&
            run >= 0 && wait >= 0 && times > 0) {
            s->run = run / 1000;
            s->queue = wait / 1000;
            s->slices = times;
        } else {
            s->run = s->cpu;
            s->queue = s->slices = -1;
        }
        /* Instantaneous sleep hints only. Never infer a duration from one. */
        if (s->sleep) {
            fd = openat(dir, "wchan", O_RDONLY | O_CLOEXEC);
            n = fd < 0 ? -1 : read(fd, buf, sizeof buf - 1);
            if (fd >= 0)
                close(fd);
            buf[n > 0 ? n : 0] = 0;
            if (strstr(buf, "futex"))
                s->sleep = 2;
            else if (strstr(buf, "poll") || strstr(buf, "select"))
                s->sleep = 3;
            else if (strstr(buf, "sock") || strstr(buf, "unix_") || strstr(buf, "pipe_"))
                s->sleep = 4;
            else if (strstr(buf, "fence"))
                s->sleep = 5;
        }
    }
    close(dir);
    return ok;
}

static int thread_open(int pid) {
    if (pid <= 1)
        return -1;
    char path[80];
    snprintf(path, sizeof path, PERF_ROOT "/proc/%d", pid);
    return open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
}
