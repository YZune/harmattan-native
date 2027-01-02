#include "locale_mode.h"
#include "../../adapters/graphics/canvas.h"
static pid_t xpid, cpid, bridge;
#ifndef PR13_DATA
enum { data_active = 0, data_fresh = 1 };
#endif
#ifdef WITH_CHINESE
static int set_chinese_language(void) {
    return run("Set Chinese",
               (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/language",
                          SESSION_CATALOG, 0}, NULL);
}
#endif
#ifndef PR13_SETUP
static pid_t mapper;
#ifdef WITH_RETAIL_UI
static pid_t store;
#endif
#endif
#ifdef WITH_RETAIL_UI
#include <sched.h>
#include <sys/resource.h>
#include "render_cores.h"
#include "mode_device.h"
#include "battery-hal.h"
static pid_t battery_hal, battery_addon, power_provider;
#define BATTERY_LOG "/tmp/battery-hal.log"
#include "panel_input.h"
#ifdef WITH_MCOMPOSITOR
#include "compositor_session.h"
#if (defined(UI_CHECK) && !defined(POWER_CHECK)) || defined(WITH_THREADS) || defined(WCN739_WEB) || \
    defined(WCN739_SETTINGS_CHECK) || defined(WCN739_RESIDENT) || defined(PR13_DATA)
#include "launch_process.h"
#else
#define LAUNCHER "/usr/bin/applauncherd.bin"
#endif
static pid_t launcher_pid, theme_pid;
#endif

/* Restrict the rendering path to the fast cluster only on the expected
 * topology. The kernel still controls frequencies, cooling and scheduling. */
static void render_affinity(void) {
    pid_t clients[] = {cpid, xpid, bridge,
#ifdef WITH_MCOMPOSITOR
                       compositor_pid, gles_pid,
#endif
    };
    cpu_set_t cpus;
    int capacity[8] = {0};
    unsigned allowed = 0xff;
    for (unsigned j = 0; j < sizeof clients / sizeof clients[0]; ++j) {
        if (clients[j] <= 0 || sched_getaffinity(clients[j], sizeof cpus, &cpus))
            return;
        for (unsigned i = 0; i < 8; ++i)
            if (!CPU_ISSET(i, &cpus))
                allowed &= ~(1u << i);
    }
    for (unsigned i = 0; i < 8; ++i) {
        if (!(allowed & (1u << i)))
            continue;
        char path[96], value[24];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%u/cpu_capacity", i);
        if (get(path, value, sizeof value) || !number(value, &capacity[i]))
            return;
    }
    unsigned mask = render_mask(allowed, capacity);
    if (!mask)
        return;
    CPU_ZERO(&cpus);
    for (unsigned i = 0; i < 8; ++i)
        if (mask & (1u << i))
            CPU_SET(i, &cpus);
    int count = 0;
    for (unsigned j = 0; j < sizeof clients / sizeof clients[0]; ++j)
        count += !sched_setaffinity(clients[j], sizeof cpus, &cpus);
    say("CPU render_mask=%x clients=%d\n", mask, count);
}

static int screen_pair[2] = {-1, -1};
#if defined(APPS_CHECK) && defined(PR13_UPSTART)
#include "player_pcm.h"
static int player_pair[2] = {-1, -1};
#endif
static int card_pair[2] = {-1, -1};
static void pass_card_socket(int end) {
    if (end < 0)
        return;
    int fd = fcntl(end, F_DUPFD, 3);
    if (fd < 0)
        return;
    char number[16];
    snprintf(number, sizeof number, "%d", fd);
    if (setenv("FAJITA_CARD_FD", number, 1))
        close(fd);
}

static pid_t screen_service, timed_pid, renderer;
static pid_t system_bus_pid, session_bus_pid, config_pid, sensor_pid;
#ifdef PROBE_CONNECTIVITY
static pid_t icd_pid;
#endif
#ifdef PROBE_CELLULAR
static pid_t cellular_pid;
#endif
#if defined(PROBE_LOCK)
#define SENSOR_WINDOW "--lock"
#elif defined(PROBE_LOCAL_ACTIONS) || defined(PROBE_MEDIA) || defined(PROBE_OFFICE) || defined(PROBE_FEEDS) || defined(PROBE_VIDEO) || defined(PROBE_ACCOUNTS) || defined(PROBE_MAIL) || defined(PROBE_SYNC) || defined(PROBE_SHARE) || defined(PROBE_TRANSFER) || defined(PROBE_APPGL) || defined(PROBE_ANGRYBIRDS) || defined(PROBE_CAMERA) || defined(PROBE_TERMINAL) || defined(PROBE_MAPS) || defined(PROBE_DRIVE) || defined(PROBE_MAPS_CLEAN) || defined(PROBE_DRIVE_CLEAN) || defined(PROBE_HISTORY) || defined(PROBE_PHONE) || defined(PROBE_DENSITY) || defined(MOTION_CHECK) || defined(POWER_CHECK)
/* Include the bright application pages after the dark launcher. */
#define SENSOR_WINDOW "--display"
/* The ALS channel can stay at its initial zero through startup.
 * Observe the longer replays for the same 90 seconds as
 * interactive sessions without delaying any input or extending a boot. */
#elif defined(APPS_CHECK) || defined(DESKTOP_CHECK) || defined(PROBE_SEARCH) || \
    (defined(SETTINGS_CHECK) && !defined(PROBE_NAME)) || \
    (!defined(UI_CHECK) && !defined(WITH_STANDALONE) && !defined(WITH_PERFORMANCE) && !defined(LIVE_SESSION))
#define SENSOR_WINDOW "--watch"
#else
#define SENSOR_WINDOW NULL
#endif
static pid_t sensor_observer;
static FILE *sensor_output;
#define SENSOR_LOG "/tmp/sensor-check.log"
static struct power_hold power_hold;
static long shutdown_since;
static int forward_power(int pressed) {
    if (mode_keys < 0 || mce_pid <= 0 || !mode_event(mode_keys, EV_KEY, KEY_POWER, pressed))
        return 0;
    if (pressed)
        power_hold = (struct power_hold){ms(), 0};
    else
        power_hold.up = ms();
#ifdef UI_CHECK
    say("POWER_EDGE down=%d ms=%ld\n", pressed, pressed ? power_hold.down : power_hold.up);
#endif
    return 1;
}
#endif
#ifdef SYSTEM_UI
static pid_t system_ui, heartbeat;
#endif
static int exited;
#ifdef HOT_TIME
static const char *time_adapter = "/usr/lib/libfajita-time-device.so";
#endif
#ifdef WITH_RESIDENT
#include "power_menu.h"
static int menu_input = -1;
#endif
#ifdef WCN739_RESIDENT
/* Only the MCE input adapter gets the write end. No terminal or USB input. */
static int wlan_request = -1;
#endif
#if defined(WCN739_STATION) || defined(WCN739_DAILY) || defined(PR13_NETWORKS)
#include <sys/prctl.h>
/* Only pinned radio daemons get capabilities, never MCE, GUI or bus clients. */
static void station_user(const char *exe) {
    unsigned caps = 0;
#ifdef PR13_NETWORKS
    if (!strcmp(exe, "/usr/sbin/bluetoothd"))
        caps = (1u << 12) | (1u << 13); /* HCI control and raw sockets */
#endif
#if !defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
    if (!strcmp(exe, "/usr/sbin/wlancond")
#ifndef WCN739_DAILY
        || !strcmp(exe, "/usr/bin/eapd.real")
#endif
    )
        caps = (1u << 12) | (1u << 13); /* NET_ADMIN, NET_RAW */
    if (!strcmp(exe, "/usr/sbin/icd2"))
        caps = (1u << 10) | (1u << 12) | (1u << 13); /* also DHCP port 68 */
#endif
    if (caps && prctl(PR_SET_KEEPCAPS, 1L, 0L, 0L, 0L))
        _exit(119);
    as_user();
    if (!caps)
        return;
    struct { unsigned version; int pid; } header = {0x20080522u, 0};
    struct { unsigned effective, permitted, inheritable; } data[2] = {{caps, caps, caps}, {0, 0, 0}};
    if (syscall(SYS_capset, &header, data) || prctl(PR_SET_KEEPCAPS, 0L, 0L, 0L, 0L))
        _exit(120);
    for (int bit = 0; bit < 32; bit++)
        if ((caps & (1u << bit)) && prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, (long)bit, 0L, 0L))
            _exit(121);
    if (prctl(PR_SET_NO_NEW_PRIVS, 1L, 0L, 0L, 0L))
        _exit(122);
}
#endif
#include "boost_group.h"
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
static unsigned count_cgroup_pids(const char *group) {
    char path[64], buf[4096];
    snprintf(path, sizeof path, "/sys/fs/cgroup/%s/cgroup.procs", group);
    FILE *f = fopen(path, "r");
    if (!f)
        return 0;
    unsigned count = 0;
    while (fgets(buf, sizeof buf, f)) {
        if (buf[0] >= '0' && buf[0] <= '9')
            ++count;
    }
    fclose(f);
    return count;
}

