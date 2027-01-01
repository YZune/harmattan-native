/* Board PID 1 owns deployment, power actions and any session deadline.
 * All D-Bus peers share the original init's PID namespace. Only the board
 * session worker retains the hardware mounts and the outer proc descriptor. */
#if defined(PR13_MESSAGING_BIND) && (!defined(PR13_UPSTART) || !defined(PR13_SETUP) || \
    defined(PR13_FRESH) || defined(PR13_PENDING) || defined(PR13_LAYER_SECONDS) || \
    !(defined(PR13_OFFLINE_DESKTOP) || defined(WCN739_DAILY)))
#error Messaging standby requires a configured offline or daily desktop
#endif
#ifdef PR13_UPSTART
#if !defined(FAJITA_LINUX_739) || defined(WITH_WIFI)
#error Upstart requires the 7.3.9 desktop
#elif defined(PR13_LIVE_ICD)
#if !defined(WITH_RADIO_GUARD) || (defined(UI_CHECK) && !defined(RETAIL_POWER_PREVIEW)) || \
    !(defined(WCN739_INTERACTIVE) || defined(WCN739_DAILY))
#error Live ICD requires a paired network desktop
#endif
#if defined(WCN739_DAILY) && (!defined(PR13_NETWORKS) || !defined(PR13_BLUETOOTH) || !defined(PR13_SETUP))
#error Daily desktop requires the combined WCN stack and original completion jobs
#endif
#elif defined(WITH_RADIO_GUARD)
#if !defined(WCN739_ONLINE) || defined(WCN739_RMNET) || defined(WCN739_WLAN) || defined(UI_CHECK)
#error Only the online status panel can pair Upstart with a powered modem
#endif
#elif defined(PR13_OFFLINE_DESKTOP)
#if (defined(PROBE_NAME) && !defined(PROBE_INTERACTION) && !defined(PROBE_MEDIA) && !defined(PROBE_LOCAL_ACTIONS)) || \
    (defined(PR13_LAYER_SECONDS) && !defined(PR13_OVERLAY)) || defined(PR13_MEDIA) || !defined(PR13_SETUP) || \
    !defined(PR13_NETWORKS) || defined(PR13_BLUETOOTH) || defined(PR13_FRESH) || defined(PR13_PENDING)
#error Offline Upstart desktop requires the configured session and no radio controller
#endif
#elif !defined(UI_CHECK) || (!defined(PROBE_HISTORY) && !defined(PROBE_MEDIA) && !defined(PROBE_KEYBOARD) && !defined(PROBE_FEEDBACK))
#error Upstart requires a dedicated offline replay
#endif
#include <sys/un.h>
static pid_t up_pid;
static int up_proc = -1;
static unsigned char up_stack[65536] __attribute__((aligned(16)));
static const char *const up_programs[] = {UPSTART_PROGRAMS};
static const char *const up_names[] = {UPSTART_NAMES};
enum { UP_COUNT = sizeof up_programs / sizeof *up_programs };

static int up_bind(const char *src, const char *dst) {
    return !mount(src, dst, NULL, MS_BIND, NULL) &&
           !mount(NULL, dst, NULL, MS_REMOUNT | MS_BIND | MS_RDONLY | MS_NOSUID | MS_NODEV, NULL);
}

/* One-way propagation for the accelerometer interval and, on a live
 * overlay, the three network attributes. Media uses its own shares. */
static int up_share_tree(const char *dir) {
    return !mount(dir, dir, NULL, MS_BIND, NULL) && !mount(NULL, dir, NULL, MS_SHARED, NULL);
}

#ifdef PR13_MEDIA
#include <sys/statvfs.h>
static int up_media(void) {
    const char *paths[] = {PR13_ENTRIES};
    size_t count = sizeof paths / sizeof *paths;
    for (size_t i = 0; i < count; ++i) {
        char path[256];
        struct stat a, b;
        struct statvfs fs;
        int n = snprintf(path, sizeof path, "/proc/1/root%s", paths[i]);
        if (n <= 0 || n >= (int)sizeof path || stat(paths[i], &a) || stat(path, &b) ||
            !S_ISREG(b.st_mode) || !b.st_size || a.st_ino != b.st_ino || a.st_dev != b.st_dev ||
            statvfs(path, &fs) || !(fs.f_flag & ST_RDONLY))
            return 0;
    }
    say("UP media=%zu ro=1\n", count);
    return 1;
}
#endif

#ifdef PROBE_HISTORY
/* launcher-compat reads the kernel capacity of each allowed CPU before
 * confining Phone to a single core. Bind those read-only files only.
 * The real sysfs directory is closed before starting retail init. */
static int up_capacity_files(int cpu) {
    if (cpu < 0 || mkdir("/sys/devices", 0755) || mkdir("/sys/devices/system", 0755) ||
        mkdir("/sys/devices/system/cpu", 0755))
        return 0;
    for (int i = 0; i < 8; ++i) {
        char from[80], to[80];
        snprintf(from, sizeof from, "/proc/self/fd/%d/cpu%d/cpu_capacity", cpu, i);
        snprintf(to, sizeof to, "/sys/devices/system/cpu/cpu%d", i);
        if (mkdir(to, 0755))
            return 0;
        snprintf(to, sizeof to, "/sys/devices/system/cpu/cpu%d/cpu_capacity", i);
        if (mknod(to, S_IFREG | 0444, 0) || mount(from, to, NULL, MS_BIND, NULL) ||
            mount(NULL, to, NULL, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOEXEC | MS_NOSUID | MS_NODEV, NULL))
            return 0;
    }
    return !close(cpu);
}
#endif

#ifdef PR13_OVERLAY
/* Called after chroot, before any guest processes. Creation is exclusive. */
static int up_standby_node(const char *path, int kind) {
    if (kind == 0)
        return !mkdir(path, 0755);
    return (kind == 1 || kind == 2) && !mknod(path, (kind == 1 ? S_IFREG : S_IFIFO) | 0600, 0) &&
           !lchown(path, 1000, 1000);
}

static int up_bind_runtime(const char *src, const char *dst) {
    return !mount(src, dst, NULL, MS_BIND, NULL) &&
           !mount(NULL, dst, NULL, MS_BIND | MS_REMOUNT | MS_NOSUID | MS_NOEXEC | MS_NODEV, NULL);
}

static int up_bind_helper(const char *src, const char *dst) {
    struct stat st;
    if (lstat(src, &st) || !S_ISREG(st.st_mode))
        return 0;
    int fd = open(dst, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0755);
    return fd >= 0 && !close(fd) && up_bind(src, dst);
}

/* /etc/gconf/2/path names one writable XML store. Change only the five
 * original entries in the fresh merged view, before any guest can write.
 * Retail BusyBox stat lacks -c. No privileged script runs on respawn. */
