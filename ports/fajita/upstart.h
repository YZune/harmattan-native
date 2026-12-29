/* Paired RAM only. The outer init keeps hardware, USB, power and the deadline.
 * The original ARM init and its private control clients share their own PID,
 * mount and UTS namespaces. The offline session shares abstract AF_UNIX
 * addresses (notably the SmartSearch listener) with ordinary applications. */
#ifdef PR13_UPSTART
#if !defined(UI_CHECK) || !defined(FAJITA_LINUX_739) || defined(WITH_RESIDENT) || defined(WITH_WIFI) || \
    (!defined(PROBE_HISTORY) && !defined(PROBE_MEDIA))
#error Upstart requires a dedicated offline 7.3.9 session
#endif
static pid_t up_pid;
static unsigned char up_stack[65536] __attribute__((aligned(16)));
static const char *const up_programs[] = {UPSTART_PROGRAMS};
static const char *const up_names[] = {UPSTART_NAMES};
enum { UP_COUNT = sizeof up_programs / sizeof *up_programs };

static int up_bind(const char *src, const char *dst) {
    return !mount(src, dst, NULL, MS_BIND, NULL) &&
           !mount(NULL, dst, NULL, MS_REMOUNT | MS_BIND | MS_RDONLY | MS_NOSUID | MS_NODEV, NULL);
}

#ifdef PR13_MEDIA
#include <sys/statvfs.h>
/* Only these subtrees receive late file binds from load-pack. The guest
 * becomes a slave before installing any mounts of its own. */
static int up_share_tree(const char *dir) {
    return !mount(dir, dir, NULL, MS_BIND, NULL) && !mount(NULL, dir, NULL, MS_SHARED, NULL);
}

static int up_media(void) {
    const char *paths[] = {PR13_ENTRIES};
    size_t count = sizeof paths / sizeof *paths;
    for (size_t i = 0; i < count; ++i) {
        char path[256];
        struct stat a, b;
        struct statvfs fs;
        int n = snprintf(path, sizeof path, "/proc/%d/root%s", up_pid, paths[i]);
        if (n <= 0 || n >= (int)sizeof path || stat(paths[i], &a) || stat(path, &b) ||
            !S_ISREG(b.st_mode) || !b.st_size || a.st_ino != b.st_ino || a.st_dev != b.st_dev ||
            statvfs(path, &fs) || !(fs.f_flag & ST_RDONLY))
            return 0;
    }
    say("UP media=%zu ro=1\n", count);
    return 1;
}
#define UP_PROPAGATION MS_SLAVE
#else
#define UP_PROPAGATION MS_PRIVATE
#endif

static int up_child(void *unused) {
    (void)unused;
    if (getpid() != 1 || mount(NULL, "/", NULL, UP_PROPAGATION|MS_REC, NULL) ||
        mount("proc", "/proc", "proc", MS_NOSUID|MS_NODEV|MS_NOEXEC, NULL) ||
        mount("tmpfs", "/sys", "tmpfs", MS_NOSUID|MS_NODEV|MS_NOEXEC|MS_RDONLY, "size=4k") ||
        !up_bind("/etc/board-jobs", "/etc/init") || !up_bind("/etc/board-init.conf", "/etc/init.conf"))
        return 71;
    int shm = open("/dev/shm", O_DIRECTORY|O_RDONLY|O_CLOEXEC);
    char shared[64];
    snprintf(shared, sizeof shared, "/proc/self/fd/%d", shm);
    if (shm < 0 || mount("tmpfs", "/dev", "tmpfs", MS_NOSUID|MS_NOEXEC, "mode=0755,size=2m") ||
        mknod("/dev/null", S_IFCHR|0666, makedev(1,3)) || mknod("/dev/zero", S_IFCHR|0666, makedev(1,5)) ||
        mknod("/dev/random", S_IFCHR|0666, makedev(1,8)) || mknod("/dev/urandom", S_IFCHR|0666, makedev(1,9)) ||
        chmod("/dev/null", 0666) || chmod("/dev/zero", 0666) || mkdir("/dev/shm", 01777) ||
        mount(shared, "/dev/shm", NULL, MS_BIND, NULL))
        return 72;
    close(shm);
    /* Neither the kernel console nor the device log is exposed to the guest. */
    int dev = open("/dev", O_DIRECTORY|O_RDONLY|O_CLOEXEC);
    int f = openat(dev, "upstart-log", O_CREAT|O_EXCL|O_WRONLY, 0600);
    if (f < 0 || dup2(f, 1) < 0 || dup2(f, 2) < 0 ||
        symlinkat("upstart-log", dev, "console") || symlinkat("upstart-log", dev, "kmsg"))
        return 73;
    close(f);
    close(dev);
    /* Do not let the desktop inherit a supervisor or transport descriptor. */
    if (syscall(SYS_close_range, 3u, ~0u, 0))
        return 73;
    clearenv();
    setenv("PATH", "/sbin:/usr/sbin:/usr/bin:/bin", 1);
    setenv("LANG", "C", 1);
    execl("/sbin/init", "/sbin/init", "--verbose", (char *)NULL);
    return 74;
}

/* Only call initctl with boot-owned literal arguments. Enter from a disposable
 * child so the USB supervisor never changes its own namespaces or identity. */