static void report_boost_cgroups(void) {
    FILE *fail = fopen("/run/boost-assign-fail", "r");
    if (fail) {
        char line[256];
        while (fgets(line, sizeof line, fail))
            say("%s", line);
        fclose(fail);
    }
    if (!cgroup_ready)
        return;
    say("GOV cgroups ui=%u apps=%u\n",
        count_cgroup_pids("ui"), count_cgroup_pids("apps"));
}
#endif
#ifdef WITH_RETAIL_UI
static void session_client(const char *path) {
    if (!strcmp(path, "/usr/bin/smartsearch")) {
        /* load-launcher spaces out the stock jobs. Wait in this
         * child for the original miner's first pass on a fresh home. */
        for (int i = 0; i < 250; ++i) {
            if (!access("/home/user/.cache/tracker/first-index.txt", R_OK) &&
                !access("/home/user/.cache/tracker/miner-applications-locale.txt", R_OK))
                break;
            usleep(20000);
        }
    }
    if ((!strcmp(path, "/usr/bin/contactsd")
#ifdef PROBE_HISTORY
         || !strcmp(path, "/bin/history-check")
#elif defined(PROBE_LOCAL_ACTIONS)
         || !strcmp(path, "/bin/local-actions")
#endif
        ) &&
        (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-contactsd.so", 1)))
        _exit(125);
#ifdef PROBE_OFFICE
    if (!strcmp(path, "/usr/lib/tracker/tracker-miner-fs") && !seed_documents())
        _exit(124);
#endif
#ifdef PROBE_MEDIA
    if (!strcmp(path, "/usr/lib/tracker/tracker-miner-fs") && !seed_playlist())
        _exit(124);
#endif
#ifdef PROBE_VIDEO
    if (!strcmp(path, "/usr/lib/tracker/tracker-miner-fs") && !seed_videos())
        _exit(124);
#endif
#if (defined(DESKTOP_CHECK) && !defined(PR13_OVERLAY)) || defined(PROBE_SHARE) || defined(PROBE_MEDIA)
    if (!strcmp(path, "/usr/lib/tracker/tracker-miner-fs") && !seed_pictures())
        _exit(124);
#endif
}
#endif

#define QMAFW_PROGRAM "/usr/bin/qmafw-dbus-wrapper"
#ifdef PR13_OVERLAY
static int up_guest_root(int base, int pid);
#endif

static pid_t launch(const char *name, char *const args[]) {
    int f = open(name, O_WRONLY | O_CLOEXEC | O_TRUNC | O_CREAT, 0600);
    if (f < 0)
        return -1;
    pid_t pid = fork();
    if (!pid) {
        dup2(f, 1);
        dup2(f, 2);
        close(f);
#ifdef WITH_RETAIL_UI
        if ((!strcmp(args[0], MCE_PROGRAM) && !mode_namespace()) ||
            (!strcmp(args[0], "/usr/bin/sysuid") && !panel_namespace()))
            _exit(124);
        /* Only this child and the PR1.3 calendar script see the writable
         * launcher directory. Home and other clients keep the system tree. */
        if (!strcmp(args[0], "/bin/screen-service") &&
            (dup2(screen_pair[0], 0) < 0 || dup2(mode_status[1], MODE_STATUS_FD) < 0 ||
             fcntl(MODE_STATUS_FD, F_SETFD, 0) || unshare(CLONE_NEWNS) ||
             mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL) ||
             mount("/home/user/.local/share", "/usr/share/applications", NULL, MS_BIND, NULL)))
            _exit(125);
        if (!strcmp(args[0], "/bin/xbridge") &&
            (dup2(screen_pair[1], 0) < 0 || dup2(panel_mt, PANEL_FD) < 0 || fcntl(PANEL_FD, F_SETFD, 0)))
            _exit(125);
        /* Filesystem Unix sockets still reach clients. No external interfaces. */
        if (!strcmp(args[0], "/usr/bin/Xorg") && unshare(CLONE_NEWNET))
            _exit(124);
#ifdef PROBE_CONNECTIVITY
        if (!strcmp(args[0], "/usr/sbin/icd2") && unshare(CLONE_NEWNET))
            _exit(124);
#endif
#ifdef PROBE_CELLULAR
        if (!strcmp(args[0], "/bin/cellular") && (dup2(cellular_pair[0], 0) < 0 || unshare(CLONE_NEWNET)))
            _exit(124);
#endif
#endif
#ifdef WITH_RESIDENT
        if (!strcmp(args[0], POWER_PROGRAM) && dup2(menu_input, 0) < 0)
            _exit(125);
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
        if (cgroup_ready) {
            const char *group = boost_group(args[0]);
            if (group) {
                char cgpath[64];
                snprintf(cgpath, sizeof cgpath, "/sys/fs/cgroup/%s/cgroup.procs", group);
                int cg = open(cgpath, O_WRONLY | O_CLOEXEC);
                int saved = 0;
                if (cg < 0 || write(cg, "0", 1) != 1)
                    saved = errno ? errno : EIO;
                if (cg >= 0)
                    close(cg);
                if (saved) {
                    int rf = open("/run/boost-assign-fail",
                                  O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
                    if (rf >= 0) {
                        dprintf(rf, "GOV assign_failed=%s group=%s errno=%d\n",
                                args[0], group, saved);
                        close(rf);
                    }
                }
            }
        }
#endif
#ifdef PR13_OVERLAY
        /* Join the retail filesystem as seen by PID 1, including its Pulse,
         * D-Bus and media adapter mounts. Keep the worker as direct parent. */
        if ((!strcmp(args[0], QMAFW_PROGRAM)
#if defined(PR13_DATA) && !defined(INSTALLED_DESKTOP)
             || !strcmp(args[0], "/usr/bin/invoker")
#endif
#ifdef WITH_RESIDENT
             || !strcmp(args[0], POWER_PROGRAM)
#endif
            ) && (!up_guest_root(AT_FDCWD, 1) || chroot("/proc/1/root") || chdir("/")))
            _exit(125);
#endif
        if (strcmp(args[0], "/bin/xbridge")) {
#if defined(WCN739_STATION) || defined(WCN739_DAILY)
            station_user(args[0]);
#else
            as_user();
#endif
        }
#ifdef WITH_MCOMPOSITOR
        bind_gles(args[0]);
#ifdef SHARED_SCREEN
        pass_screen_fds(args[0]);
#endif
#ifdef WCN739_PHONE
        if (!strcmp(args[0], "/bin/dbus-daemon") && args[1] && !strcmp(args[1], "--session") &&
            setenv("LD_PRELOAD", "/usr/lib/libfajita-call-peer.so", 1))
            _exit(125);
#endif
#ifdef HOT_TIME
        if (!strcmp(args[0], "/usr/bin/timed") &&
            (getuid() != 1000 || setenv("LD_PRELOAD", time_adapter, 1)))
            _exit(125);
#else
        if (!strcmp(args[0], "/usr/bin/timed") &&
            (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-time-device.so", 1)))
            _exit(125);
#endif
        if (!strcmp(args[0], BATTERY_ADDON) &&
            (getuid() != 1000 || setenv("HALD_DIRECT_ADDR", BATTERY_ADDRESS, 1) ||
             setenv("UDI", BATTERY_UDI, 1)))
            _exit(125);
        if (!strcmp(args[0], DSME_PROGRAM) &&
            (getuid() != 1000 || dup2(pulse_pair[1], 0) < 0 || dup2(pulse_pair[1], 1) < 0 ||
             setenv("LD_PRELOAD", "/usr/lib/libfajita-mode-peer.so", 1) ||
             setenv("BOOTSTATE", "USER", 1)))
            _exit(125);
        if (!strcmp(args[0], MCE_PROGRAM) &&
            (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-mode-input.so", 1)))
            _exit(125);
        if (!strcmp(args[0], LAUNCHER) && (getuid() != 1000 ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-session.so /usr/lib/libfajita-dcp.so" RASTER_EXTRA, 1)))
            _exit(125);
#if defined(APPS_CHECK) && defined(PR13_UPSTART)
        if (!strcmp(args[0], QMAFW_PROGRAM) &&
            (dup2(player_pair[1], PLAYER_PCM_FD) < 0 || fcntl(PLAYER_PCM_FD, F_SETFD, 0)))
            _exit(125);
#endif
        if (!strcmp(args[0], QMAFW_PROGRAM) &&
            (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-media.so", 1) ||
             setenv("GST_PLUGIN_PATH", "/usr/lib/fajita-mpi", 1) ||
             setenv("GST_REGISTRY", "/tmp/video-registry", 1)))
            _exit(125);
        if (!strcmp(args[0], "/usr/bin/meego-im-uiserver") &&
            (getuid() != 1000 || setenv("LD_PRELOAD", RASTER_LIB, 1)))
            _exit(125);
#endif
#ifdef WITH_RETAIL_UI
        if ((!strcmp(args[0], "/usr/bin/ohm-session-agent") || !strcmp(args[0], "/usr/bin/contactsd") ||
             !strcmp(args[0], "/usr/bin/smartsearch") || !strcmp(args[0], "/usr/bin/feedengine") ||
             !strcmp(args[0], "/usr/lib/tracker/tracker-miner-fs")) && setpriority(PRIO_PROCESS, 0, 5))
            _exit(125);
        session_client(args[0]);
        if (!strcmp(args[0], "/usr/bin/meegotouchhome")) {
            if (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-paint.so" RASTER_EXTRA
                                           " /usr/lib/fajita-app-gl/libGLESv2.so", 1) ||
                setenv("FAJITA_APP_GL_PRELOAD", "1", 1))
                _exit(125);
            pass_card_socket(card_pair[0]);
        } else if (!strcmp(args[0], "/usr/bin/drive-qml")) {
            if (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/fajita-app-gl/libGLESv2.so", 1))
                _exit(125);
        } else if (!strcmp(args[0], "/bin/xbridge")) {
            pass_card_socket(card_pair[1]);
        }
        if (!strcmp(args[0], "/usr/bin/sysuid") &&
            (getuid() != 1000 || setenv("PULSE_DBUS_SERVER", VOLUME_ADDRESS, 1) ||
             setenv("LD_PRELOAD", RASTER_LIB, 1)))
            _exit(125);
#endif
#ifndef INSTALLED_DESKTOP
        alarm(LIFETIME + 5);
#endif
        execv(args[0], args);
        dprintf(2, "Failed to exec %s, errno=%d\n", args[0], errno);
        _exit(127);
    }
    close(f);
    return pid;
}
#ifdef WITH_RETAIL_UI
static void start_sensor_check(void) {
    sensor_observer = launch(SENSOR_LOG, (char *[]){"/bin/sensor-check", SENSOR_WINDOW, NULL});
    if (sensor_observer > 0)
        sensor_output = fopen(SENSOR_LOG, "re");
}
#endif
#if defined(UI_CHECK) || defined(WITH_RETAIL_UI)
#if defined(PROBE_DRIVE_CLEAN) || defined(PROBE_TERMINAL)
static int process_gone(int pid) {
    if (pid <= 1)
        return 1;
    char path[64], line[512];
    snprintf(path, sizeof path, "/proc/%d/stat", pid);
    FILE *f = fopen(path, "r");
    if (!f)
        return 1;
    int gone = 1;
    if (fgets(line, sizeof line, f)) {
        char *end = strrchr(line, ')');
        if (end && end[1] == ' ')
            gone = end[2] == 'Z' || end[2] == 'X' || end[2] == 'x';
    }
    fclose(f);
    return gone;
}
#endif

#ifdef PR13_OVERLAY
extern const char *up_guest_program(const char *, int);
extern int up_guest_mapping(const char *, const char *);

/* The retained outer /proc descriptor and the worker's /proc use different
 * PID numbers. Compare the actual root directory in the corresponding view. */
static int up_guest_root(int base, int pid) {
    char path[64];
    struct stat observed, merged;
    snprintf(path, sizeof path, "%s%d/root", base == AT_FDCWD ? "/proc/" : "", pid);
    return !fstatat(base, path, &observed, 0) && !stat("/run/pr13/merged", &merged) &&
           observed.st_dev == merged.st_dev && observed.st_ino == merged.st_ino;
}
#endif

#define QT_IMAGE_FORMATS "/usr/lib/qt4/plugins/imageformats/"
static void process_report(int pid, const char *role, const char *library) {
    char buf[140], exe[160] = {0};
    if (pid <= 1)
        return;
    snprintf(buf, sizeof buf, "/proc/%d/exe", pid);
    ssize_t length = readlink(buf, exe, sizeof exe - 1);
    if (length <= 0 || length >= (ssize_t)sizeof exe - 1)
        return;
    const char *program = exe;
#ifdef PR13_OVERLAY
    const char *guest = up_guest_program(exe, 1);
    if ((guest || !strcmp(exe, QMAFW_PROGRAM)) && !up_guest_root(AT_FDCWD, pid))
        return;
    if (guest)
        program = guest;
#endif
    /* /proc/PID/exe is root-owned for a non-dumpable daemon even
     * after it dropped privileges. Check all four credential fields. */
    snprintf(buf, sizeof buf, "/proc/%d/status", pid);
    FILE *f = fopen(buf, "r");
    if (!f)
        return;
    char line[512];
    int uid = -1, gid = -1, real, effective, saved, fs;
    while (fgets(line, sizeof line, f)) {
        if (sscanf(line, "Uid: %d %d %d %d", &real, &effective, &saved, &fs) == 4 &&
            real == effective && real == saved && real == fs)
            uid = real;
        if (sscanf(line, "Gid: %d %d %d %d", &real, &effective, &saved, &fs) == 4 &&
            real == effective && real == saved && real == fs)
            gid = real;
    }
    fclose(f);
    snprintf(buf, sizeof buf, "/proc/%d/maps", pid);
    f = fopen(buf, "r");
    if (!f)
        return;
    int qt = 0, specific = 0, cpu = 0;
#ifdef PR13_OVERLAY
    const int exact = !strcmp(library, PR13_OVERLAY_FIFO_LIBC) || !strncmp(library, "/usr/bin/", 9) ||
                      !strcmp(library, "/usr/lib/applauncherd/libmbooster.so") ||
                      !strncmp(library, QT_IMAGE_FORMATS, sizeof QT_IMAGE_FORMATS - 1) ||
                      !strncmp(library, "/usr/lib/gstreamer-0.10/", sizeof "/usr/lib/gstreamer-0.10/" - 1) ||
                      !strcmp(role, "FeedbackWakeup") || !strcmp(role, "CallPeer");
#endif
    while (fgets(line, sizeof line, f)) {
        qt |= strstr(line, "libQtGui.so") != NULL;
#ifdef PR13_OVERLAY
        if (exact)
            specific |= up_guest_mapping(line, library);
        else
#endif
            specific |= strstr(line, library) != NULL;
        cpu |= strstr(line, "qemu") != NULL;
    }
    fclose(f);
    say("PROCESS %s %s pid=%d QtGui=%d %s=%d emulation=%d\n", role, program, pid, qt, library, specific,
        cpu);
    say("OWNER %s pid=%d uid=%d gid=%d\n", role, pid, uid, gid);
}
#if defined(PR13_OVERLAY) && defined(UI_CHECK)
static void jpeg_modules(int pid, const char *am, const char *qt) {
    process_report(pid, am, QT_IMAGE_FORMATS "libamjpegplugin.so");
    process_report(pid, qt, QT_IMAGE_FORMATS "libqjpeg.so");
}
#endif
#undef QT_IMAGE_FORMATS
#ifdef PROBE_TERMINAL
#include "terminal_check.h"
#endif
#if defined(UI_CHECK) && !defined(POWER_CHECK)
static void boosted_module(int pid, const char *app, const char *role, const char *library) {
    say("BOOSTED %s %s pid=%d\n", role, app, pid);
    process_report(pid, role, library);
}

#ifndef SETTINGS_CHECK
static int boosted(const char *app, const char *role, const char *library) {
    int pid;
    app_processes("", &app, &pid, 1);
    if (pid > 1)
        boosted_module(pid, app, role, library);
    return pid;
}
#endif
#if defined(PROBE_HISTORY) || defined(PROBE_LOCAL_ACTIONS)
static void report_message_store(int messages) {
    if (messages > 1) {
        boosted_module(messages, "/usr/bin/messaging-ui", "MessageStore", "libqsparqltrackerdirect.so");
        boosted_module(messages, "/usr/bin/messaging-ui", "MessageContacts", "libqtcontacts_tracker.so");
    }
}
#endif
#if defined(DESKTOP_CHECK) || defined(PROBE_PHONE) || defined(PROBE_HISTORY)
#include "phone_threads.h"
static void report_phone(int pid) {
    cpu_set_t cpus;
    if (pid <= 1 || sched_getaffinity(pid, sizeof cpus, &cpus) || CPU_COUNT(&cpus) != 1)
        return;
    for (int i = 0; i < 8; ++i)
        if (CPU_ISSET(i, &cpus))
            say("CPU phone=%d core=%d threads=%d\n", pid, i, phone_threads(pid, i, 0));
}

static void report_history_clients(void) {
    int phone = boosted("/usr/bin/call-history", "Phone", "libdialerui0.so");
    report_phone(phone);
    if (phone > 1)
        boosted_module(phone, "/usr/bin/call-history", "CallHistory", "libcommhistory.so.0");
    int messages = boosted("/usr/bin/messaging-ui", "Messages", "libmessagingwidgets0.so");
    if (messages > 1)
        boosted_module(messages, "/usr/bin/messaging-ui", "MessageHistory", "libcommhistory.so.0");
#ifdef PROBE_HISTORY
    if (phone > 1) {
        boosted_module(phone, "/usr/bin/call-history", "CallStore", "libqsparqltrackerdirect.so");
        boosted_module(phone, "/usr/bin/call-history", "CallContacts", "libqtcontacts_tracker.so");
    }
    report_message_store(messages);
#elif defined(PROBE_PHONE)
    boosted("/usr/bin/messaging-ui", "Recipients", "librecipients-editor2.so.1");
#endif
}
#endif
#endif
#endif
#include "session_exit.h"
#ifdef PR13_OVERLAY
/* Read guest markers only after up_spawn has entered the retail PID view.
 * The board keeps its own /var/run. Writes use pinned directory fds. */
#define UP_GUEST(path) "/proc/1/root" path
#else
#define UP_GUEST(path) path
#endif
#ifdef WITH_MCOMPOSITOR
#include "startup_session.h"
#endif
#ifdef WITH_RETAIL_UI
#include "sysuid.h"
#include "upstart.h"
#include "xsession.h"
#include "search_peer.h"
#if defined(PROBE_CONNECTIVITY) || defined(WCN739_DRIVER) || defined(WCN739_MOBILE)
#include "connectivity.h"
#endif
#ifdef WITH_FEEDBACK
#include "feedback.h"
#endif

#ifdef PR13_OVERLAY
extern int up_bus_socket(const char *, unsigned, unsigned, unsigned, int, int, unsigned, unsigned);
static int bus_listener(pid_t pid, const char *role, const char *path, const struct stat *st) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    if (strlen(path) >= sizeof address.sun_path)
        return 0;
    strcpy(address.sun_path, path);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 0;
    struct ucred peer;
    socklen_t size = sizeof peer;
    int ok = !connect(fd, (struct sockaddr *)&address, sizeof address) &&
             !getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) && size == sizeof peer &&
             up_bus_socket(path, st->st_mode, st->st_uid, st->st_gid, pid, peer.pid, peer.uid, peer.gid);
    close(fd);
    if (ok)
        say("BUS_SOCKET %s %s mode=%o uid=%u gid=%u peer=%d peer_uid=%u peer_gid=%u\n",
            role, path, st->st_mode, st->st_uid, st->st_gid, peer.pid, peer.uid, peer.gid);
    return ok;
}
#endif

/* Like group-dbus and xsession/dbus, keep both original daemons in the
 * foreground. The system daemon and GConf start before a session exists. */
static int socket_ready(pid_t *pid, const char *role, const char *path, int bus) {
    (void)bus;
    struct stat st;
    for (int i = 0; i < 100 && *pid > 1; ++i) {
        child_status(pid, role);
        if (*pid > 1 && !lstat(path, &st) && S_ISSOCK(st.st_mode)) {
#ifdef PR13_OVERLAY
            if (bus)
                return bus_listener(*pid, role, path, &st);
#endif
            if (st.st_uid == 1000)
                return 1;
        }
        usleep(20000);
    }
    return 0;
}

static int bus_ready(pid_t *pid, const char *role, const char *path) {
    if (!socket_ready(pid, role, path, 1))
        return 0;
    process_report(*pid, role, "libexpat.so");
#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
    if (pid == &session_bus_pid)
        process_report(*pid, "CallPeer", "/usr/lib/libfajita-call-peer.so");
#endif
    return 1;
}

static void report_sound(void) {
    FILE *peer_log = fopen("/tmp/lock-peer.log", "re");
    if (peer_log) {
        char line[128];
        int server, count, level;
        while (fgets(line, sizeof line, peer_log)) {
            if (sscanf(line, "PULSE count=%d", &count) == 1)
                say("PULSE count=%d\n", count);
            if (sscanf(line, "PULSE protocol=%d", &count) == 1)
                say("PULSE protocol=%d\n", count);
            if (sscanf(line, "PULSE peer=%d steps=%d current=%d", &server, &count, &level) == 3 && server > 1) {
                say("PULSE peer=%d steps=%d current=%d\n", server, count, level);
                process_report(server, "SoundServer", "libpulsecore-0.9.19.so");
                process_report(server, "MainVolume", "module-meego-mainvolume.so");
                process_report(server, "SoundProfile", "module-meego-parameters.so");
                process_report(server, "SoundBus", "module-dbus-protocol.so");
                process_report(server, "SoundSink", "module-null-sink.so");
                process_report(server, "SoundNative", "module-native-protocol-unix.so");
                process_report(server, "SoundMatch", "module-match.so");
#ifdef PR13_UPSTART
                process_report(server, "StreamRestore", "module-stream-restore.so");
#endif
                break;
            }
        }
        fclose(peer_log);
    }
}

static int start_buses(void) {
    if (setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1))
        return 0;
#ifdef PR13_UPSTART
#ifdef PR13_OVERLAY
#ifdef PR13_DATA
    int status_data = check_userdata();
    if (status_data) {
        say("PR13_DATA stage=failed rc=%d errno=%d\n", status_data, errno);
        return 0;
    }
#endif
    /* The data volume already has its own Calendar DB. */
    if (!data_active && !copy_calendar(open("/run/pr13/lower/etc/skel/.calendar/db",
                                            O_RDONLY | O_CLOEXEC | O_NOFOLLOW)))
        return 0;
#endif
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
    /* The original tracker-miner job starts directly. Populate MyDocs as
     * user before the guest can begin discovery, without replacing that job. */
    int status;
    pid_t seed = fork();
    if (!seed) {
        as_user();
        alarm(8);
        _exit(seed_pictures() ? 0 : 124);
    }
    if (seed < 0 || waitpid(seed, &status, 0) != seed || !WIFEXITED(status) || WEXITSTATUS(status))
        return 0;
#endif
    if (!up_spawn())
        return 0;
#ifdef PR13_DATA
    if (data_active) {
        if (!store_guest())
            return 0;
        say("PR13_DATA guest=1\n");
    }
#endif
    if (!up_boot())
        return 0;
    system_bus_pid = up_owners[0];
    config_pid = up_owners[1];
#else
    system_bus_pid = launch("/tmp/system-bus.log", (char *[]){"/bin/dbus-daemon", "--system", "--nofork", NULL});
#endif
    if (!bus_ready(&system_bus_pid, "SystemBus", "/var/run/dbus/system_bus_socket") ||
        !run("PR1.3 system bus", (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus",
             "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames", NULL}, "org.freedesktop.DBus"))
        return 0;
#ifndef PR13_UPSTART
    config_pid = launch("/tmp/gconf.log", (char *[]){"/usr/lib/gconf2/gconfd-2", NULL});
#endif
    if (config_pid <= 1 || setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1))
        return 0;
#ifdef PR13_UPSTART
#if defined(PR13_OVERLAY) && defined(WITH_CHINESE)
    /* group-dbus has started gconfd on the system bus. The xsession/dbus
     * login shell reads this key once in /etc/profile.d/language.sh, then
     * the session daemon passes LANG to each directly activated client. */
    if (!data_active || data_fresh) {
        if (!set_chinese_language() ||
            !run("GConf locale", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/i18n/language", 0},
                 SESSION_CATALOG "\n"))
            return 0;
    }
#endif
    if (!up_desktop())
        return 0;
    session_bus_pid = up_owners[2];
#else
    session_bus_pid = launch("/tmp/session-bus.log", (char *[]){"/bin/dbus-daemon", "--session", "--nofork", NULL});
    char pid[24];
    snprintf(pid, sizeof pid, "%d", session_bus_pid);
#endif
    return bus_ready(&session_bus_pid, "SessionBus", "/tmp/bus") &&
#ifdef PR13_UPSTART
        up_published(session_bus_pid) &&
#else
        !setenv("DBUS_SESSION_BUS_PID", pid, 1) &&
        mode_property("/tmp/session_bus_address.user", "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n", 0) &&
#endif
        run("PR1.3 qdbus ListNames", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus",
            "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames", NULL}, "org.freedesktop.DBus");
}
#endif
#ifdef WITH_RESIDENT
#include "power_service.h"
#endif
#ifdef UI_CHECK
#include "launch_check.h"
#endif
#include "session_graphics.h"
/* The session bus inherits these variables for .service activation.
 * The PR1.3 invoker hands its caller's environment to the M booster. */
static void session_environment(void) {
    setenv("DISPLAY", ":0", 1);
    setenv("PATH", "/usr/bin:/bin", 1);
    setenv("XDG_DATA_DIRS", "/usr/share", 1);
    setenv("XDG_CONFIG_HOME", "/home/user/.config", 1);
    setenv("XDG_CACHE_HOME", "/home/user/.cache", 1);
    setenv("XDG_DATA_HOME", "/home/user/.local/share", 1);
#ifdef WITH_MCOMPOSITOR
    session_graphics(1);
#else
    session_graphics(0);
#endif
#ifndef WITH_RETAIL_UI
    setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
#endif
    setenv("LANG", SESSION_LANG, 1);
    setenv("LC_ALL", SESSION_LANG, 1);
    setenv("M_OUTPUT_LEVEL", "warning", 1);
#ifdef PROBE_DRIVE
    mkdir("/home/user/.config/Nokia", 0700);
    chown("/home/user/.config/Nokia", 1000, 1000);
    int dfd = open("/home/user/.config/Nokia/Drive.ini", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (dfd >= 0) {
        static const char seed[] = "[GeneralSettings]\nssoDone=true\n";
        if (write(dfd, seed, sizeof seed - 1) != (ssize_t)(sizeof seed - 1) ||
            fchown(dfd, 1000, 1000))
            say("UI_TEST failed=drive-config\n");
        close(dfd);
    } else {
        say("UI_TEST failed=drive-config-open\n");
    }
#endif
}
#if defined(HOT_KERNEL) || defined(HOT_DISPLAY)
#include "hot_modules.h"
#endif
#ifdef LIVE_SESSION
#include "live_session.h"
#endif
static void seed_preferences(void) {
#ifdef WITH_CAMERA
    /* The sensor has no OMAP scene processor. Start with the factory
     * automatic settings in this fresh user profile. */
    run("Camera defaults", (char *[]){"/usr/bin/gconftool-2", "-t", "int", "-s",
        "/apps/camera-ui/settings/stillScene", "0", "/apps/camera-ui/settings/stillIso", "0",
        "/apps/camera-ui/settings/stillWhiteBalance", "0", "/apps/camera-ui/settings/stillColourFilter", "0", 0}, NULL);
    run("Camera EV", (char *[]){"/usr/bin/gconftool-2", "-t", "float", "-s",
        "/apps/camera-ui/settings/stillExposureValue", "0", 0}, NULL);
    run("Camera faces", (char *[]){"/usr/bin/gconftool-2", "-t", "bool", "-s",
        "/apps/camera-ui/settings/stillFaceTrackingEnabled", "false", 0}, NULL);
#endif
#ifdef WITH_CHINESE
#ifndef PR13_OVERLAY
    set_chinese_language();
#endif
    run("Set dates",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/lc_time",
                   SESSION_LANG, 0},
        NULL);
    run("GConf dates", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/i18n/lc_time", 0},
        SESSION_LANG);
#ifdef WITH_RETAIL_UI
    run("Set region",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/region",
                   SESSION_LANG, 0}, NULL);
    run("Set locale formats",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s",
                   "/meegotouch/i18n/lc_numeric", SESSION_LANG,
                   "/meegotouch/i18n/lc_monetary", SESSION_LANG,
                   "/meegotouch/i18n/lc_timeformat24h", "24",
                   "/meegotouch/i18n/lc_collate", SESSION_LANG, 0}, NULL);
#endif
    /* Retain the factory English layout first. Use the two native entries
     * listed by /etc/meego-input-method-configuration/virtual-keyboard/zh. */
    char layouts[] = "/meegotouch/inputmethods/onscreen/enabled";
    run("Dual layout",
        (char *[]){"/usr/bin/gconftool-2", "-t", "list", "--list-type=string", "-s", layouts,
                   "[libmeego-keyboard.so,en_gb.xml,libmeego-keyboard.so,zh_cn_pinyin.xml]", 0},
        NULL);
    run("GConf Pinyin", (char *[]){"/usr/bin/gconftool-2", "-g", layouts, 0}, "zh_cn_pinyin.xml");
#endif
}

#ifdef WCN739_DAILY
static void prepare_view(void) {
#else
static void start_view(void) {
#endif
#if defined(WITH_RETAIL_UI) && !defined(PR13_OVERLAY)
    if (chown("/var/opt/rovio/angrybirdsfreemagic", 1000, 1000))
        reboot_loader();
#endif
    mkdir("/dev/shm", 01777);
    chmod("/dev/shm", 01777);
    start_log();
#ifndef WITH_RETAIL_UI
    session_environment();
#endif
#ifdef POWER_CONTEXT
    /* The unprivileged stock cache builder needs its RAM-only output directory. */
    if (chown("/usr/share/contextkit/providers", 1000, 1000))
        reboot_loader();
    int cache_ok =
        run("ContextKit directory", (char *[]){"/usr/bin/update-contextkit-providers", 0}, NULL);
    if (chown("/usr/share/contextkit/providers", 0, 0))
        reboot_loader();
    if (cache_ok) {
#ifdef WITH_RETAIL_UI
        power_provider = launch("/tmp/power.log", (char *[]){"/bin/power-context", 0});
        if (!socket_ready(&power_provider, "Power context", "/tmp/.bmesrv", 0))
            return;
        battery_hal = launch(BATTERY_LOG, (char *[]){"/bin/battery-hal", NULL});
        if (!socket_ready(&battery_hal, "battery-hal", BATTERY_SOCKET, 0))
            return;
        battery_addon = launch("/tmp/hald-addon-bme.log", (char *[]){BATTERY_ADDON, NULL});
#else
        pid_t provider = launch("/tmp/power.log", (char *[]){"/bin/power-context", 0});
        usleep(380000);
        child_status(&provider, "Power context");
#endif
        run("ContextKit subscriber", (char *[]){"/bin/power-context", "--check", 0},
            "CONTEXT verified capacity=");
    }
#endif
#ifdef WITH_RETAIL_UI
#ifndef PR13_UPSTART
    child_status(&config_pid, "gconf");
#endif
    process_report(config_pid, "GConf", "libgconf-2.so");
#else
    pid_t config = launch("/tmp/gconf.log", (char *[]){"/usr/lib/gconf2/gconfd-2", 0});
    usleep(450000);
    child_status(&config, "gconf");
#endif
    run("GConf theme", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/theme/name", 0},
        "blanco");
    if (!data_active || data_fresh)
        seed_preferences();
#if defined(WITH_IME) && !defined(WITH_RETAIL_UI)
    /* XTest and the panel bridge expose one pointer. With multitouch on,
     * PR1.3 MImAbstractKeyArea ignores the core mouse press. */
    char single_key[] = "/meegotouch/inputmethods/multitouch/enabled";
    run("Single pointer",
        (char *[]){"/usr/bin/gconftool-2", "-t", "bool", "-s", single_key, "false", 0}, NULL);
    run("GConf multitouch", (char *[]){"/usr/bin/gconftool-2", "-g", single_key, 0}, "false");
#endif
    run("PR1.3 services",
        (char *[]){"/usr/bin/qdbus",
#ifdef WITH_RETAIL_UI
                   "--system",
#endif
                   "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.ListNames", 0},
        "org.gnome.GConf");
#ifdef PR13_SETUP
    run("Activation cold", (char *[]){"/bin/bus-check", "activation", "cold", NULL}, NULL);
#else
    mapper = launch("/tmp/mapper.log", (char *[]){"/usr/bin/mservicemapper", 0});
#ifdef WITH_RETAIL_UI
    store = launch("/tmp/store.log", (char *[]){"/usr/lib/tracker/tracker-store", 0});
#endif
    usleep(300000);
    child_status(&mapper, "mapper");
#ifdef WITH_RETAIL_UI
    process_report(mapper, "Mapper", "libQtDBus.so");
#endif
    run("PR1.3 service mapper",
        (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.ListNames", 0},
        "com.nokia.MServiceFw");
#endif
#ifdef WITH_RETAIL_UI
    if (mkdir("/var/log", 0700) || chown("/var/log", 1000, 1000) || !panel_input()) {
        say("PANEL_INPUT setup=0 errno=%d\n", errno);
        return;
    }
    say("PANEL_INPUT setup=1\n");
    /* The retail binary has no TCP transport. Asking it to disable that
     * transport is fatal. Keep it in the private network namespace above.
     * +bs permits per-window backing requests from the EGL driver. */
#ifdef SHARED_SCREEN
    prepare_screen_fds();
#endif
#ifdef PR13_UPSTART
    if (raster_fd < 0 || !jobs_touch())
        return;
    xpid = up_graphics(UP_X);
#else
    xpid = launch("/tmp/xserver.log",
                  (char *[]){"/usr/bin/Xorg", ":0", "-dpi", "254", "+bs",
                             "-noreset", "-nocursor", "-fp", "built-ins", 0});
#endif
#ifdef SHARED_SCREEN
    if (raster_fd >= 0) {
        close(render_pair[0]);
        close(scan_pair[0]);
    }
#endif
#else
    xpid = launch("/tmp/xserver.log",
                  (char *[]){"/usr/bin/Xvfb", ":0", "-screen", "0", X_SCREEN, "-dpi", "254",
                             "-nolisten", "tcp", "-noreset", "-nocursor", "-extension", "GLX",
                             "-fp", "built-ins", 0});
#endif
    for (int i = 0; i < 55; i++) {
        if (!access("/tmp/.X11-unix/X0", F_OK))
            break;
#ifndef PR13_UPSTART
        child_status(&xpid, "server");
#endif
        if (xpid <= 0)
            return;
        usleep(50000);
    }
    usleep(250000);
#ifndef PR13_UPSTART
    child_status(&xpid, "server");
#endif
#ifdef WCN739_DAILY
}

/* Xorg can start when the DSP writers appear. Wait for their first
 * sample before group-mce so the OHM plugin's synchronous request and
 * all desktop channel handoffs can be serviced without a gap. */
static void start_view(void) {
#endif
    if (xpid <= 0)
        return;
#ifdef SYSTEM_UI
#ifdef WITH_RETAIL_UI
    if (!mode_devices())
        return;
#ifdef PR13_UPSTART
    if (!up_heartbeat())
        return;
    pulse_start = pulses.last = ms();
#else
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, pulse_pair))
        return;
    pulse_start = pulses.last = ms();
    heartbeat = launch("/tmp/dsme.log", (char *[]){DSME_PROGRAM, DSME_ARGUMENTS, NULL});
    close(pulse_pair[1]);
#endif
#else
    heartbeat = launch("/tmp/heartbeat.log", (char *[]){"/bin/heartbeat", 0});
#endif
    for (int i = 0; i < 25 && access("/dev/shm/iphb", F_OK); i++)
        usleep(20000);
#ifndef PR13_UPSTART
    child_status(&heartbeat, "Heartbeat");
#endif
    if (heartbeat <= 0 || access("/dev/shm/iphb", F_OK))
        return;
    say("Heartbeat pid=%d\n", heartbeat);
#ifdef WITH_RETAIL_UI
    /* Failed optional card transport leaves the original Qt path usable. */
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, card_pair))
        card_pair[0] = card_pair[1] = -1;