static int up_gconf_database(void) {
    static const char *const paths[] = {
        "/etc/osso-af-init/gconf-dir",
        "/etc/osso-af-init/gconf-dir/meegotouch",
        "/etc/osso-af-init/gconf-dir/meegotouch/theme",
        "/etc/osso-af-init/gconf-dir/meegotouch/%gconf.xml",
        "/etc/osso-af-init/gconf-dir/meegotouch/theme/%gconf.xml",
    };
    for (size_t i = 0; i < sizeof paths / sizeof *paths; ++i) {
        struct stat st;
        if (lstat(paths[i], &st) || S_ISLNK(st.st_mode) || lchown(paths[i], 1000, 1000))
            return 0;
    }
    return 1;
}

/* The retail MCE plugin saves the offline defaults itself. Hand over
 * only its empty directory in the merged RAM root, before any guest job. */
static int up_mce_store(void) {
    int fd = open("/var/lib/mce", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    DIR *dir = fdopendir(fd);
    if (!dir)
        return close(fd), 0;
    errno = 0;
    struct dirent *entry;
    while ((entry = readdir(dir)) && (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")))
        continue;
    struct stat st;
    int ok = !entry && !errno && !fstat(fd, &st) && !st.st_uid && !st.st_gid &&
             (st.st_mode & 07777) == 0755 && !fchown(fd, 1000, 1000);
    return !closedir(dir) && ok;
}

#ifdef WCN739_DAILY
static int prepare_pid(const char *path);

/* ICD2 writes the lease inside its own /var/run. The board observes just
 * those two inodes. Other PID files and the MCE store stay guest-private. */
static int up_radio_mounts(void) {
    static const struct { const char *src, *dst; } replacements[] = {PR13_RADIO_BINDS};
    for (size_t i = 0; i < sizeof replacements / sizeof *replacements; ++i)
        if (!up_bind(replacements[i].src, replacements[i].dst))
            return 0;
    static const struct { const char *src, *dst; } leases[] = {
        {"/var/run/dhcp-params.conf", "/run/pr13/merged/var/run/dhcp-params.conf"},
        {"/var/run/resolv.conf.wlan0", "/run/pr13/merged/var/run/resolv.conf.wlan0"},
    };
    for (size_t i = 0; i < sizeof leases / sizeof *leases; ++i)
        if (!prepare_pid(leases[i].src) || !prepare_pid(leases[i].dst) ||
            !up_bind_runtime(leases[i].src, leases[i].dst))
            return 0;
    return !symlink("/var/run/resolv.conf.wlan0", "/run/fajita-resolv");
}
#endif

static int up_overlay_chroot(void) {
    const char *root = "/run/pr13/merged";
    /* The board lower layer supplies /home and /run mountpoints absent
     * from the locked rootfs. Retain both the RAM session filesystem for
     * SmartSearch and the distinct MyDocs media volume.
     * The supervisor exchanges readiness files and sockets in /run.
     * A nonrecursive bind omits the lower disk and the input submount.
     * Cover the empty disk mountpoint and restore only the poll subtree. */
    if (!up_bind_runtime("/run", "/run/pr13/merged/run") ||
        mount("tmpfs", "/run/pr13/merged/run/pr13", "tmpfs",
              MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, "mode=0000,size=4k") ||
        !up_bind_runtime("/run/up-input", "/run/pr13/merged/run/up-input") ||
        !up_bind_runtime("/tmp", "/run/pr13/merged/tmp") ||
        !up_bind_runtime("/home", "/run/pr13/merged/home") ||
        !up_bind_runtime("/home/user/MyDocs", "/run/pr13/merged/home/user/MyDocs") ||
        !up_bind_runtime("/var/run/dbus", "/run/pr13/merged/var/run/dbus") ||
        !up_bind_runtime("/var/run/pulse", "/run/pr13/merged/var/run/pulse"))
        return 0;
    /* The host checks the locked retail parent directories. No retail
     * job has started yet. An unexpected existing target stops the handoff. */
    static const struct { const char *src, *dst; } files[] = {PR13_OVERLAY_BINDS};
    for (size_t i = 0; i < sizeof files / sizeof *files; ++i)
        if (!up_bind_helper(files[i].src, files[i].dst))
            return 0;
#ifdef WCN739_DAILY
    if (!up_radio_mounts())
        return 0;
#endif
    if (mount("proc", "/run/pr13/merged/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
        mount("tmpfs", "/run/pr13/merged/sys", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, "size=4k") ||
        mkdir("/run/pr13/merged/sys/class", 0755) ||
        mkdir("/run/pr13/merged/sys/class/backlight", 0755) ||
        symlink("/run/up-input", "/run/pr13/merged/sys/class/input") ||
#ifdef WCN739_DAILY
        mkdir("/run/pr13/merged/sys/class/net", 0755) ||
        mount("/run/pr13/net", "/run/pr13/merged/sys/class/net", NULL, MS_BIND, NULL) ||
        mount(NULL, "/run/pr13/merged/sys/class/net", NULL,
              MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) ||
#endif
        mount(NULL, "/run/pr13/merged/sys", NULL,
              MS_REMOUNT | MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_RDONLY, NULL))
        return 0;
    if (mount("tmpfs", "/run/pr13/merged/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=2m") ||
        mknod("/run/pr13/merged/dev/null", S_IFCHR | 0666, makedev(1, 3)) ||
        mknod("/run/pr13/merged/dev/zero", S_IFCHR | 0666, makedev(1, 5)) ||
        mknod("/run/pr13/merged/dev/random", S_IFCHR | 0666, makedev(1, 8)) ||
        mknod("/run/pr13/merged/dev/urandom", S_IFCHR | 0666, makedev(1, 9)) ||
        chmod("/run/pr13/merged/dev/null", 0666) ||
        chmod("/run/pr13/merged/dev/zero", 0666) ||
        mkdir("/run/pr13/merged/dev/shm", 01777) ||
        mkdir("/run/pr13/merged/dev/input", 0755) ||
        mknod("/run/pr13/merged/dev/fb0", S_IFREG | 0600, 0) ||
        !up_bind_runtime("/dev/shm", "/run/pr13/merged/dev/shm"))
        return 0;
    if (chdir(root) || chroot(".") || chdir("/") || !up_gconf_database() || !up_mce_store())
        return 0;
#ifdef DESKTOP_CHECK
    /* Stock init reopens /dev/kmsg with "w" per message. Its file logger
     * appends and flushes. Keep both new files private to the RAM upper. */
    if (mknod("/var/lib/upstart/events.log", S_IFREG | 0600, 0) ||
        mknod("/var/lib/upstart/log_to_file", S_IFREG | 0600, 0))
        return 0;
#endif
#ifdef WCN739_DAILY
    /* The host pinned the original regular file. Replace it only in the unshared RAM upper. */
    if (unlink("/etc/resolv.conf") || symlink("/run/fajita-resolv", "/etc/resolv.conf") ||
#ifndef WCN739_RESIDENT
        !mode_daily_radios() ||
#endif
        !prepare_pid("/var/run/wlancond.pid") || !prepare_pid("/var/run/eap.pid") ||
        chmod("/var/lib/bluetooth", 0700) || chown("/var/lib/bluetooth", 1000, 1000))
        return 0;
#endif
    /* Keep launcher locks private to the guest, just like its theme socket. */
    extern int up_standby_nodes(int (*)(const char *, int));
    return up_standby_nodes(up_standby_node) &&
           !mknod("/var/run/applauncherd.lock", S_IFREG | 0600, 0) &&
           !chown("/var/run/applauncherd.lock", 1000, 1000) &&
           !mkdir("/var/run/single-instance-locks", 0700) &&
           !chown("/var/run/single-instance-locks", 1000, 1000);
}
#endif

static int up_child(void *unused) {
    (void)unused;
#ifdef PROBE_HISTORY
    int cpu = open("/sys/devices/system/cpu", O_PATH | O_CLOEXEC | O_DIRECTORY);
#endif
#ifdef PR13_OVERLAY
#ifdef PROBE_HISTORY
    (void)cpu;
#endif
    if (getpid() != 1 || mount(NULL, "/", NULL, MS_SLAVE|MS_REC, NULL) || !up_overlay_chroot())
        return 71;
#else
    if (getpid() != 1 || mount(NULL, "/", NULL, MS_SLAVE|MS_REC, NULL) ||
        mount("proc", "/proc", "proc", MS_NOSUID|MS_NODEV|MS_NOEXEC, NULL) ||
        mount("tmpfs", "/sys", "tmpfs", MS_NOSUID|MS_NODEV|MS_NOEXEC, "size=4k") ||
        mkdir("/sys/class", 0755) || mkdir("/sys/class/backlight", 0755) ||
        symlink("/run/up-input", "/sys/class/input") ||
#ifdef PROBE_HISTORY
        !up_capacity_files(cpu) ||
#endif
        mount(NULL, "/sys", NULL, MS_REMOUNT|MS_NOSUID|MS_NODEV|MS_NOEXEC|MS_RDONLY, NULL) ||
#if defined(PR13_SETUP) && !defined(PR13_FRESH) && !defined(PR13_PENDING)
        !up_bind("/etc/board-browser.service", "/usr/share/dbus-1/services/com.nokia.browser.service") ||
        !up_bind("/etc/board-prestart.conf", "/etc/prestart/nokia.conf") ||
#ifdef PR13_MESSAGING_BIND
        !up_bind(PR13_MESSAGING_BIND) ||
#endif
#ifdef WCN739_DAILY
        !up_bind("/etc/board-mission.service", "/usr/share/dbus-1/services/org.freedesktop.Telepathy.MissionControl5.service") ||
#endif
#endif
        !up_bind("/etc/board-jobs", "/etc/init") || !up_bind("/etc/board-init.conf", "/etc/init.conf"))
        return 71;
    int shm = open("/dev/shm", O_DIRECTORY|O_RDONLY|O_CLOEXEC);
    char shared[64];
    snprintf(shared, sizeof shared, "/proc/self/fd/%d", shm);
    if (shm < 0 || mount("tmpfs", "/dev", "tmpfs", MS_NOSUID|MS_NOEXEC, "mode=0755,size=2m") ||
        mknod("/dev/null", S_IFCHR|0666, makedev(1,3)) || mknod("/dev/zero", S_IFCHR|0666, makedev(1,5)) ||
        mknod("/dev/random", S_IFCHR|0666, makedev(1,8)) || mknod("/dev/urandom", S_IFCHR|0666, makedev(1,9)) ||
        chmod("/dev/null", 0666) || chmod("/dev/zero", 0666) || mkdir("/dev/shm", 01777) ||
        mkdir("/dev/input", 0755) || mknod("/dev/fb0", S_IFREG|0600, 0) ||
        mount(shared, "/dev/shm", NULL, MS_BIND, NULL))
        return 72;
    close(shm);
#endif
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

/* Use the original control client and its abstract socket in the same PID view. */
int up_ctl(const char *what, char *const argv[], char *buf, size_t size, int *child) {
    int out = open("/run/bootctl", O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW, 0600);
    if (out < 0 || size < 2)
        return -1;
    unlink("/run/bootctl");
    pid_t p = fork();
    if (!p) {
        alarm(6);
        if (dup2(out, 1) < 0 || dup2(out, 2) < 0 || syscall(SYS_close_range, 3u, ~0u, 0))
            _exit(80);
        clearenv();
        setenv("PATH", "/sbin:/usr/sbin:/usr/bin:/bin", 1);
        setenv("LANG", "C", 1);
#ifdef PR13_POLICY_RECOVERY
        if (!strcmp(argv[0], "/usr/bin/qdbus")) {
            as_user();
            if (setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1))
                _exit(81);
        }
#endif
        execv(argv[0], argv);
        _exit(84);
    }
    int status;
    int code = p > 1 && waitpid(p, &status, 0) == p && WIFEXITED(status) ? WEXITSTATUS(status) : 86;
    ssize_t n = pread(out, buf, size - 1, 0);
    close(out);
    buf[n > 0 ? n : 0] = 0;
    if (child)
        *child = p;
    if (what)
        say("UP control=%s rc=%d\n%sUP end=%s\n", what, code, buf, what);
    return code == 0 && n >= 0 && n < (ssize_t)size - 1 ? (int)n : -1;
}

/* /proc enumeration and the synchronous Rust observer share this ABI. */
struct up_owner { int outer, inner; };
#ifdef PR13_OVERLAY
struct up_issue { size_t slot; const char *reason; };
void up_owner_issue(const char *phase, struct up_issue issue) {
    const char *job = issue.slot < UP_COUNT ? up_names[issue.slot] :
                      issue.slot == UP_COUNT ? "init" : !strcmp(phase, "device") ? "devices" : phase;
    say("UP %s-check=%s reason=%s\n", phase, job, issue.reason);
}
#endif
struct up_snapshot {
    struct up_owner rows[UP_COUNT+1];
#ifdef PR13_OVERLAY
    struct up_issue issue;
    struct up_owner watcher_parent;
#endif
};
#ifdef PR13_OVERLAY
extern int up_session_complete(struct up_snapshot *);
#endif
#ifdef WCN739_DAILY
_Static_assert(UP_COUNT == 38 && UP_WLAN+1 == UP_COUNT, "Daily Upstart PID table size");
#else
_Static_assert(UP_COUNT == 37 && UP_ICD+1 == UP_COUNT, "Upstart PID table size");
#endif
static pid_t up_owners[UP_COUNT];
static struct up_snapshot up_live;
#ifdef PR13_OVERLAY
struct up_snapshot up_session_previous(void) { return up_live; }
#include "upstart_bus.h"
#endif
extern int up_boot(void), up_desktop(void), up_mode(void), up_sensors(void), up_session(void), up_shutdown(int);
extern int up_fifo_reader(const void *, size_t);
extern int up_bus_slot(const void *, size_t);
extern int up_session_info(int, const char *, const char *, const char *);
extern int up_record(struct up_snapshot *, size_t, int, int, const void *, size_t, int);

/* An offline recovery diagnostic. Pin the task before checking its executable.
 * Never fall back to sending a signal by a potentially recycled process ID. */
int up_fault(int slot, int pid) {
    const char *program = "/usr/bin/clipboard";
    if (slot != -1) {
#ifdef PR13_POLICY_RECOVERY
        if (slot != UP_TIMED && slot != UP_CONTEXT && slot != UP_KEYS && slot != UP_OHM)
            return 0;
        program = up_programs[slot];
#else
        return 0;
#endif
    }
    if (pid <= 1)
        return 0;
    int fd = syscall(SYS_pidfd_open, pid, 0);
    if (fd < 0)
        return 0;
    char path[64], exe[128] = {0};
    snprintf(path, sizeof path, "/proc/%d/exe", pid);
    int ok = readlink(path, exe, sizeof exe-1) > 0 && !strcmp(exe, program) &&
             !syscall(SYS_pidfd_send_signal, fd, SIGKILL, NULL, 0);
    close(fd);
    return ok;
}

extern int up_peer(int, int, unsigned, unsigned);

/* Exercise only the private ARM32 replay FIFO. No diagnostic client ever
 * connects to qmkeyd2, including while waiting for the new reader. */
int up_key_ready(void) {
    return key_reader_ready();
}

int up_key_write(int up, int down) {
#ifdef PR13_POLICY_RECOVERY
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        return 0;
    return replay_volume_key(t.tv_sec, t.tv_nsec / 1000, up ? KEY_VOLUMEUP : KEY_VOLUMEDOWN, down);
#else
    (void)up;
    (void)down;
    return 0;
#endif
}

int up_key_receipt(int after) {
#if defined(PR13_POLICY_RECOVERY) || (defined(PR13_OVERLAY) && (defined(DESKTOP_CHECK) || defined(APPS_CHECK)))
#ifdef PR13_OVERLAY
#define KEY_OBSERVATION "REPLAY_KEYS "
    struct stat st;
    int fd = up_owned_log("/tmp/sysuid.log", 0, &st);
    if (fd < 0)
        return 0;
    FILE *log = fdopen(fd, "r");
    if (!log)
        close(fd);
#else
#define KEY_OBSERVATION "KEYS "
    FILE *log = fopen("/tmp/sysuid.log", "re");
#endif
    if (!log)
        return 0;
    static long cursor;
    char line[256], kind[16];
    int client, token, peer;
    if (fseek(log, cursor, SEEK_SET))
        return fclose(log), 0;
    say(KEY_OBSERVATION "sample=%d client=%d peer=%d input=%d\n", after, system_ui, key_pid, key_reader_ready());
    while (fgets(line, sizeof line, log)) {
        if (sscanf(line, "KEYLINK %15[a-z] client=%d token=%d peer=%d", kind, &client, &token, &peer) == 4 &&
            (!strcmp(kind, "connected") || !strcmp(kind, "delivery")))
            say(KEY_OBSERVATION "%s client=%d token=%d peer=%d\n", kind, client, token, peer);
    }
#undef KEY_OBSERVATION
    cursor = ftell(log);
    return !fclose(log) && cursor >= 0;
#else
    (void)after;
    return 0;
#endif
}

/* NameHasOwner is passive. Leave the NewSession exchange entirely to the
 * original session agent, then independently verify the actual PID. */
int up_playback_present(int poll) {
#ifdef PR13_POLICY_RECOVERY
    char answer[96];
    int len = up_ctl(NULL, (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                     "org.freedesktop.DBus.NameHasOwner", "org.maemo.Playback.Manager", NULL},
                     answer, sizeof answer, NULL);
    if (len == 5 && !strcmp(answer, "true\n")) {
        say("OHM playback=1 polls=%d\n", poll);
        return 1;
    }
    return len == 6 && !strcmp(answer, "false\n") ? 0 : -1;
#else
    (void)poll;
    return -1;
#endif
}

int up_policy_return(int slot, const struct up_owner *row) {
#ifdef PR13_POLICY_RECOVERY
#ifndef PROBE_KEYBOARD
#error Service fault injection requires a dedicated offline keyboard replay
#endif
    int pid = row->inner;
    say("POLICY restarted=%s old=%d outer=%d inner=%d parent=%d\n", up_names[slot], up_owners[slot],
        row->outer, pid, up_pid);
    if (slot == UP_KEYS) {
        key_pid = pid;
        process_report(pid, "RenewedKeys", "libQtNetwork.so.4");
        return 1;
    }
    if (slot == UP_OHM) {
        policy_pid = pid;
        process_report(pid, "RenewedOHM", "libohm_resource.so");
        process_report(pid, "RenewedStartup", "libohm_upstart.so");
        process_report(pid, "RenewedMedia", "libohm_media.so");
        return run("Renewed OHM owner",
                   (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus.GetConnectionUnixProcessID", "org.freedesktop.ohm", NULL}, NULL)
            && run("Renewed resource owner",
                   (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus.GetConnectionUnixProcessID", "org.maemo.resource.manager", NULL}, NULL)
            && run("Renewed playback owner",
                   (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus.GetConnectionUnixProcessID", "org.maemo.Playback.Manager", NULL}, NULL);
    }
    if (slot == UP_TIMED) {
        timed_pid = pid;
        process_report(pid, "RenewedTime", "libtimed.so.0");
        process_report(pid, "RenewedClock", "libfajita-time-device.so");
    } else {
        context_pid = pid;
        process_report(pid, "RenewedContext", "libcontextprovider.so.0");
    }
    return run(slot == UP_TIMED ? "Renewed time owner" : "Renewed context owner",
               (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus.GetConnectionUnixProcessID",
                          slot == UP_TIMED ? "com.nokia.time" : "com.nokia.policy.pcfd", NULL}, NULL);
#else
    (void)slot;
    (void)row;
    return 0;
#endif
}

/* Observe the retail event source. Only libohm_upstart emits ohm-running. */
int up_ohm_owner(void) {
    char expected[32];
    process_report(up_owners[UP_OHM], "OHMStartup", "libohm_upstart.so");
    process_report(up_owners[UP_OHM], "OHMTransport", "libfajita-ohm-event.so");
    snprintf(expected, sizeof expected, "%d\n", up_owners[UP_OHM]);
    return run("OHM owner", (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus",
               "/org/freedesktop/DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID",
               "org.freedesktop.ohm", NULL}, expected);
}

size_t up_count(void) {
#ifdef WITH_FEEDBACK
    return UP_PLAYER;
#else
    return UP_IMM;
#endif
}

void up_player(const struct up_snapshot *s) {
    /* Observe the actual children at Home prestart. No one-shot board
     * connection is needed to launch or restart these three jobs. */
    timed_pid = s->rows[UP_TIMED].inner;
    context_pid = s->rows[UP_CONTEXT].inner;
    key_pid = s->rows[UP_KEYS].inner;
    int reader = s->rows[UP_FIFO].inner;
    char input[64];
    struct stat pipe, actual;
    snprintf(input, sizeof input, "/proc/%d/fd/0", reader);
    if (!lstat(UP_GUEST("/var/run/upstart.fifo"), &pipe) && S_ISFIFO(pipe.st_mode) && !pipe.st_uid &&
        pipe.st_gid == 1000 && (pipe.st_mode & 07777) == 0620 && !stat(input, &actual) &&
        pipe.st_dev == actual.st_dev && pipe.st_ino == actual.st_ino)
        mpi_reader = reader;
    say("FIFO reader=%d pipe=%d\n", reader, mpi_reader == reader);
#ifdef PR13_OVERLAY
    process_report(reader, "StartupFifo", PR13_OVERLAY_FIFO_LIBC);
#else
    process_report(reader, "StartupFifo", "libc.so.6");
#endif
    const struct up_owner *p = &s->rows[UP_PLAYER];
    say("DESK player outer=%d inner=%d parent=%d\n", p->outer, p->inner, up_pid);
}

void up_probe(size_t slot, const struct up_owner *owner) {
    say("UP clipboard=%zu outer=%d inner=%d\n", slot, owner->outer, owner->inner);
}

int up_scan(struct up_snapshot *s) {
    int base = openat(up_proc, ".", O_RDONLY|O_DIRECTORY|O_CLOEXEC);
    DIR *dir = base < 0 ? NULL : fdopendir(base);
    if (!dir) {
        if (base >= 0)
            close(base);
        return 0;
    }
    struct dirent *entry;
    int ok = 1;
    while (ok && (entry = readdir(dir))) {
        int pid = atoi(entry->d_name);
        if (pid < 2)
            continue;
        char path[64], exe[160];
        snprintf(path, sizeof path, "%d/exe", pid);
        ssize_t n = readlinkat(base, path, exe, sizeof exe - 1);
        if (n <= 0 || n >= (ssize_t)sizeof exe - 1)
            continue;
        exe[n] = 0;
#ifdef PR13_OVERLAY
        const char *program = up_guest_program(exe, 0);
        if (!program)
            continue;
#else
        const char *program = exe;
#endif
        for (int i = 0; i <= UP_COUNT; ++i) {
            if (strcmp(program, i == UP_COUNT ? "/sbin/init" : up_programs[i]))
                continue;
#ifdef PR13_OVERLAY
            if (!up_guest_root(base, pid)) {
                s->issue = (struct up_issue){i, "guest-root"};
                return closedir(dir), 0;
            }
#endif
            if (i == UP_FIFO || i == 0 || i == 2) {
                char cmd[256];
                snprintf(path, sizeof path, "%d/cmdline", pid);
                int fd = openat(base, path, O_RDONLY|O_CLOEXEC);
                n = fd < 0 ? -1 : read(fd, cmd, sizeof cmd);
                if (fd >= 0)
                    close(fd);
                if (i == UP_FIFO) {
                    if (n <= 0 || !up_fifo_reader(cmd, n))
                        break;
                } else {
                    i = n > 0 ? up_bus_slot(cmd, n) : -1;
                    if (i < 0) {
#ifdef PR13_OVERLAY
                        s->issue = (struct up_issue){0, "bus-arguments"};
#endif
                        return closedir(dir), 0;
                    }
                }
            }
            snprintf(path, sizeof path, "%d/status", pid);
            int fd = openat(base, path, O_RDONLY|O_CLOEXEC);
            if (fd < 0) {
#ifdef PR13_OVERLAY
                s->issue = (struct up_issue){i, "status-open"};
#endif
                continue;
            }
            char data[4096];
            n = read(fd, data, sizeof data);
            close(fd);
#ifdef PR13_OVERLAY
            if (n <= 0)
                s->issue = (struct up_issue){i, "status-read"};
#endif
            ok = n > 0 && up_record(s, i, pid, up_pid, data, n, launcher_pid);
            break;
        }
    }
    closedir(dir);
#ifdef PR13_OVERLAY
    return ok && up_session_complete(s);
#else
    return ok;
#endif
}

#ifdef PR13_SETUP
/* Pin each observed process until the stopped snapshot. These descriptors
 * are read-only witnesses and never used to signal the service. */
static int mapper_fd = -1, store_fd = -1;
extern int up_session_starter(const void *, size_t);
static void up_activation_owner(int pid, int *slot, const char *role, const char *module) {
    if (*slot >= 0)
        close(*slot);
    *slot = syscall(SYS_pidfd_open, pid, 0);
    char path[64], env[8192];
    snprintf(path, sizeof path, "/proc/%d/environ", pid);
    FILE *file = fopen(path, "re");
    size_t n = file ? fread(env, 1, sizeof env, file) : 0;
    int starter = file && feof(file) && !ferror(file) && up_session_starter(env, n);
    if (file)
        fclose(file);
    process_report(pid, role, module);
    say("SESSION_STARTER %s pid=%d session=%d pinned=%d\n", role, pid, starter, *slot >= 0);
}

static void up_activation_exit(const char *role, int fd) {
    if (fd < 0)
        return;
    struct pollfd watch = {.fd = fd, .events = POLLIN};
    int exited = poll(&watch, 1, 1000) == 1 && (watch.revents & POLLIN);
    close(fd);
    say("SESSION_EXIT %s exited=%d\n", role, exited);
}

static void up_tracker_result(void) {
    up_activation_exit("Mapper", mapper_fd);
    up_activation_exit("TrackerStore", store_fd);
    char result[4];
    int fd = open("/run/tracker-result", O_RDONLY | O_CLOEXEC);
    ssize_t n = fd < 0 ? -1 : read(fd, result, sizeof result);
    if (fd >= 0)
        close(fd);
    say("TRACKER_STOP result=%d\n", n == 3 && !memcmp(result, "ok\n", 3));
}

static void up_setup_report(void) {
    const char *files[] = {"suw-check", "start-suw", "MSTARTUP_DONE", "NETWORK_APPS_STARTED",
        "nw-msyncd", "nw-conndlgs", "nw-mission-control", "nw-feedengine", "nw-active-syncd",
        "nw-messageserver", "nw-applifed", "nw-ombengine", "qmf-gate",
        "fajita-result-active-syncd", "fajita-result-messageserver", "fajita-result-applifed",
        "fajita-result-swipe-tutorial",
        "fajita-result-ombengine", "cherry-check", "start-cherry", "start-desktop",
        "LOAD_LAUNCHER_DONE", "OPERATOR_STARTUP_DONE", "CONNDLGS_READY", "CHERRYUI_DONE",
        "SWIPE_TUTORIAL_DONE", "DESKTOP_VISIBLE", "BASE_BOOT_DONE", "launcher-normal",
        "fajita-result-group-ext-apps", "EXT_APPS_STARTED", "INIT_DONE",
        "session-published", "runlevel-published", "startup-signals", NULL};
    for (int i = 0; files[i]; ++i) {
        char path[96], stamp[192];
        snprintf(path, sizeof path, "/run/%s", files[i]);
        if (!get(path, stamp, sizeof stamp))
            say("SETUP %s=%s\n", files[i], stamp);
    }
    char limit[32], used[32], watch[32], system[32];
#define APP_MEMORY UP_GUEST("/syspart/system/applications/standby/")
    int ready = !get(APP_MEMORY "memory.limit_in_bytes", limit, sizeof limit) &&
                !get(APP_MEMORY "memory.memsw.usage_in_bytes", used, sizeof used);
    say("SETUP memory=%s used=%s watch=%s system=%s\n", ready ? limit : "-", ready ? used : "-",
        get(APP_MEMORY "registered", watch, sizeof watch) ? "-" : watch,
        get(UP_GUEST("/syspart/registered"), system, sizeof system) ? "-" : system);
#undef APP_MEMORY
    say("SETUP marker=%d\n", !access(UP_GUEST("/var/run/suw-started"), F_OK));
    extern int up_boot_state(const char *, const char *, int);
    char count[96] = {0}, id[64] = {0};
    get(UP_GUEST("/var/local/bootcount"), count, sizeof count);
    get(UP_GUEST("/var/local/uniq_id"), id, sizeof id);
    say("SETUP boot-complete=%d\n", up_boot_state(count, id, !access(UP_GUEST("/var/run/first-boot"), F_OK)));
    char signal[32];
    say("SETUP boot desktop=%d tutorial=%d cherry=%d operator=%d launcher=%s\n",
        !access(UP_GUEST("/var/run/boot-desktop-visible"), F_OK), !access(UP_GUEST("/var/mstartup/swipe-tutorial-done"), F_OK),
        !access(UP_GUEST("/var/run/cherry-started"), F_OK), !access(UP_GUEST("/usr/bin/operator-startup"), X_OK),
        get("/run/up-signal-10", signal, sizeof signal) ? "-" : signal);
    /* Observe the real process behind invoker and D-Bus activation as
     * well as the job wrapper visible to initctl. */
    static const struct { const char *exe, *role, *module; } apps[] = {
        {"/usr/bin/mservicemapper", "Mapper", "libQtDBus.so"},
        {"/usr/lib/tracker/tracker-store", "TrackerStore", "libtracker-data.so"},
        {"/usr/bin/mstartup", "Wizard", "libmeegotouchcore.so"},
        {"/usr/bin/ovi-startup", "Cherry", "libphoneactivation.so"},
        {"/usr/bin/swipe-tutorial", "Tutorial", "libQtDeclarative.so"},
        {"/usr/bin/msyncd", "Sync", "libQtCore.so.4"},
#ifdef PR13_OVERLAY
        {"/usr/bin/invoker", "Invoker", PR13_OVERLAY_FIFO_LIBC},
#else
        {"/usr/bin/invoker", "Invoker", "libc.so.6"},
#endif
        {"/usr/bin/conndlgs", "Dialogs", "libQtGui.so.4"},
        {"/usr/bin/mission-control", "MissionLauncher", "libdbus-1.so"},
        {"/usr/lib/telepathy/mission-control-5", "Mission", "libmissioncontrol-server"},
#ifdef WCN739_DAILY
        {"/usr/lib/telepathy/mission-control-5", "MissionACL", "libfajita-call-mc.so"},
#endif
        {"/usr/sbin/as-daemon", "ActiveSync", "libQtCore.so.4"},
        {"/usr/bin/messageserver", "MessageServer", "libQtCore.so.4"},
        {"/usr/bin/applifed.x", "ApplicationLife", "libQtCore.so.4"},
        {"/usr/bin/ombengine", "Notifications", "libQtCore.so.4"},
    };
    DIR *dir = opendir("/proc");
    if (!dir)
        return;
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        int pid = atoi(entry->d_name);
        if (pid <= 1)
            continue;
        char path[64], exe[160] = {0};
        snprintf(path, sizeof path, "/proc/%d/exe", pid);
        ssize_t n = readlink(path, exe, sizeof exe - 1);
        if (n <= 0 || n >= (ssize_t)sizeof exe - 1)
            continue;
#ifdef PR13_OVERLAY
        /* The worker sees the merged prefix. Match the process root and
         * the running inode before attributing a session activation. */
        const char *program = up_guest_program(exe, 0);
        struct stat actual, expected;
        if (!program || !up_guest_root(AT_FDCWD, pid) || stat(path, &actual) ||
            lstat(exe, &expected) || !S_ISREG(expected.st_mode) ||
            actual.st_dev != expected.st_dev || actual.st_ino != expected.st_ino)
            continue;
#else
        const char *program = exe;
#endif
        if (!strcmp(program, LAUNCHER)) {
            snprintf(path, sizeof path, "/proc/%d/maps", pid);
            FILE *maps = fopen(path, "r");
            if (maps) {
                char line[256];
                while (fgets(line, sizeof line, maps)) {
#ifdef PR13_OVERLAY
                    int dialogs = up_guest_mapping(line, "/usr/bin/conndlgs");
                    int life = up_guest_mapping(line, "/usr/bin/applifed.x");
                    if (up_guest_mapping(line, "/usr/bin/call-ui")) {
                        process_report(pid, "StandbyCall", "/usr/bin/call-ui");
                        process_report(pid, "StandbyBooster", "/usr/lib/applauncherd/libmbooster.so");
                    }
#else
                    if (!strstr(line, " r-xp "))
                        continue;
                    int dialogs = strstr(line, " /usr/bin/conndlgs\n") != NULL;
                    int life = strstr(line, " /usr/bin/applifed.x\n") != NULL;
#endif
                    if (dialogs)
                        process_report(pid, "Dialogs", "/usr/bin/conndlgs");
                    if (life)
                        process_report(pid, "ApplicationLife", "/usr/bin/applifed.x");
                }
                fclose(maps);
            }
        }
        for (unsigned i = 0; i < sizeof apps / sizeof *apps; ++i) {
            if (strcmp(program, apps[i].exe))
                continue;
            if (!strcmp(apps[i].role, "Mapper"))
                up_activation_owner(pid, &mapper_fd, apps[i].role, apps[i].module);
            else if (!strcmp(apps[i].role, "TrackerStore")) {
                up_activation_owner(pid, &store_fd, apps[i].role, apps[i].module);
#ifdef DESKTOP_CHECK
                process_report(pid, "Store", apps[i].module);
#endif
            } else
                process_report(pid, apps[i].role, apps[i].module);
        }
    }
    closedir(dir);
}
#endif

void up_report(const char *phase, const struct up_snapshot *s, size_t count) {
    int session = !strcmp(phase, "session");
    int final = !strcmp(phase, "final");
    size_t limit = final && s->rows[UP_ICD].inner > 1 ? UP_COUNT : count;
#ifdef PR13_OVERLAY
    if (!strcmp(phase, "buses") && !up_bus_first.outer)
        up_bus_first = s->rows[2];
    if (session)
        limit = UP_COUNT;
#endif
    if (session) {
        up_live = *s;
        /* The one-shot player has left by the time a desktop can reattach. */
        up_live.rows[UP_PLAYER] = (struct up_owner){0};
    }
    if (final) {
        char cell[48], lock[48], done[24];
        if (!get("/run/start-celluid", cell, sizeof cell) &&
            !get("/run/start-devlock", lock, sizeof lock) &&
            !get("/run/device-lock-done", done, sizeof done))
            say("CELL cell=%s lock=%s done=%s\n", cell, lock, done);
    }
    if (final && s->rows[UP_ICD].inner > 1) {
        int icd = s->rows[UP_ICD].inner;
#ifdef WCN739_DAILY
        if (s->rows[UP_WLAN].inner > 1)
            process_report(s->rows[UP_WLAN].inner, "WLAN", "libnl.so.1");
#endif
        if (s->rows[UP_BLUEZ].inner > 1)
            process_report(s->rows[UP_BLUEZ].inner, "BlueZ", "libbluetooth.so.3");
        process_report(icd, "Internet", "libconnsettings.so.0");
        process_report(icd, "InternetPolicy", "libicd_policy_one.so");
        process_report(icd, "InternetNetwork", "libicd_network_wlan.so");
#if defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
        process_report(icd, "InternetGPRS", "libicd_network_gprs.so");
#endif
    }
    say("UP init=%s outer=%d inner=%d parent=1\n", phase, s->rows[UP_COUNT].outer, s->rows[UP_COUNT].inner);
    for (size_t i = 0; i < limit; ++i) {
        if (!up_names[i][0] || (i >= count && i < UP_BLUEZ))
            continue;
#ifdef PR13_OVERLAY
        if (i >= UP_BLUEZ && !s->rows[i].inner)
            continue;
#endif
#ifdef PR13_SETUP
        if (i == UP_FIFO-1) {
            if (!s->rows[i].inner)
                continue;
            if (final)
                process_report(s->rows[i].inner, "FeedEngine", "libFeedsCore.so.1");
        }
#endif
#ifdef WCN739_RESIDENT
        if (i == UP_WLAN && !s->rows[i].inner)
            continue;
#endif
        up_owners[i] = s->rows[i].inner;
        say("UP owner=%s job=%s outer=%d inner=%d parent=%d\n", phase, up_names[i],
            s->rows[i].outer, s->rows[i].inner, up_pid);
    }
}

/* The board supervisor also owns long job waits and USB transfers.
 * Keep servicing the same DSME socket while its main loop is occupied. */
static void up_heartbeat_poll(void) {
    if (!exited && heartbeat > 0 && pulse_start && !pulse_step(&pulses, pulse_pair[0], ms(), 0))
        heartbeat = 0;
}

#ifdef PR13_OVERLAY
unsigned up_first_boot_ms(void) {
#ifdef PR13_FIRST_BOOT_EXTRA_MS
    struct stat marker;
    if (!lstat(UP_GUEST("/var/run/first-boot"), &marker) && S_ISREG(marker.st_mode) && !marker.st_uid)
        return PR13_FIRST_BOOT_EXTRA_MS;
#endif
    return 0;
}
#endif

void up_wait(unsigned delay) {
#ifdef PR13_EARLY_RADIO
    cellular_progress();
#endif
    up_heartbeat_poll();
    poll_indicator();
    usleep(delay * 1000);
}

/* Bind only the two real board devices, after their first samples. */
static int up_sample_device(const char *path, const char *node) {
    struct stat info;
    return !stat(path, &info) && S_ISCHR(info.st_mode) &&
           !mknod(node, S_IFCHR|0400, info.st_rdev) && !chown(node, 0, 1000) && !chmod(node, 0440);
}

extern int up_input(const void *, size_t);
static int up_sample_devices(void) {
    char link[64], node[80], dir[80], src[96], dst[96], guest[112];
    ssize_t n = readlink(ACCEL_DEVICE, link, sizeof link);
    int index = n > 0 ? up_input(link, n) : -1;
    if (index < 0)
        return 0;
    snprintf(node, sizeof node, "/proc/1/root/dev/input/event%d", index);
    snprintf(dir, sizeof dir, "/run/up-input/input%d", index);
    snprintf(src, sizeof src, "/sys/class/input/input%d/poll", index);
    snprintf(dst, sizeof dst, "%s/poll", dir);
    snprintf(guest, sizeof guest, "/proc/1/root%s", dst);
    struct stat a, b;
    if (!up_sample_device(APDS_NODE, "/proc/1/root" APDS_NODE) ||
        !up_sample_device(ACCEL_DEVICE, node) || mkdir(dir, 0755) ||
        mknod(dst, S_IFREG|0600, 0) || mount(src, dst, NULL, MS_BIND, NULL) ||
        stat(src, &a) || stat(guest, &b) || a.st_dev != b.st_dev || a.st_ino != b.st_ino)
        return 0;
    say("SENSOR input=%d poll=1\n", index);
    return 1;
}

static const struct sockaddr_un pulse_address = {.sun_family = AF_UNIX, .sun_path = "/run/up-pulse"};

static int up_connect(void) {
    int fd = socket(AF_UNIX, SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC, 0);
    return fd > 1 && !connect(fd, (const struct sockaddr *)&pulse_address, sizeof pulse_address) &&
           dup2(fd, 0) == 0 && dup2(fd, 1) == 1 && !close(fd);
}

/* Accept once from the exact unprivileged child observed in this group.
 * These are separate, fixed endpoints. Neither takes a command string. */
static int up_group_listen(const struct sockaddr_un *address, int (*start)(void)) {
    int fd = socket(AF_UNIX, SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;
    if (!bind(fd, (const struct sockaddr *)address, sizeof *address) &&
        !chown(address->sun_path, 0, 1000) && !chmod(address->sun_path, 0620) &&
        !listen(fd, 1) && (!start || start()))
        return fd;
    close(fd);
    unlink(address->sun_path);
    return -1;
}

static int up_group_peer(int fd, const struct sockaddr_un *address, int slot, const char *label) {
    int client = accept4(fd, NULL, NULL, SOCK_CLOEXEC|SOCK_NONBLOCK);
    close(fd);
    unlink(address->sun_path);
    if (client < 0)
        return -1;
    struct ucred peer;
    socklen_t len = sizeof peer;
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) ||
        len != sizeof peer || !up_peer(up_owners[slot], peer.pid, peer.uid, peer.gid)) {
        close(client);
        return -1;
    }
    say("%s peer=%d uid=%u gid=%u\n", label, peer.pid, peer.uid, peer.gid);
    return client;
}

static int up_heartbeat(void) {
    int fd = up_group_listen(&pulse_address, up_mode);
    if (fd < 0)
        return 0;
    struct pollfd event = {.fd = fd, .events = POLLIN};
    if (poll(&event, 1, 500) != 1) {
        close(fd);
        unlink(pulse_address.sun_path);
        return 0;
    }
    pulse_pair[0] = up_group_peer(fd, &pulse_address, 4, "DSME");
    if (pulse_pair[0] < 0)
        return 0;
    heartbeat = up_owners[4];
    return 1;
}

static const struct sockaddr_un ohm_address = {.sun_family = AF_UNIX, .sun_path = "/run/up-ohm"};
static int ohm_listener = -1;

#ifdef WCN739_RESIDENT
/* Upstart execs MCE independently, so the old parent-to-child pipe
 * cannot be inherited. Authenticate the actual group-mce process. */
static const struct sockaddr_un radio_address = {.sun_family = AF_UNIX, .sun_path = "/run/up-radio"};
static int up_radio_connect(void) {
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    return fd >= 0 && !connect(fd, (const struct sockaddr *)&radio_address, sizeof radio_address) &&
        dup2(fd, 73) == 73 && !fcntl(73, F_SETFD, 0) && (fd == 73 || !close(fd));
}
#endif

static int up_start_policy(void) {
#ifdef WCN739_RESIDENT
    int listener = up_group_listen(&radio_address, NULL);
    if (listener < 0)
        return 0;
#endif
    ohm_listener = up_group_listen(&ohm_address, up_sensors);
#ifdef WCN739_RESIDENT
    wlan_request[0] = up_group_peer(listener, &radio_address, UP_MCE, "MCE");
    if (wlan_request[0] < 0)
        return 0;
#endif
    return ohm_listener >= 0;
}

/* Signaling can complete after the desktop starts. Consume the request
 * while polling the player, without stalling group-mce or launching twice. */
int up_ohm_take(int wait) {
    if (ohm_listener < 0)
        return ohm_listener;
    struct pollfd event = {.fd = ohm_listener, .events = POLLIN};
    if (poll(&event, 1, wait) == 0)
        return 0;
    int client = up_group_peer(ohm_listener, &ohm_address, UP_OHM, "OHM");
    ohm_listener = -1;
    return client;
}

int up_ohm_reply(int client, int pid) {
    int ok = pid > 1 && send(client, &pid, sizeof pid, MSG_NOSIGNAL) == sizeof pid;
    int error = ok ? 0 : (pid > 1 ? errno : -1);
    int delivered = !close(client) && ok;
    say("OHM forwarded=%d\n", delivered);
    if (!delivered)
        say("OHM request error=%d\n", error);
    return delivered;
}

static int up_output(const char *path, int target) {
    int fd = open(path, O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW|O_CLOEXEC, 0644);
    if (fd < 0 || dup2(fd, target) != target || fcntl(target, F_SETFD, 0))
        return 0;
    if (fd != target)
        close(fd);
    return 1;
}

static int up_publication_read(const char *path, char *buf, size_t size) {
#ifdef PR13_OVERLAY
    /* The original job opens both daemon FDs and writes the export as
     * root in shared /tmp. Read once, retaining the LF for validation. */
    extern int up_publication_line(char *, size_t);
    struct stat st;
    int fd = up_owned_log(path, 0, &st);
    if (fd < 0)
        return -1;
    ssize_t n = st.st_size > 0 && (size_t)st.st_size < size ? read(fd, buf, size) : -1;
    close(fd);
    return n > 0 && n == st.st_size && up_publication_line(buf, (size_t)n) ? 0 : -1;
#else
    return get(path, buf, size);
#endif
}

static int up_published(pid_t pid) {
    char number[32], address[128], published[192];
    if (up_publication_read("/tmp/dbus-info-pid", number, sizeof number) ||
        up_publication_read("/tmp/dbus-info-address", address, sizeof address) ||
        up_publication_read("/tmp/session_bus_address.user", published, sizeof published) ||
        !up_session_info(pid, number, address, published) ||
        setenv("DBUS_SESSION_BUS_ADDRESS", address, 1) || setenv("DBUS_SESSION_BUS_PID", number, 1))
        return 0;
#ifdef PR13_OVERLAY
    up_bus_authenticated = pid;
#endif
    say("SESSION published=%d address=1\n", pid);
    return 1;
}

#include "desktop_jobs.h"
#include "desktop_recovery.h"

static int up_spawn(void) {
#ifdef MYDOCS_PIN
    /* The verified bind is published after the pack arrives. Propagate
     * only this mount to the PR1.3 namespace and outer shutdown path. */
    if (mount(NULL, "/home/user/MyDocs", NULL, MS_SHARED, NULL))
        return 0;
#endif
    if (mkdir("/run/up-input", 0755) || !up_share_tree("/run/up-input") ||
        (mkdir("/dev/shm", 01777) && errno != EEXIST) || chmod("/dev/shm", 01777))
        return 0;
#ifdef PR13_OVERLAY
#ifdef WCN739_DAILY
    /* Neither interface exists yet. Only the board owns these mountpoints.
     * The guest sees the slave under /sys, never the parent /run/pr13. */
    if (mkdir("/run/pr13/net", 0755) || mkdir("/run/pr13/net/wlan0", 0755) ||
        mkdir("/run/pr13/net/rmnet0", 0755) || mkdir("/run/pr13/net/rmnet0/statistics", 0755) ||
        mknod("/run/pr13/net/wlan0/carrier", S_IFREG, 0) ||
        mknod("/run/pr13/net/rmnet0/statistics/rx_bytes", S_IFREG, 0) ||
        mknod("/run/pr13/net/rmnet0/statistics/tx_bytes", S_IFREG, 0) ||
        !up_share_tree("/run/pr13/net"))
        return 0;
#endif
    /* The board mixer and the guest PulseAudio daemon use this one directory. */
    if (mkdir("/var/run/pulse", 0755) || chown("/var/run/pulse", 1002, 1002))
        return 0;
#endif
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

    /* setns affects future children only. A peer outside the bus namespace
     * would be reported as PID zero by SO_PEERCRED. Keep both proc views. */
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/ns/pid", up_pid);
    up_proc = open("/proc", O_RDONLY|O_DIRECTORY|O_CLOEXEC);
    int ns = open(path, O_RDONLY|O_CLOEXEC);
    if (up_proc < 0 || ns < 0 || setns(ns, CLONE_NEWPID))
        reboot_loader();
    close(ns);
    pid_t worker = fork();
    if (worker) {
        if (worker > 1) {
            int status;
            pid_t result;
            do {
                result = waitpid(worker, &status, 0);
            } while (result < 0 && errno == EINTR);
#ifdef INSTALLED_DESKTOP
            extern int up_power_action(int);
            if (result == worker && WIFEXITED(status)) {
                int action = up_power_action(WEXITSTATUS(status));
                if (action)
                    installed_power(action);
            }
#endif
        }
        reboot_loader();
    }
    up_worker = 1;
    return jobs_listen() && !unshare(CLONE_NEWNS) &&
           !mount("proc", "/proc", "proc", MS_NOSUID|MS_NODEV|MS_NOEXEC, NULL);
}
#endif