int up_ctl(const char *what, char *const argv[]) {
    int out = open("/run/bootctl", O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW, 0600);
    if (out < 0)
        return 0;
    unlink("/run/bootctl");
    pid_t p = fork();
    if (!p) {
        alarm(4);
        if (dup2(out, 1) < 0 || dup2(out, 2) < 0 || syscall(SYS_close_range, 3u, ~0u, 0))
            _exit(80);
        const char *ns[] = {"pid", "mnt"};
        for (unsigned i = 0; i < sizeof ns / sizeof *ns; ++i) {
            char path[72];
            snprintf(path, sizeof path, "/proc/%d/ns/%s", up_pid, ns[i]);
            int fd = open(path, O_RDONLY|O_CLOEXEC);
            if (fd < 0 || setns(fd, 0))
                _exit(81+i);
            close(fd);
        }
        pid_t task = fork();
        if (!task) {
            alarm(3);
            clearenv();
            setenv("PATH", "/sbin:/usr/sbin:/usr/bin:/bin", 1);
            setenv("LANG", "C", 1);
            execv(argv[0], argv);
            _exit(84);
        }
        int status;
        if (task < 1 || waitpid(task, &status, 0) != task || !WIFEXITED(status))
            _exit(85);
        _exit(WEXITSTATUS(status));
    }
    int status;
    int code = p > 1 && waitpid(p, &status, 0) == p && WIFEXITED(status) ? WEXITSTATUS(status) : 86;
    char buf[1400] = {0};
    ssize_t n = pread(out, buf, sizeof buf - 1, 0);
    close(out);
    say("UP control=%s rc=%d\n%sUP end=%s\n", what, code, buf, what);
    return code == 0 && n >= 0 && n < (ssize_t)sizeof buf - 1;
}

/* /proc enumeration and the synchronous Rust observer share this ABI. */
struct up_owner { int outer, inner; };
struct up_snapshot { struct up_owner rows[UP_COUNT+1]; };
_Static_assert(UP_COUNT == 8, "Upstart PID table size");
static pid_t up_owners[UP_COUNT];
extern int up_boot(void), up_session(void), up_shutdown(int);
extern int up_record(struct up_snapshot *, size_t, int, int, const void *, size_t);

/* An offline recovery diagnostic. Pin the task before checking its executable.
 * Never fall back to sending a signal by a potentially recycled process ID. */
int up_fault(int pid) {
    if (pid <= 1)
        return 0;
    int fd = syscall(SYS_pidfd_open, pid, 0);
    if (fd < 0)
        return 0;
    char path[64], exe[128] = {0};
    snprintf(path, sizeof path, "/proc/%d/exe", pid);
    int ok = readlink(path, exe, sizeof exe-1) > 0 && !strcmp(exe, "/usr/bin/clipboard") &&
             !syscall(SYS_pidfd_send_signal, fd, SIGKILL, NULL, 0);
    close(fd);
    return ok;
}

void up_probe(size_t slot, const struct up_owner *owner) {
    say("UP clipboard=%zu outer=%d inner=%d\n", slot, owner->outer, owner->inner);
}

int up_scan(struct up_snapshot *s) {
    DIR *dir = opendir("/proc");
    if (!dir)
        return 0;
    struct dirent *entry;
    int ok = 1;
    while (ok && (entry = readdir(dir))) {
        int pid = atoi(entry->d_name);
        if (pid < 2)
            continue;
        char path[64], exe[160];
        snprintf(path, sizeof path, "/proc/%d/exe", pid);
        ssize_t n = readlink(path, exe, sizeof exe - 1);
        if (n <= 0)
            continue;
        exe[n] = 0;
        for (int i = 0; i <= UP_COUNT; ++i) {
            if (strcmp(exe, i == UP_COUNT ? "/sbin/init" : up_programs[i]))
                continue;
            snprintf(path, sizeof path, "/proc/%d/status", pid);
            int fd = open(path, O_RDONLY|O_CLOEXEC);
            if (fd < 0)
                continue;
            char data[4096];
            n = read(fd, data, sizeof data);
            close(fd);
            ok = n > 0 && up_record(s, i, pid, up_pid, data, n);
            break;
        }
    }
    closedir(dir);
    return ok;
}

void up_report(const char *phase, const struct up_snapshot *s, size_t count) {
    say("UP init=%s outer=%d inner=%d parent=1\n", phase, s->rows[UP_COUNT].outer, s->rows[UP_COUNT].inner);
    for (size_t i = 0; i < count; ++i) {
        up_owners[i] = s->rows[i].outer;
        say("UP owner=%s job=%s outer=%d inner=%d parent=%d\n", phase, up_names[i],
            s->rows[i].outer, s->rows[i].inner, up_pid);
    }
}

void up_wait(unsigned delay) {
    poll_indicator();
    usleep(delay * 1000);
}

int up_spawn(void) {
    if ((mkdir("/dev/shm", 01777) && errno != EEXIST) || chmod("/dev/shm", 01777))
        return 0;
#ifdef PR13_MEDIA
    if (!up_share_tree("/usr") || !up_share_tree("/etc"))
        return 0;
#endif
    up_pid = clone(up_child, up_stack+sizeof up_stack,
                   CLONE_NEWPID|CLONE_NEWNS|CLONE_NEWUTS|SIGCHLD, NULL);
    if (up_pid <= 1) {
        say("UP clone=failed errno=%d\n", errno);
        return 0;
    }
    usleep(350000);
    child_status(&up_pid, "Upstart");
    if (up_pid <= 1)
        return 0;
    process_report(up_pid, "Upstart", "libnih.so.1");
    process_report(up_pid, "UpstartBus", "libnih-dbus.so.1");
    return 1;
}
#endif