#if defined(APPS_CHECK) && defined(PR13_UPSTART)
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, player_pair))
        return;
#endif
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, screen_pair))
        return;
#ifdef WITH_FEEDBACK
    prepare_feedback();
#endif
#ifdef PR13_UPSTART
    if (!volume_input())
        return;
#else
    start_policy();
    timed_pid = launch("/tmp/timed.log", (char *[]){"/usr/bin/timed", NULL});
    if (timed_pid <= 0)
        return;
#endif
#ifdef PR13_UPSTART
    if (!up_sample_devices() || !up_start_policy())
        return;
    mce_pid = up_owners[UP_MCE];
    policy_pid = up_owners[UP_OHM];
    sensor_pid = up_owners[UP_SENSOR];
#else
    mce_pid = launch("/tmp/mce.log", (char *[]){MCE_PROGRAM, "--force-stderr", "--quiet", NULL});
    if (mce_pid <= 0)
        return;
    sensor_pid = launch("/tmp/sensord.log", (char *[]){"/usr/sbin/sensord", NULL});
    if (sensor_pid <= 0)
        return;
#endif
    screen_service = launch("/tmp/lock-peer.log", (char *[]){"/bin/screen-service", 0});
#ifdef SCREEN_REPLAY_DRAIN
    /* The observer must be the sole owner of its end so the bridge can
     * see EOF when the observer consumes the final half-close and exits. */
    close(screen_pair[0]);
    screen_pair[0] = -1;
#endif
    close(mode_status[1]);
    mode_status[1] = -1;
    if (screen_service <= 0)
        return;
    usleep(200000);
    child_status(&screen_service, "screen-service");
    if (screen_service <= 0) {
        report_sound();
        return;
    }
#ifdef WITH_MCOMPOSITOR
    /* The M component cache needs the real PR1.3 theme socket before
     * prewarming. Limit write access to this RAM directory to startup. */
#ifdef PR13_OVERLAY
    int guest_run = up_open_run();
    struct stat run_stat;
    if (guest_run < 0 || fstat(guest_run, &run_stat) || !S_ISDIR(run_stat.st_mode) ||
        run_stat.st_uid || run_stat.st_gid || (run_stat.st_mode & 07777) != 01777) {
        if (guest_run >= 0)
            close(guest_run);
        return;
    }
    start_indicator(guest_run);
    int run_closed = !close(guest_run);
    theme_pid = run_closed && mpi_pid > 1 ? up_graphics(UP_THEME) : 0;
#else
    if (chown("/var/run", 0, 1000) || chmod("/var/run", 01770))
        return;
#ifdef PR13_UPSTART
    start_indicator();
    if (mpi_pid <= 1)
        return;
    theme_pid = up_graphics(UP_THEME);
#else
    theme_pid = launch("/tmp/theme.log", (char *[]){"/usr/bin/mthemedaemon", NULL});
#endif
#endif
    struct stat service;
    int ready = 0;
    for (int i = 0; i < 60 && theme_pid > 0; ++i) {
        usleep(50000);
#ifndef PR13_UPSTART
        child_status(&theme_pid, "mthemedaemon");
#endif
        if (!lstat(UP_GUEST("/var/run/m.mthemedaemon"), &service) && S_ISSOCK(service.st_mode) &&
            service.st_uid == 1000) {
            ready = 1;
            break;
        }
    }
#ifndef PR13_OVERLAY
    if (chmod("/var/run", 0755) || chown("/var/run", 0, 0))
        return;
#endif
    say("THEME pid=%d ready=%d\n", theme_pid, ready);
    if (theme_pid <= 0 || !ready) {
#ifdef UI_CHECK
        launch_check();
#endif
        return;
    }
#ifdef PR13_UPSTART
    /* In --boot-mode the retail daemon defers its booster caches. */
    launcher_pid = up_graphics(UP_LAUNCHER);
    if (launcher_pid <= 1)
        return;
#else
    start_indicator();
#endif
    if (!start_renderer(0))
        return;
#ifdef PR13_UPSTART
    usleep(1000000); /* group-desktop waits one second before sysuid. */
#else
    usleep(500000);
#endif
    poll_compositor(0);
#ifndef PR13_UPSTART
    child_status(&compositor_pid, "mcompositor");
#endif
    child_status(&gles_pid, "gles-worker");
    child_status(&app_hub_pid, "app-gles-hub");
    if (compositor_pid <= 0 || gles_pid <= 0 || app_hub_pid <= 0)
        return;
    process_report(app_hub_pid, "AppGLHub", "ld-musl-aarch64.so.1");
#endif
    setenv("QT_IM_MODULE", "MInputContext", 1);
#endif
#ifdef PR13_UPSTART
    system_ui = up_graphics(UP_SYSUI);
#else
    system_ui =
        launch("/tmp/sysuid.log", (char *[]){"/usr/bin/sysuid",
#ifndef WITH_RETAIL_UI
                                             "-local-theme",
#endif
                                             "-graphicssystem",
                                             "raster", "-target",
#ifdef WITH_RETAIL_UI
                                             QT_TARGET,
#else
                                             "Default",
#endif
                                             0});
#endif
    say("System UI pid=%d\n", system_ui);
#ifdef WITH_RETAIL_UI
    unsetenv("QT_IM_MODULE");
#endif
    usleep(800000);
#ifndef PR13_UPSTART
    child_status(&system_ui, "System UI");
#endif
#ifdef WITH_RETAIL_UI
    if (system_ui <= 0)
        return;
#endif
#endif
#ifdef UI_CHECK
#ifdef HOT_DISPLAY
    /* Install the first transfer provider before the bridge can request it. */
    if (!module_trials()) {
        say("Early return: RAM display trial setup failed\n");
        exited = 1;
        return;
    }
#endif
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--ui-check", 0});
#else
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--interactive", 0});
#endif
#ifdef WITH_RETAIL_UI
#ifdef SHARED_SCREEN
    if (raster_fd >= 0) {
        close(scan_pair[1]);
        close(raster_fd);
        raster_fd = -1;
    }
#endif
    close(panel_mt);
    panel_mt = -1;
    close(screen_pair[1]);
    if (card_pair[1] >= 0)
        close(card_pair[1]);
#endif
    /* Start clients once the display observer is listening for their maps. */
    for (int i = 0; i < 40 && access("/tmp/observer-ready", F_OK); i++)
        usleep(25000);
#ifdef WITH_MCOMPOSITOR
    start_animation();
#endif
#ifdef WITH_IME
    setenv("QT_IM_MODULE", "MInputContext", 1);
#ifdef PR13_UPSTART
    pid_t ime = up_graphics(UP_IME);
    if (ime <= 1)
        return;
#else
    pid_t ime =
        launch("/tmp/ime.log", (char *[]){"/usr/bin/meego-im-uiserver", "-software",
                                          "-graphicssystem", "raster", "-target", QT_TARGET,
#ifndef WITH_RETAIL_UI
                                          "-fixed-orientation", QT_ROTATION,
#endif
                                          0});
#endif
    unsetenv("QT_IM_MODULE");
#ifdef PR13_UPSTART
    if (!jobs_keyboard_id(ime))
        return;
#else
    if (ime > 0) {
        char pid[40];
        snprintf(pid, sizeof pid, "%d", ime);
        int f = open("/tmp/ime.pid", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (f >= 0) {
            write(f, pid, strlen(pid));
            close(f);
        }
    }
#endif
    usleep(700000);
#ifndef PR13_UPSTART
    child_status(&ime, "Maliit");
#endif
#endif
#ifdef WITH_RETAIL_UI
    setenv("QT_IM_MODULE", "MInputContext", 1);
#elif defined(TOUCH_CONTEXT)
    setenv("QT_IM_MODULE", "FajitaTouch", 1);
#endif
#ifdef WITH_MCOMPOSITOR
#ifndef PR13_UPSTART
    /* The M booster prewarms Qt before accepting any invoker request.
     * The input server and Nokia mtev driver must already be available. */
    /* The original shell script reserves 50 bytes in argv for the
     * application name. Supply that padding directly in this initramfs. */
    launcher_pid = launch("/tmp/launcher.log", (char *[]){LAUNCHER,
                          "                                                  ", NULL});
#endif
    for (int i = 0; i < 60 && launcher_pid > 0 && access("/tmp/boostm", F_OK); ++i) {
        usleep(50000);
#ifndef PR13_UPSTART
        child_status(&launcher_pid, "applauncherd");
#endif
    }
    say("LAUNCHER pid=%d ready=%d\n", launcher_pid, !access("/tmp/boostm", F_OK));
    if (launcher_pid <= 0 || access("/tmp/boostm", F_OK)) {
#ifdef PR13_OVERLAY
        extern void up_graphics_failure(int, int);
        up_graphics_failure(UP_LAUNCHER, launcher_pid);
#endif
#ifdef UI_CHECK
        launch_check();
#endif
        return;
    }
#endif
#ifdef WITH_RETAIL_UI
#ifdef PR13_OVERLAY
    /* The updater writes through screen-service's private mount. Keep the
     * original entry until that script publishes the first dated icon. */
    const char *calendar = "/home/user/.local/share/calendar.desktop";
#else
    const char *calendar = "/usr/share/applications/calendar.desktop";
#endif
    for (int i = 0; i < 100 && access(calendar, R_OK); ++i)
        usleep(20000);
    if (access(calendar, R_OK))
        return;
#ifdef PR13_OVERLAY
    const char *pending = UP_GUEST("/usr/share/applications/.calendar-link");
    if (symlink(calendar, pending) || rename(pending, UP_GUEST("/usr/share/applications/calendar.desktop")))
        return;
#endif
#endif
#ifdef PR13_UPSTART
    cpid = up_graphics(UP_HOME);
#else
    cpid = launch("/tmp/home.log",
                  (char *[]){"/usr/bin/meegotouchhome", "-graphicssystem", "raster",
                             "-target", QT_TARGET, "-fullscreen",
#ifndef WITH_RETAIL_UI
                             "-fixed-orientation", QT_ROTATION,
#endif
                             0});
#endif
#ifdef WITH_RETAIL_UI
    if (cpid <= 1)
        return;
#ifdef WITH_MCOMPOSITOR
    mpi_home = ms();
#if defined(PR13_UPSTART) && !defined(PR13_SETUP)
    if (!run("Desktop Home launch", (char *[]){"/usr/bin/qdbus", "com.nokia.meegotouchhome",
             "/org/maemo/m", "com.nokia.MApplicationIf.launch", NULL}, NULL))
        return;
#endif
#endif
#ifdef WITH_FEEDBACK
    start_feedback();
#endif
    unsetenv("QT_IM_MODULE");
#ifdef PROBE_CONNECTIVITY
    if (!start_connectivity()) {
        say("ICD startup failed\n");
        exited = 1;
        return;
    }
#endif
#ifndef PR13_UPSTART
    start_session_jobs();
#endif
#endif
#ifdef WITH_MCOMPOSITOR
    process_report(xpid, "XServer", "dummy_drv.so");
    process_report(xpid, "XInput", "mtev.so");
    process_report(xpid, "XScreen", "libfb.so");
    process_report(xpid, "XRecord", "librecord.so");
    process_report(xpid, "XExtensions", "libextmod.so");
    process_report(compositor_pid, "Compositor", "libmcompositor.so.1");
    process_report(compositor_pid, "Swipe", "libnokiaswipeextension.so");
    process_report(theme_pid, "Theme", "libQtSvg.so.4");
    process_report(launcher_pid, "Launcher", "libapplauncherd.so");
    process_report(compositor_pid, "Graphics", "libGLESv2.so");
    process_report(gles_pid, "Freedreno", "libgallium-25.2.7.so");
#endif
    say("X pid=%d Home pid=%d bridge pid=%d\n", xpid, cpid, bridge);
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    report_boost_cgroups();
#endif
#ifdef WITH_RETAIL_UI
    if (card_pair[0] >= 0)
        close(card_pair[0]);
    /* qmkeyd2 opens the keypad on demand when the original volume
     * extension subscribes. Inspect it only once sysuid is running. */
#ifndef PR13_UPSTART
    child_status(&heartbeat, "Heartbeat");
    child_status(&mce_pid, "mce");
    child_status(&timed_pid, "timed");
#endif
    process_report(timed_pid, "TimeService", "libtimed.so.0");
    process_report(timed_pid, "TimeDevice", "libfajita-time-device.so");
    run("PR1.3 timed owner",
        (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.time", NULL}, NULL);
    process_report(heartbeat, "State", "/lib/dsme/state.so");
    process_report(heartbeat, "Heartbeat", "/lib/dsme/heartbeat.so");
    process_report(heartbeat, "Wakeups", "/lib/dsme/iphb.so");
    process_report(heartbeat, "StateBus", "/lib/dsme/dbusproxy.so");
    process_report(mce_pid, "Display", "/usr/lib/mce/modules/libdisplay.so");
    process_report(mce_pid, "BatteryMode", "/usr/lib/mce/modules/libbattery.so");
    process_report(mce_pid, "PowerSaving", "/usr/lib/mce/modules/libpowersavemode.so");
    report_sound();
    process_report(battery_addon, "BatteryAddon", "libhal.so.1");
    FILE *battery = fopen(BATTERY_LOG, "re");
    if (battery) {
        char line[160];
        int pid, level, bars, maximum, mv, signal_level;
        while (fgets(line, sizeof line, battery))
            if (sscanf(line, "BATTERY_HAL pid=%d capacity=%d bars=%d/%d mv=%d signal=%d",
                       &pid, &level, &bars, &maximum, &mv, &signal_level) == 6)
                say("BATTERY_HAL pid=%d capacity=%d bars=%d/%d mv=%d signal=%d\n",
                    pid, level, bars, maximum, mv, signal_level);
        fclose(battery);
    }
    process_report(mce_pid, "Inactivity", "/usr/lib/mce/modules/libinactivity.so");
    process_report(mce_pid, "Ambient", "/usr/lib/mce/modules/libfilter-brightness-als.so");
    process_report(mce_pid, "Proximity", "/usr/lib/mce/modules/libproximity.so");
#ifndef PR13_UPSTART
    child_status(&sensor_pid, "sensord");
#endif
    process_report(sensor_pid, "SensorService", "libsensorfw.so.1");
#if !defined(PR13_SETUP) || !defined(UI_CHECK)
    start_sensor_check();
#endif
#ifndef PR13_SETUP
    process_report(store, "TrackerStore", "libtracker-data.so");
#endif
#ifdef WCN739_MOBILE
    if (
#ifndef WCN739_MOBILE_LIVE
        mkdir("/run/mobile-frames", 0700) ||
#endif
        symlink("/xl/lib/ca-certificates.crt", "/etc/ssl/certs/ca-certificates.crt") ||
#ifdef PR13_OVERLAY
        symlink("/run/fajita-resolv", "/etc/resolv.conf")
#elif defined(WCN739_DAILY)
        /* DNS must work before a GPRS adapter exists, including without coverage. */
        symlink("/var/run/resolv.conf.wlan0", "/etc/resolv.conf") ||
        !prepare_pid("/var/run/wlancond.pid") || !prepare_pid("/var/run/eap.pid") ||
        !prepare_pid("/var/run/dhcp-params.conf") || !prepare_pid("/var/run/resolv.conf.wlan0")
#else
        !prepare_pid("/var/run/icd2.pid")
#endif
    )
        say("MOBILE pid-file-error\n");
#endif
#ifdef PR13_UPSTART
    start_session_jobs();
#endif
    run("PR1.3 bus owners", (char *[]){"/bin/bus-check", NULL}, "BUSES distinct=1");
#ifdef PROBE_CELLULAR
    run("PR1.3 cellular before", (char *[]){"/bin/cellular", "before", NULL}, "CELL before ");
#endif
#ifdef PROBE_CONNECTIVITY
    run("PR1.3 ICD before", (char *[]){"/bin/bus-check", "before", NULL}, "ICD before active=0");
#endif
    for (int i = 0; i < 250 && smartsearch > 1 && !search_index_ready(); ++i) {
#ifdef PR13_UPSTART
        up_wait(20);
#else
        usleep(20000);
#endif
    }
    report_session_jobs();
    report_search_peer(smartsearch, "startup");
    poll_policy();
#ifndef UI_CHECK
    /* Replays inspect these same services after the scripted interaction. */
    sysuid_check();
#endif
    say("POLICY input=%d manager=%d context=%d\n", key_reader_ready(), policy_pid > 0, context_pid > 0);
    render_affinity();
#endif
#ifdef TOUCH_CONTEXT
    unsetenv("QT_IM_MODULE");
#endif
}
#ifdef HOT_TIME
#include "hot_time.h"
#endif
#ifdef PROBE_SHARE
static void launch_share(void) {
    launch("/tmp/share.log", (char *[]){"/usr/bin/invoker", "--type=m", "/usr/bin/share-ui",
        "file:///home/user/MyDocs/Pictures/Jeremy_Dower.jpg", NULL});
}
#endif
#ifdef PROBE_TRANSFER
static void launch_transfer(void) {
    launch("/tmp/transfer.log", (char *[]){"/usr/bin/transfer-ui", "--showUI", NULL});
}
#endif

#ifdef PROBE_VIDEO
static void inspect_video(void) {
    int vpid = boosted("/usr/bin/video-suite", "Video", "libvsvideowidget.so.1");
    if (vpid > 1)
        process_report(vpid, "VideoQuery", "libfajita-query.so");
    boosted("/usr/bin/video-suite", "VideoTracker", "libqtsparqltrackerextensions.so.0");
}
#endif

#ifdef PROBE_MEDIA
#include "media_probe.h"
#endif
static void check_view(void) {
    poll_display_exit();
#ifdef PROBE_MEDIA
    poll_media();
#endif
#ifdef UI_CHECK
    launch_check();
#endif
    if (exited)
        return;
    pump_log();
#ifndef PR13_UPSTART
    child_status(&xpid, "server");
    child_status(&cpid, "Home");
#endif
#ifdef WITH_MCOMPOSITOR
    poll_compositor(0);
    poll_indicator();
#if defined(MYDOCS_CHECK) || (defined(PR13_DATA) && !defined(INSTALLED_DESKTOP))
    /* Exercise the original compositor before idle blanking even when
     * the paired storage diagnostic runs without manual input. */
    static pid_t activation;
    if (!activation && !access("/tmp/mpi-done", F_OK)
#ifdef PR13_DATA
        && !access(UP_GUEST("/var/local/bootcount"), F_OK) &&
        access(UP_GUEST("/var/run/first-boot"), F_OK) && errno == ENOENT
#endif
    ) {
#if defined(PR13_DATA_WRITE) || defined(PR13_DATA_READ)
        data_probe();
#endif
#ifdef PR13_DATA
        /* Use the exact calc.desktop Exec line. Let the supervisor service
         * the launcher while the original invoker waits for the M booster. */
        activation = launch("/tmp/storage-invoker.log", (char *[]){"/usr/bin/invoker", "--splash",
            "/usr/share/themes/blanco/meegotouch/images/splash/meegotouch-calculator-splash.jpg",
            "--type=m", "/usr/bin/calc", NULL});
#else
        activation = -1;
        run("Storage foreground", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus",
            "/org/freedesktop/DBus", "org.freedesktop.DBus.StartServiceByName", "com.nokia.calc", "0", NULL}, NULL);
#endif
    }
#ifdef PR13_DATA
    child_status(&activation, "storage-invoker");
#endif
#endif
#ifdef PR13_UPSTART
    if (!jobs_monitor()) {
        say("Early return: graphics reattachment failed\n");
        exited = 1;
        return;
    }
#endif
    child_status(&mpi_worker, "startup-renderer");
#ifndef PR13_UPSTART
    child_status(&compositor_pid, "mcompositor");
#endif
    child_status(&gles_pid, "gles-worker");
    child_status(&app_hub_pid, "app-gles-hub");
#endif
#ifdef WITH_RETAIL_UI
    child_status(&power_provider, "Power context");
    child_status(&battery_hal, "battery-hal");
    child_status(&battery_addon, "hald-addon-bme");
#ifndef PR13_UPSTART
    child_status(&system_bus_pid, "SystemBus");
    child_status(&session_bus_pid, "SessionBus");
#endif
#ifdef WITH_FEEDBACK
    poll_feedback();
#endif
#ifndef PR13_UPSTART
    child_status(&sensor_pid, "sensord");
#endif
#if defined(PR13_SETUP) && defined(UI_CHECK)
    /* The short observer compares both orientation angles. Its five
     * seconds start when the compositor has a desktop to measure. */
    if (!sensor_observer && !access(UP_GUEST("/var/run/boot-desktop-visible"), F_OK))
        start_sensor_check();
#endif
    pid_t observing = sensor_observer;
    child_status(&sensor_observer, "sensor-check");
    if (sensor_output) {
        /* Report complete numeric records during the observation window.
         * A partial USB capture still lacks the final exit and totals. */
        clearerr(sensor_output);
        char line[128];
        unsigned lux, near, dark, bright, changes, edges;
        while (fgets(line, sizeof line, sensor_output)) {
            if (!strchr(line, '\n') && feof(sensor_output)) {
                fseek(sensor_output, -(long)strlen(line), SEEK_CUR);
                break;
            }
            int pose, side, flat, covered, x, y, z;
            unsigned count, turns, sides, stability, age;
            if (!strncmp(line, "SENSOR mismatch ", 16)) {
                int node, als, ps, dim, light;
                if (sscanf(line, "SENSOR mismatch device=%u,%d qt=%d,%d context=%d,%d",
                           &lux, &node, &als, &ps, &dim, &light) == 6)
                    say("SENSOR mismatch device=%u,%d qt=%d,%d context=%d,%d\n",
                        lux, node, als, ps, dim, light);
                continue;
            }
            if (sscanf(line, "SENSOR desktop=%d window=%d", &x, &y) == 2)
                say("SENSOR desktop=%d window=%d\n", x, y);
            if (sscanf(line, "SENSOR pose=%d side=%d flat=%d covered=%d mg=%d,%d,%d",
                       &pose, &side, &flat, &covered, &x, &y, &z) == 7)
                say("SENSOR pose=%d side=%d flat=%d covered=%d mg=%d,%d,%d\n",
                    pose, side, flat, covered, x, y, z);
            if (sscanf(line, "SENSOR held=%d side=%d age=%u mg=%d,%d,%d",
                       &pose, &side, &age, &x, &y, &z) == 6)
                say("SENSOR held=%d side=%d age=%u mg=%d,%d,%d\n", pose, side, age, x, y, z);
            if (sscanf(line, "SENSOR accel=%u turns=%u sides=%u stability=%u",
                       &count, &turns, &sides, &stability) == 4)
                say("SENSOR accel=%u turns=%u sides=%u stability=%u\n", count, turns, sides, stability);
            if (sscanf(line, "SENSOR client=meego lux=%u near=%u dark=%u bright=%u",
                       &lux, &near, &dark, &bright) == 4)
                say("SENSOR client=meego lux=%u near=%u dark=%u bright=%u\n", lux, near, dark, bright);
            if (sscanf(line, "SENSOR observed changes=%u edges=%u", &changes, &edges) == 2)
                say("SENSOR observed changes=%u edges=%u\n", changes, edges);
        }
        if (sensor_observer < 0) {
            fclose(sensor_output);
            sensor_output = NULL;
        }
    }
    /* Collect the service mappings once on exit, including a rejected
     * light reading. The observer's actual status remains in the report. */
    if (observing > 0 && sensor_observer < 0) {
        process_report(sensor_pid, "SensorALS", "/usr/lib/sensord/libalssensor.so");
        process_report(sensor_pid, "SensorLightDevice", "/usr/lib/sensord/libalsadaptor.so");
        process_report(sensor_pid, "SensorPS", "/usr/lib/sensord/libproximitysensor.so");
        process_report(sensor_pid, "SensorProxDevice", "/usr/lib/sensord/libproximityadaptor.so");
        process_report(sensor_pid, "SensorAccelDevice", "/usr/lib/sensord/libaccelerometeradaptor.so");
        process_report(sensor_pid, "SensorAlign", "/usr/lib/sensord/libcoordinatealignfilter.so");
        process_report(sensor_pid, "SensorAccelChain", "/usr/lib/sensord/libaccelerometerchain.so");
        process_report(sensor_pid, "SensorAccel", "/usr/lib/sensord/libaccelerometersensor.so");
        process_report(sensor_pid, "SensorInterpreter", "/usr/lib/sensord/liborientationinterpreter.so");
        process_report(sensor_pid, "SensorPoseChain", "/usr/lib/sensord/liborientationchain.so");
        process_report(sensor_pid, "SensorPose", "/usr/lib/sensord/liborientationsensor.so");
        process_report(sensor_pid, "SensorContext", "/usr/lib/sensord/libcontextsensor.so");
    }
#ifndef PR13_UPSTART
    child_status(&config_pid, "gconf");
#endif
#ifndef PR13_SETUP
    child_status(&mapper, "mapper");
#endif
#ifdef PROBE_CONNECTIVITY
    child_status(&icd_pid, "icd2");
#endif
#ifdef PROBE_CELLULAR
    child_status(&cellular_pid, "cellular");
#endif
#ifndef PR13_UPSTART
    child_status(&heartbeat, "Heartbeat");
    child_status(&mce_pid, "mce");
    child_status(&timed_pid, "timed");
#endif
#if defined(HOT_KERNEL) || defined(HOT_DISPLAY)
    if (bridge > 0 && !module_trials()) {
        say("Early return: RAM module trial failed\n");
        exited = 1;
        return;
    }
#endif
#ifdef LIVE_SESSION
    if (bridge > 0 && !live_poll()) {
        say("Early return: rejected live diagnostic\n");
        exited = 1;
        return;
    }
#endif
#ifdef HOT_TIME
    if (timed_pid > 0 && bridge > 0 && !clock_trials()) {
        say("Early return: RAM clock trial failed\n");
        exited = 1;
        return;
    }
#endif
    poll_policy();
#ifndef PR13_UPSTART
    child_status(&system_ui, "System UI");
#endif
#ifndef PR13_SETUP
    child_status(&store, "tracker-store");
#endif
    poll_session_jobs();
    if (!renderer && !access("/run/loaded", R_OK)) {
        renderer = launch("/dev/null", (char *[]){QMAFW_PROGRAM,
                          "/usr/lib/qmafw-plugin/libqmafw-gst-renderer-plugin.so", 0});
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
        int ids = open("/run/thread-pids", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (ids >= 0) {
            dprintf(ids, "%d %d %d %d %d\n", cpid, xpid, bridge, system_ui, renderer);
            close(ids);
        }
#endif
    }
    child_status(&renderer, "media-service");
#if defined(APPS_CHECK) && defined(PR13_UPSTART)
    struct player_meter pcm;
    while (recv(player_pair[0], &pcm, sizeof pcm, MSG_DONTWAIT) == sizeof pcm)
        say("MUSIC stream=%u rate=%u channels=%u frames=%u\n",
            pcm.stream, pcm.rate, pcm.channels, pcm.reported);
#endif
#endif
#ifdef UI_CHECK
    static int checked;
    static long release_at;
#ifdef DESKTOP_CHECK
    static int original;
    if (!original && !access("/run/ui-first-book", F_OK)) {
        original = 1;
        boosted("/usr/bin/contacts", "FirstBook", "libqtcontacts_tracker.so");
    }
#endif
#ifdef SETTINGS_CHECK
    const char *dcp = "/usr/bin/duicontrolpanel.launch";
    const char *requests[] = {"/run/ui-battery", "/run/ui-about", "/run/ui-clock", "/run/ui-twelve",
#ifdef PROBE_WALLPAPER
                              "/run/ui-wallpaper",
#else
                              "/run/ui-settings",
#if defined(PR13_OVERLAY) && !defined(PROBE_NAME)
                              "/run/ui-wallpaper",
#endif
#endif
    };
    for (size_t i = 0; i < sizeof requests / sizeof requests[0]; ++i) {
        char applet[32];
        int owner;
        if (get(requests[i], applet, sizeof applet) || unlink(requests[i]))
            continue;
        if (!number(applet, &owner) || owner < 2 || app_role("", owner, &dcp, 1) != 0)
            say("UI_TEST failed=applet-owner\n");
#if defined(PR13_OVERLAY) && !defined(PROBE_NAME)
        else if (i == 5) {
            boosted_module(owner, dcp, "Wallpaper", "libwallpaperapplet2.so");
            jpeg_modules(owner, "WallpaperAmJpeg", "WallpaperQtJpeg");
        }
#endif
        else if (i == 4) {
            /* Another launch can overlap inspection. Use the captured
             * window's owner for all three mappings. */
#ifdef PROBE_WALLPAPER
            boosted_module(owner, dcp, "Wallpaper", "libwallpaperapplet2.so");
#else
            boosted_module(owner, dcp, "Brightness", "libdisplayapplet.so");
#endif
            boosted_module(owner, dcp, "DCP", "libduicontrolpanel.so");
            boosted_module(owner, dcp, "ControlPanelAdapter", "libfajita-dcp.so");
        } else if (i == 0) {
            boosted_module(owner, dcp, "Battery", "libbatteryapplet.so");
            boosted_module(owner, dcp, "BatteryAPI", "libqmsystem2.so.1");
            boosted_module(owner, dcp, "BatteryBackend", "libbmeipc.so.0");
        } else if (i == 1) {
            boosted_module(owner, dcp, "About", "libaboutapplet.so");
            boosted_module(owner, dcp, "QtSystemInfo", "libQtSystemInfo.so.1");
        } else {
            if (i == 2) {
                boosted_module(owner, dcp, "DateTime", "libdatetimeapplet.so");
                boosted_module(owner, dcp, "TimeAPI", "libqmsystem2.so.1");
                boosted_module(owner, dcp, "TimeClient", "libtimed.so.0");
            }
            /* The applet writes this preference directly. Read it once
             * per captured page, without sending a format request to timed. */
            run(i == 2 ? "GConf clock format" : "GConf twelve format", (char *[]){"/usr/bin/gconftool-2", "-g",
                "/meegotouch/i18n/lc_timeformat24h", NULL}, NULL);
        }
    }
#endif
    if (release_at && ms() >= release_at) {
        if (!forward_power(0))
            say("UI_TEST failed=key-up\n");
        release_at = 0;
    }
    int press_ms = !unlink("/run/ui-key") ? 170 : 0;
#ifdef POWER_CHECK
    if (!unlink("/run/ui-hold"))
        press_ms = 2400;
#endif
    if (press_ms) {
        if (release_at || !forward_power(1))
            say("UI_TEST failed=key-down\n");
        else
            release_at = power_hold.down + press_ms;
    }
#ifdef PROBE_FOLLOW
    /* The second client has its own timed inspection. In particular the
     * Accounts and Mail markers precede their provider windows. */
    static int next_checked;
    if (checked && !next_checked && !unlink("/run/ui-next")) {
        next_checked = 1;
        say("INSPECT next=" PROBE_FOLLOW "\n");
#ifdef PROBE_VIDEO
        inspect_video();
#endif
    }
#elif defined(PROBE_DRIVE) || defined(PROBE_DRIVE_CLEAN) || defined(PROBE_MAIL) || defined(PROBE_ACCOUNTS) || defined(PROBE_VIDEO)
    const int next_checked = checked;
#endif
#ifdef PROBE_OFFICE
    char *const documents[] = {"/usr/bin/tracker-sparql", "--query",
        "SELECT tracker:id(?u) nfo:fileName(?u) nie:mimeType(?u) nfo:fileLastAccessed(?u) "
        "{ ?u a nfo:Document ; nfo:fileName ?n ; tracker:available true . "
        "FILTER (!EXISTS { ?u a nfo:HelpDocument } && !EXISTS { ?u a nfo:Attachment }) } ORDER BY ?n", NULL};
    char office_id[32];
    if (checked && !get("/run/office-view", office_id, sizeof office_id) && !unlink("/run/office-view")) {
        static int views;
        const char *app = "/usr/bin/office-tools";
        int pid;
        int first = ++views == 1;
        if (number(office_id, &pid) && pid > 1 && app_role("", pid, &app, 1) == 0) {
            boosted_module(pid, app, first ? "PdfViewer" : "WordsViewer", "liboffice-tools-viewer.so");
            boosted_module(pid, app, first ? "OfficePdf" : "OfficeWords",
                           first ? "libpoppler-qt4.so.3" : "libwordsprivate.so.9");
        }
        run("PR1.3 viewer owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID",
            first ? "com.nokia.office-tools1" : "com.nokia.office-tools2", NULL}, NULL);
        run("PR1.3 Office view", documents, "Results:");
    }
#endif
#ifdef PROBE_FEEDS
    if (checked && !unlink("/run/feeds-read"))
        run("PR1.3 feed read", (char *[]){"/bin/feeds-check", "read", NULL}, "FEEDS stage=read");
#endif
#if defined(PROBE_MAPS) || defined(PROBE_MAPS_CLEAN)
    char maps_id[32];
    if (checked && !get("/run/maps-viewed", maps_id, sizeof maps_id) && !unlink("/run/maps-viewed")) {
        int pid = 0;
        if (number(maps_id, &pid) && pid > 1)
            process_report(pid, "Maps", "libQtDeclarative.so.4");
    }
#endif
#if defined(PROBE_DRIVE) || defined(PROBE_DRIVE_CLEAN)
    char drive_id[32];
    if (next_checked && !get("/run/drive-viewed", drive_id, sizeof drive_id) && !unlink("/run/drive-viewed")) {
#ifdef PROBE_DRIVE
        int pid = 0;
        if (number(drive_id, &pid) && pid > 1)
            process_report(pid, "Drive", "libQtDeclarative.so.4");
        run("PR1.3 Drive service", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus",
            "/org/freedesktop/DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID",
            "com.nokia.Drive", NULL}, NULL);
#endif
    }
#endif
#ifdef PROBE_DRIVE_CLEAN
    static int dispatch_markers_reported;
    if (checked && !dispatch_markers_reported) {
        dispatch_markers_reported = 1;
        say("DRIVE dispatch_markers=1\n");
    }
    if (checked && !get("/run/drive_clean", drive_id, sizeof drive_id) && !unlink("/run/drive_clean"))
        say("DRIVE clean=%s\n", drive_id);
    if (checked) {
        static const char *const stages[] = {"account", "resume", "reopen"};
        for (unsigned i = 0; i < sizeof stages / sizeof *stages; ++i) {
            char path[48];
            snprintf(path, sizeof path, "/run/drive_%s", stages[i]);
            char stage[160];
            if (get(path, stage, sizeof stage) || unlink(path))
                continue;
            unsigned pid = 0, opid = 0, win = 0, owin = 0;
            if (sscanf(stage, "%u %x %u %x", &pid, &win, &opid, &owin) != 4 || pid <= 1 || !win) {
                say("UI_TEST failed=drive-stage\n");
                continue;
            }
            say("DRIVE stage=%s pid=%u window=%x ovi_pid=%u ovi_window=%x\n",
                stages[i], pid, win, opid, owin);
            process_report((int)pid, "Drive", "libQtDeclarative.so.4");
            if (opid > 1 && owin) {
                process_report((int)opid, "DriveOvi", "libQtDeclarative.so.4");
                process_report((int)opid, "DriveOviPlugin", "oviplugin");
            } else
                say("UI_TEST failed=drive-ovi\n");
            run("PR1.3 Drive service", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus",
                "/org/freedesktop/DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID",
                "com.nokia.Drive", NULL}, NULL);
            if (i == 1) {
                DIR *dir = opendir("/tmp");
                struct dirent *item;
                while (dir && (item = readdir(dir))) {
                    unsigned dpid = 0;
                    if (sscanf(item->d_name, "drive_dispatch_%u", &dpid) == 1 && dpid > 1 &&
                        dpid != opid) {
                        say("DRIVE temp_dispatch pid=%u gone=%d\n", dpid,
                            process_gone((int)dpid));
                        char path[320];
                        snprintf(path, sizeof path, "/tmp/%s", item->d_name);
                        unlink(path);
                    }
                }
                if (dir)
                    closedir(dir);
            }
        }
        static const char *const exits[] = {"drive_exit_home", "drive_exit_home2"};
        for (unsigned i = 0; i < sizeof exits / sizeof *exits; ++i) {
            char path[48];
            snprintf(path, sizeof path, "/run/%s", exits[i]);
            char stage[160];
            if (get(path, stage, sizeof stage) || unlink(path))
                continue;
            unsigned pid = 0, opid = 0, owin = 0;
            if (sscanf(stage, "%u %u %x", &pid, &opid, &owin) != 3 || pid <= 1) {
                say("UI_TEST failed=drive-exit\n");
                continue;
            }
            say("DRIVE exit label=%s pid=%u gone=%d ovi_pid=%u ovi_gone=%d ovi_window=%x\n",
                exits[i], pid, process_gone((int)pid), opid, opid ? process_gone((int)opid) : 1, owin);
        }
    }
#endif
#ifdef PROBE_TERMINAL
    if (checked)
        inspect_terminal();
#endif
#ifdef PROBE_ANGRYBIRDS
    char game_id[32];
    if (checked && !get("/run/game-view", game_id, sizeof game_id)) {
        int inner = 0;
        if (unlink("/run/game-view") || !number(game_id, &inner) || inner <= 1) {
            say("UI_TEST failed=game-owner\n");
            return;
        }
        int pid = inner;
        process_report(pid, "GameGL", "/usr/lib/fajita-app-gl/libGLESv2.so");
        process_report(pid, "GameQt", "libqmeegographicssystem.so");
        process_report(pid, "GameConnectivity", "libQtConnectivity.so.1");
        process_report(pid, "GamePolicy", "libresourceqt.so.1");
        process_report(pid, "GameAudio", "libpulse.so.0");
        run("PR1.3 game playback", (char *[]){"/bin/game-audio", game_id, NULL}, "GAME playback_pid=");
        run("PR1.3 game owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.angrybirdsfreemagic", NULL}, NULL);
        FILE *log = fopen("/tmp/app-gles-hub.log", "re");
        if (log) {
            char row[256];
            for (int i = 0; fgets(row, sizeof row, log); i++) {
                if (i == GL_DIAGNOSTICS) {
                    say("GAMEGL TRUNCATED\n");
                    break;
                }
                if (gl_log_matches(row, "APPGLES hub=1") ||
                    gl_log_matches(row, "APPGLES worker=# app=#") ||
                    gl_log_matches(row, "APPGLES start worker=# app=#") ||
                    gl_log_matches(row, "GLES worker=# texture_image=1") ||
                    gl_log_matches(row, "GLES worker=# linear=1 bgra=1") ||
                    gl_log_matches(row, "GLES worker=# renderer=FD630 size=854x480 pixel=ok") ||
                    gl_log_matches(row, "GLES worker=# swaps=# draws=# uploads=# programs=# errors=0"))
                    say("GAMEGL %s", row);
                else
                    say("GAMEGL INVALID\n");
            }
            fclose(log);
        }
    }
#endif
#ifdef PROBE_APPGL
#ifdef GLES_COMPARE
    poll_egl_trials();
#endif
    char appgl_id[32];
    if (checked && !get("/run/appgl-viewed", appgl_id, sizeof appgl_id) && !unlink("/run/appgl-viewed")) {
        int apid = 0;
        if (number(appgl_id, &apid) && apid > 1)
            process_report(apid, "AppGLTest", "libGLESv2.so");
        FILE *af = fopen("/tmp/appgl-test.log", "re");
        if (af) {
            char row[300];
            int lines = 0;
            while (lines < 128 && fgets(row, sizeof row, af)) {
                say("APPGLAPP %s", row);
                ++lines;
            }
            if (fgets(row, sizeof row, af))
                say("APPGLAPP TRUNCATED\n");
            fclose(af);
        }
#ifndef GLES_COMPARE
        if (egl_image_pid > 0) {
            int st = 0;
            for (int w = 0; w < 50 && waitpid(egl_image_pid, &st, WNOHANG) == 0; ++w)
                usleep(100000);
        }
        if (egl_image_worker > 0) {
            int st = 0;
            for (int w = 0; w < 20 && waitpid(egl_image_worker, &st, WNOHANG) == 0; ++w)
                usleep(100000);
        }
        report_egl_image_test();
#endif
        FILE *hf = fopen("/tmp/app-gles-hub.log", "re");
        if (hf) {
            char row[300];
            int lines = 0;
            while (lines < 384 && fgets(row, sizeof row, hf)) {
                if (strstr(row, "GLES ") || strstr(row, "APPGLES "))
                    say("APPGLHUB %s", row);
                ++lines;
            }
            if (fgets(row, sizeof row, hf))
                say("APPGLHUB TRUNCATED\n");
            fclose(hf);
        }
    }
#endif
#ifdef PROBE_SERVICES
    /* Each handoff follows a captured Home frame on this device. */
    if (checked && !unlink("/run/sync-home"))
        launch_share();
    if (checked && !unlink("/run/share-home"))
        launch_transfer();
#endif
#ifdef PROBE_TRANSFER
    char transfer_id[32];
    if (checked && !get("/run/transfer-viewed", transfer_id, sizeof transfer_id) && !unlink("/run/transfer-viewed")) {
        int tpid = 0;
        if (number(transfer_id, &tpid) && tpid > 1) {
            process_report(tpid, "Transfer", "libnokia-transfer-widgets.so.1");
            process_report(tpid, "TransferUI", "libdefault.so");
        }
        run("PR1.3 Transfer service", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.meego.transferui", NULL}, NULL);
    }
#endif
#ifdef PROBE_SHARE
    if (checked && !unlink("/run/share-viewed")) {
        int shpid = boosted("/usr/bin/share-ui", "Share", "libshare-widgets.so.0");
        if (shpid > 1)
            boosted_module(shpid, "/usr/bin/share-ui", "ShareCommon", "libshare-ui-common.so.0");
        run("PR1.3 Share service", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.share-ui", NULL}, NULL);
    }
#endif
#ifdef PROBE_SYNC
    if (checked && !unlink("/run/sync-viewed")) {
        int spid = boosted("/usr/bin/sync-ui", "Sync", "libsyncwidget.so.0");
        if (spid > 1)
            boosted_module(spid, "/usr/bin/sync-ui", "SyncTransfer", "libsynctransferui.so.0");
        run("PR1.3 SyncUI owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.syncui", NULL}, NULL);
    }
#endif
#ifdef PROBE_MAIL
#ifdef PROBE_NAVIGATION_COMMS
    static int phone_checked, mail_checked;
    if (next_checked && !phone_checked && !unlink("/run/ui-phone")) {
        phone_checked = 1;
        say("INSPECT next=phone\n");
        report_history_clients();
    }
    if (phone_checked && !mail_checked && !unlink("/run/ui-mail")) {
        mail_checked = 1;
        say("INSPECT next=mail\n");
    }
#else
    const int mail_checked = next_checked;
#endif
    if (mail_checked && !unlink("/run/mail-viewed")) {
        int mpid = boosted("/usr/bin/fenix", "Mail", "libfenix.so.0");
        if (mpid > 1)
            boosted_module(mpid, "/usr/bin/fenix", "MailPlugin", "libfenixmeegotouch.so");
        run("PR1.3 Mail owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.fenix", NULL}, NULL);
        boosted("/usr/bin/accounts-ui", "MailAccounts", "libNAccountsUI.so.1");
        run("PR1.3 AccountsUI owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.AccountsUI", NULL}, NULL);
    }
#endif
#ifdef PROBE_ACCOUNTS
    if (next_checked && !unlink("/run/accounts-viewed")) {
        int apid = boosted("/usr/bin/accounts-ui", "Accounts", "libNAccountsUI.so.1");
        if (apid > 1)
            boosted_module(apid, "/usr/bin/accounts-ui", "AccountsPlugin", "libAccountPlugin.so.1");
        boosted("/usr/lib/AccountSetup/bin/emailplugin", "AccountsProvider", "libNAccountPlugin.so.1");
        run("PR1.3 AccountsUI owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.AccountsUI", NULL}, NULL);
        run("PR1.3 AccountPlugin email", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.AccountPlugin.email", NULL}, NULL);
        struct stat db;
        if (!stat("/home/user/.accounts/accounts.db", &db) && S_ISREG(db.st_mode) && db.st_size > 0)
            say("ACCOUNTS db=%ld\n", (long)db.st_size);
    }
#endif
#ifdef PROBE_VIDEO
    char *const videos[] = {"/usr/bin/tracker-sparql", "--query",
        "SELECT tracker:id(?v) nfo:fileName(?v) nie:mimeType(?v) nfo:duration(?v) nfo:width(?v) "
        "nfo:height(?v) nie:url(?v) WHERE { ?v a nmm:Video ; tracker:available true ; "
        "nfo:fileName ?n ; nie:mimeType ?m ; nfo:duration ?d ; nfo:width ?w ; nfo:height ?h ; "
        "nie:url ?u . FILTER (?n = \"Sample.avi\") }", NULL};
    if (next_checked && !unlink("/run/video-played")) {
        process_report(mce_pid, "CallState", "libcallstate.so");
        run("PR1.3 call state", (char *[]){"/usr/bin/qdbus", "--system", "com.nokia.mce",
            "/com/nokia/mce/request", "com.nokia.mce.request.get_call_state", NULL}, NULL);
        process_report(renderer, "VideoSink", "libgstximagesink.so");
        process_report(renderer, "VideoDecoder", "libgstjpeg.so");
        process_report(renderer, "VideoCompat", "libfajita-media.so");
        run("PR1.3 VideoSuite owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.VideoSuite", NULL}, NULL);
        run("PR1.3 video index", videos, "Results:");
    }
#endif
    if (!checked && !access("/run/ui-inspect", F_OK)) {
        checked = 1;
#ifdef PROBE_DRIVE_CLEAN
        {
            int clean = access("/home/user/.config/Nokia/Drive.ini", F_OK) != 0;
            int fd = open("/run/drive_clean", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd >= 0) {
                if (dprintf(fd, "%s", clean ? "absent" : "present") <= 0)
                    clean = 0;
                close(fd);
            }
            if (!clean)
                say("UI_TEST failed=drive-clean\n");
        }
#endif
        process_report(cpid, "HomePaint", "libfajita-paint.so");
        sysuid_check();
        if (miner > 1)
            run("PR1.3 Files", (char *[]){"/usr/bin/qdbus", "org.freedesktop.Tracker1.Miner.Files",
                 "/org/freedesktop/Tracker1/Miner/Files", "org.freedesktop.Tracker1.Miner.GetStatus", NULL}, NULL);
#ifdef DESKTOP_CHECK
        run("PR1.3 pictures", (char *[]){"/usr/bin/tracker-sparql", "--query",
            "SELECT COUNT(?photo) WHERE { ?photo a nmm:Photo ; tracker:available true }", NULL}, NULL);
#ifdef FAJITA_LINUX_739
        run("Observed creation dates", (char *[]){"/usr/bin/tracker-sparql", "--query",
            "SELECT ?name tracker:id(?photo) ?date WHERE { ?photo a nmm:Photo ; tracker:available true ; "
            "nfo:fileName ?name ; nie:contentCreated ?date } ORDER BY DESC(?date) LIMIT 7", NULL}, NULL);
#endif
        run("PR1.3 photo metadata", (char *[]){"/usr/bin/tracker-sparql", "--query",
            "SELECT ?name WHERE { ?photo a nmm:Photo ; tracker:available true ; nfo:fileName ?name ; "
            "nfo:width 480 ; nfo:height 854 ; nie:contentCreated ?date } ORDER BY DESC(?date) DESC(?name)",
            NULL}, NULL);
#endif
#if defined(APPS_CHECK) || defined(DESKTOP_CHECK) || defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK) || defined(PROBE_SEARCH) || defined(PROBE_TERMINAL) || defined(PR13_UPSTART)
        char ime_id[40];
        int ime_task;
        if (!get("/tmp/ime.pid", ime_id, sizeof ime_id) && number(ime_id, &ime_task) && ime_task > 1) {
            process_report(ime_task, "Keyboard", "libmeego-keyboard.so");
            process_report(ime_task, "KeyboardRaster", "libfajita-raster.so");
#ifdef KEYBOARD_SLIDE
            process_report(ime_task, "KeyboardSlide", "libfajita-slide-check.so");
            FILE *log = fopen("/tmp/ime.log", "re");
            if (log) {
                char line[128];
                while (fgets(line, sizeof line, log)) {
                    if (!strncmp(line, "IME_SLIDE ", 10)) {
                        size_t len = strspn(line + 10, "0123456789 ");
                        say("IME_SLIDE %s", line[10+len] == '\n' ? line + 10 : "invalid\n");
                    }
                }
                fclose(log);
            }
#endif
#ifdef PROBE_FEEDBACK
            process_report(ime_task, "KeyboardFeedback", "libmeegofeedback.so.0");
#endif
        }
#endif
#ifdef PROBE_NAME
        say("PROBE case=" PROBE_NAME " isolated=1\n");
#endif
#if defined(PROBE_SHARE) && !defined(PROBE_SERVICES)
        launch_share();
#endif
#if defined(PROBE_TRANSFER) && !defined(PROBE_SERVICES)
        launch_transfer();
#endif
#ifdef PROBE_APPGL
        launch("/tmp/appgl-test.log", (char *[]){"/bin/appgl-test", NULL});
        start_egl_image_test();
#endif
#ifdef PROBE_MAPS
        run("PR1.3 maps sso", (char *[]){"/usr/bin/gconftool-2", "-t", "bool", "-s",
            "/apps/maps/SsoAuthRequired", "false", NULL}, NULL);
        launch("/tmp/maps.log", (char *[]){"/usr/bin/invoker", "--type=e", "/usr/bin/maps",
            "--no-splash-screen", "--no-positioning", NULL});
#endif
#ifdef PROBE_SYNC
        launch("/tmp/sync.log", (char *[]){"/usr/bin/invoker", "--type=m", "/usr/bin/sync-ui", NULL});
#endif
#if (defined(PROBE_PHONE) && !defined(PROBE_NAVIGATION_COMMS)) || defined(PROBE_HISTORY)
        report_history_clients();
#ifdef PROBE_HISTORY
        process_report(history_check, "HistoryWriter", "libcommhistory.so.0");
        process_report(history_check, "HistoryStore", "libqsparqltrackerdirect.so");
        process_report(history_check, "HistoryContacts", "libqtcontacts_tracker.so");
        process_report(history_check, "HistoryOwner", "libfajita-contactsd.so");
#endif
#elif defined(PROBE_LOCAL_ACTIONS)
        int messages = boosted("/usr/bin/messaging-ui", "Messages", "libmessagingwidgets0.so");
        if (messages > 1)
            boosted_module(messages, "/usr/bin/messaging-ui", "MessageHistory", "libcommhistory.so.0");
        report_message_store(messages);
        boosted("/usr/bin/contacts", "AddressBook", "libqtcontacts_tracker.so");
        process_report(local_actions, "LocalWriter", "libcommhistory.so.0");
        process_report(local_actions, "LocalStore", "libqsparqltrackerdirect.so");
        process_report(local_actions, "LocalContacts", "libqtcontacts_tracker.so");
        process_report(local_actions, "LocalOwner", "libfajita-contactsd.so");
#elif defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK)
        boosted("/usr/bin/notes", "ProbeNotes", "libminputcontext");
#ifdef PROBE_INTERACTION
        boosted("/usr/bin/calc", "Calculator", "libmeegotouchcore");
        boosted("/usr/bin/clock", "Clock", "libclockwidgets");
        boosted("/usr/bin/clock", "ClockViews", "libmeegotouchviews.so.0");
#endif
#elif defined(PROBE_OFFICE)
        boosted("/usr/bin/office-tools", "Office", "liboffice-tools-common.so.1");
        boosted("/usr/bin/office-tools", "OfficeTracker", "libqtsparqltrackerlive.so.0");
        run("PR1.3 Office owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.OfficeToolsService", NULL}, NULL);
        run("PR1.3 Office index", documents, "Results:");
#elif defined(PROBE_VIDEO)
        inspect_video();
#elif defined(PROBE_FEEDS)
        boosted("/usr/bin/feedreader", "FeedReader", "libFeedsCore.so.1");
        boosted("/usr/bin/feedreader", "FeedService", "libFeedServices.so.1");
        boosted("/usr/bin/feedreader", "FeedTracker", "libqtsparqltrackerlive.so.0");
        run("PR1.3 feed prepare", (char *[]){"/bin/feeds-check", "prepare", NULL}, "FEEDS stage=prepare");
#elif defined(PROBE_SEARCH)
        report_search_peer(smartsearch, "query");
        if (run("PR1.3 search index", (char *[]){"/bin/search-check", NULL}, "INDEX source=")) {
            int ready = open("/run/search-indexed", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
            if (ready >= 0)
                close(ready);
        }
        boosted("/usr/bin/contacts", "AddressBook", "libqtcontacts_tracker.so");
        boosted("/usr/bin/contacts", "BookInput", "libminputcontext.so");
        boosted("/usr/bin/search", "Search", "libcontentmanager.so.0");
        boosted("/usr/bin/search", "SearchIndex", "libsmartsearch.so");
        boosted("/usr/bin/calc", "Calculator", "libmeegotouchcore");
#elif defined(PROBE_CAMERA)
        {
            int pid = boosted("/usr/bin/camera-ui", "Camera", "libqcamera.so");
            if (pid > 1) {
                boosted_module(pid, "/usr/bin/camera-ui", "CameraAdapter", "libfajita-camera.so");
                boosted_module(pid, "/usr/bin/camera-ui", "CameraPipeline", "libgstcamerabin2.so");
                boosted_module(pid, "/usr/bin/camera-ui", "CameraSource", "libgstapp.so");
                boosted_module(pid, "/usr/bin/camera-ui", "CameraEncoder", "libgstjpeg.so");
                boosted_module(pid, "/usr/bin/camera-ui", "CameraSink", "libgstmultifile.so");
            }
        }
#elif defined(PROBE_CLOCK)
        boosted("/usr/bin/clock", "Clock", "libclockwidgets");
        boosted("/usr/bin/clock", "ClockViews", "libmeegotouchviews.so.0");
#elif defined(PROBE_DENSITY) || defined(PROBE_RASTER)
        process_report(cpid, "HomeRaster", "libfajita-raster.so");
        boosted("/usr/bin/calc", "Calculator", "libmeegotouchcore");
        boosted("/usr/bin/calc", "CalcRaster", "libfajita-raster.so");
        const char *dcp = "/usr/bin/duicontrolpanel.launch";
        char applet[32];
        int owner;
        if (get("/run/ui-density", applet, sizeof applet) || !number(applet, &owner) ||
            owner < 2 || app_role("", owner, &dcp, 1) != 0)
            say("UI_TEST failed=applet-owner\n");
        else {
            boosted_module(owner, dcp, "DCP", "libduicontrolpanel.so");
            boosted_module(owner, dcp, "SettingsRaster", "libfajita-raster.so");
        }
#elif defined(PROBE_LAUNCH) || defined(PROBE_LOCK)
        boosted("/usr/bin/calc", "Calculator", "libmeegotouchcore");
#ifdef PROBE_CONNECTIVITY
        inspect_connectivity();
#endif
#elif defined(POWER_CHECK)
        process_report(power_client, "PowerMenu", "libQtGui.so");
#elif defined(MOTION_CHECK)
        process_report(cpid, "MotionSwitcher", "libmeegotouchhome.so.1");
        process_report(system_ui, "MotionMenu", "libstatusindicatormenu-volume-nokia.so");
        boosted("/usr/bin/clock", "MotionClock", "libclockwidgets");
        boosted("/usr/bin/calc", "MotionCalc", "libmeegotouchcore");
        boosted("/usr/bin/contacts", "MotionContacts", "libqtcontacts_tracker.so");
#elif defined(DESKTOP_CHECK)
#ifndef PR13_SETUP
        process_report(store, "Store", "libtracker-data.so");
#endif
        boosted("/usr/bin/contacts", "BookInput", "libminputcontext.so");
        boosted("/usr/bin/contacts", "AddressBook", "libqtcontacts_tracker.so");
        boosted("/usr/bin/gallery", "Gallery", "libgallerycore.so");
        boosted("/usr/bin/userguide", "Guide", "libQtWebKit.so");
        report_history_clients();
#elif defined(APPS_CHECK)
        boosted("/usr/bin/calc", "Calculator", "libmeegotouchcore");
        boosted("/usr/bin/music-suite", "Music", "libqmafw");
        process_report(renderer, "Player", "libqmafw-gst-renderer-plugin.so");
        process_report(renderer, "PlayerPolicy", "libqmafw-maemo-renderer-policy-plugin.so");
#ifdef PR13_UPSTART
        process_report(renderer, "PlayerPulse", "libgstpulse.so");
        process_report(renderer, "PlayerMeter", "libfajita-media.so");
        char renderer_id[32];
        snprintf(renderer_id, sizeof renderer_id, "%d", renderer);
        run("PR1.3 Music playback", (char *[]){"/bin/music-audio", renderer_id, NULL}, "MUSIC playback_pid=");
#endif
        boosted("/usr/bin/notes", "DailyNotes", "libminputcontext");
        boosted("/usr/bin/clock", "Clock", "libclockwidgets");
        boosted("/usr/bin/organiser", "Calendar", "liborganiser");
        boosted("/usr/bin/grob", "Browser", "libQtWebKit2experimental.so");
#ifdef PR13_OVERLAY
        int camera = boosted("/usr/bin/camera-ui", "Camera", "libqcamera.so");
        if (camera > 1) {
            struct stat media;
            process_report(camera, "CameraBin", "/usr/lib/gstreamer-0.10/libgstcamerabin2.so");
            process_report(camera, "CameraSink", "/usr/lib/gstreamer-0.10/libgstmultifile.so");
            process_report(camera, "CameraAudio", "/usr/lib/gstreamer-0.10/libgstnokiaaacenc.so");
            process_report(camera, "CameraSource", "/usr/lib/gstreamer-0.10/libgstcamsrcbin.so");
            process_report(camera, "CameraDevice", "/usr/lib/gstreamer-0.10/libgstsubdevcam2.so");
            int missing = lstat("/proc/1/root/dev/media0", &media) < 0 && errno == ENOENT;
            say("CAMERA pid=%d media_absent=%d\n", camera, missing);
        }
#else
        boosted("/usr/bin/camera-ui", "Camera", "libqcamera.so");
#endif
#elif !defined(SETTINGS_CHECK)
        boosted("/usr/bin/duicontrolpanel.launch", "DCP", "libduicontrolpanel.so");
        boosted("/usr/bin/duicontrolpanel.launch", "Brightness", "libdisplayapplet.so");
        boosted("/usr/bin/duicontrolpanel.launch", "ControlPanelAdapter", "libfajita-dcp.so");
#endif
    }
#endif
    char msg[256] = {0};
    static char previous[256];
    if (!get("/tmp/panel", msg, sizeof msg) && strcmp(msg, previous)) {
        strcpy(previous, msg);
        if (used < 5800)
            say("%s\n", msg);
    }
    int stopped = xpid <= 0 || cpid <= 0 || bridge <= 0;
#ifdef WITH_MCOMPOSITOR
#ifndef PR13_UPSTART
    child_status(&launcher_pid, "applauncherd");
    child_status(&theme_pid, "mthemedaemon");
#endif
    stopped |= theme_pid <= 0 || compositor_pid <= 0 || gles_pid <= 0 || app_hub_pid <= 0 || launcher_pid <= 0;
#endif
#ifdef WITH_RETAIL_UI
    stopped |= system_ui <= 0 || screen_service <= 0 || mce_pid <= 0 || heartbeat <= 0 || timed_pid <= 0;
    stopped |= power_provider <= 0 || battery_hal <= 0 || battery_addon <= 0;
    stopped |= sensor_pid <= 0 || system_bus_pid <= 0 || session_bus_pid <= 0 || config_pid <= 0;
    long now = ms();
    int alive = heartbeat > 0 && pulse_step(&pulses, pulse_pair[0], now, stopped);
    stopped |= !alive;
    if (stopped) {
#ifdef WITH_FEEDBACK
        report_feedback();
#endif
        say("MODE pulse=%u replies=%u span=%ld ok=%d\n", pulses.sent, pulses.replies,
            now - pulse_start, alive);
    }
#endif
    if (stopped) {
#ifdef WITH_MCOMPOSITOR
        poll_compositor(1);
#endif
        exited = 1;
    }
}
#ifdef WITH_USB
#if (defined(UI_CHECK) || defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))) && defined(WITH_MCOMPOSITOR)
#define CAPTURE_STREAM 1
#include "capture_stream.h"
#ifdef UI_TRACE
#include "replay_trace.h"
#endif
#endif
static void send_frame(void) {
#ifdef UI_TRACE
    if (exited && bridge <= 0)
        send_trace();
#endif
    char buf[sizeof report + 128];
    int len =
        snprintf(buf, sizeof buf, "\n---BEGIN %s---\n%s---END %s---\n", RUN_ID, report, RUN_ID);
    long deadline = ms() + 250;
#ifdef CAPTURE_STREAM
    if (send_fragmented(port, buf, len, deadline, compositor_pid <= 0) < 0) {
        close(port);
        port = -1;
    }
#else
    int offset = 0;
    while (offset < len && ms() < deadline) {
        int n = write(port, buf + offset, len - offset);
        if (n > 0)
            offset += n;
        else if (n < 0 && errno != EAGAIN && errno != EINTR) {
            close(port);
            port = -1;
            break;
        } else
            usleep(3000);
    }
#endif
}
#endif
#if defined(UI_CHECK) || defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
#include "capture_limits.h"
#if defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
static int host_fault(void);
#endif
static void send_preview(void) {
    static int screen;
    if (port < 0 || screen >= FRAME_COUNT_LIMIT)
        return;
#if defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
    if (host_fault())
        return;
#endif
#ifdef POWER_CHECK
    /* The bridge still captures each numbered frame at the scripted
     * time. Drain them in order after the two timed holds. */
    if (!access("/run/ui-power-timing", F_OK))
        return;
#endif
    char path[40], header[80];
#ifdef WCN739_SETTINGS_CHECK
    snprintf(path, sizeof path, "/run/wcn-ui/screen%d", screen);
#elif defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE)
    if (screen >= 2)
        return;
    snprintf(path, sizeof path, "/run/mobile-frames/screen%d", screen);
#elif defined(WCN739_WEB)
    if (screen >= 4)
        return;
    snprintf(path, sizeof path, "/run/wcn-frames/screen%d", screen);
#else
    snprintf(path, sizeof path, "/tmp/screen%d", screen);
#endif
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return;
    static unsigned char data[FRAME_BYTES_LIMIT];
    int n = read(fd, data, sizeof data);
    close(fd);
    if (n < 57)
        return;
    int len = snprintf(header, sizeof header, "\n---PNG %s %d %d---\n", RUN_ID, screen, n);
#ifdef CAPTURE_STREAM
    long deadline = ms() + 1700;
    if (send_record(port, header, len, deadline) && send_record(port, data, n, deadline)) {
#ifdef WCN739_SETTINGS_CHECK
        say("WCN_UI frame=%d bytes=%d\n", screen, n);
#elif defined(WCN739_WEB)
        say("WCN_WEB frame=%d bytes=%d\n", screen, n);
#endif
        ++screen;
    }
#if defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
    else
        say("WCN_DAEMON failed=1\n");
#endif
#else
    if (write(port, header, len) != len)
        return;
    int offset = 0;
    long deadline = ms() + 1700;
    while (offset < n && ms() < deadline) {
        int sent = write(port, data + offset, n - offset);
        if (sent > 0)
            offset += sent;
        else if (sent < 0 && errno != EAGAIN && errno != EINTR)
            break;
        else
            usleep(2000);
    }
    if (offset == n)
        screen++;
#endif
}
#endif
