/* Linux initramfs for a paired 6T. */
#define _GNU_SOURCE
#include <unistd.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <sys/utsname.h>
#include <sys/sysmacros.h>
#include <fcntl.h>
#include <dirent.h>
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#include <time.h>
#include <termios.h>
#include <grp.h>
#if defined(PROBE_WLANCOND) || defined(PROBE_CELLULAR)
#include <sched.h>
#endif
#ifdef PROBE_CELLULAR
#include <sys/socket.h>
static int cellular_pair[2] = {-1, -1};
#endif
#include "home.h"
#ifdef WITH_HARDWARE
#include "controls.h"
#if defined(WITH_RESIDENT) && defined(WITH_STANDALONE)
#define INSTALLED_DESKTOP 1
#include <poll.h>
#endif
#endif

static int vt = -1;
/* Offline motion logs include the per-swap paths and page readbacks.
 * Workload logs include every observed task. Keep the ordinary bound. */
#if defined(WCN739_WEB) || defined(WCN739_INTERACTIVE) || defined(WCN739_MOBILE_LIVE) || \
    (defined(WCN739_RESIDENT) && defined(INSTALLED_DESKTOP)) || defined(PR13_NETWORKS) || \
    defined(PR13_MODEM_OBSERVER)
/* The extended session preserves every USB prefix and ten-second lease. */
static char report[131072];
#elif defined(WITH_WORKLOAD) || defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(PR13_UPSTART)
static char report[65536];
#else
static char report[49152];
#endif
#if defined(PANEL_REPORT) && !defined(WITH_STANDALONE)
#define WITH_USB 1
static int port = -1;
#endif
#if defined(WITH_USB) || defined(WITH_COMPANION)
#define USB_GADGET 1
static char controller[256];
#endif
#ifdef WITH_MCOMPOSITOR
#define LIFETIME COMPOSITOR_LIFETIME
#elif defined(WITH_HARDWARE)
#define LIFETIME (UI_SECONDS + 15)
#else
#define LIFETIME 135
#endif
static size_t used;
static long ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}
static void say(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
#ifdef PR13_OVERLAY
    char tmp[8448]; /* Full retail job inventory plus control markers. */
#elif defined(PR13_SETUP)
    char tmp[4352]; /* Full initctl list plus its two boundary lines. */
#else
    char tmp[2304];
#endif
    vsnprintf(tmp, sizeof tmp, fmt, ap);
    va_end(ap);
    size_t n = strlen(tmp);
    if (used + n < sizeof report) {
        memcpy(report + used, tmp, n + 1);
        used += n;
    }
    if (vt >= 0)
        write(vt, tmp, n);
}
#ifdef USB_GADGET
static int put(const char *path, const char *s) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    int ok = write(fd, s, strlen(s)) == (ssize_t)strlen(s);
    close(fd);
    return ok ? 0 : -1;
}
#endif
#include "sysread.h"
#ifdef INSTALLED_DESKTOP
static void flush_storage(void) {
#ifdef MYDOCS_PIN
    /* Also reached by the independent watchdog. Stop new mutations and
     * detach the sole published subtree before leaving this session. */
    if (!access("/run/mydocs-persistent", F_OK)) {
        mount(NULL, "/home/user/MyDocs", NULL, MS_BIND | MS_REMOUNT | MS_RDONLY |
              MS_NOSUID | MS_NOEXEC | MS_NODEV | MS_NOATIME, NULL);
        int fd = open("/home/user/MyDocs", O_RDONLY | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC);
        if (fd >= 0) {
            syncfs(fd);
            close(fd);
        }
        umount2("/home/user/MyDocs", MNT_DETACH);
    }
#endif
    sync();
}
#endif
#ifdef PR13_UPSTART
static int up_worker;
#endif
static void reboot_loader(void) {
#ifdef PR13_UPSTART
    if (up_worker)
        _exit(0); /* Only the board PID 1 or its independent timer reboots. */
#endif
#ifdef INSTALLED_DESKTOP
    flush_storage();
#endif
    syscall(SYS_reboot, 0xfee1deadU, 672274793U, 0xa1b2c3d4U, "bootloader");
    reboot(RB_AUTOBOOT);
    for (;;)
        pause();
}
#ifdef INSTALLED_DESKTOP
#include "power_menu.h"
static void installed_power(int action) {
#ifdef PR13_UPSTART
    extern int up_power_exit(int);
    if (up_worker)
        _exit(up_power_exit(action));
#endif
    flush_storage();
    reboot(action == P_OFF ? RB_POWER_OFF : RB_AUTOBOOT);
}
#endif
static int module(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    int rc = fd < 0 ? -1 : syscall(SYS_finit_module, fd, "", 0);
    say("module %s %s\n", path, rc ? strerror(errno) : "loaded");
    if (fd >= 0)
        close(fd);
    return rc;
}
#ifdef PR13_BLUETOOTH
#include <sys/ioctl.h>
#include <sys/socket.h>
/* Linux HCIGETDEVINFO. Keep address, class and feature data out of reports. */
static void bluetooth_status(const char *phase) {
    struct {
        unsigned short index;
        char name[8];
        unsigned char address[6];
        unsigned flags;
        unsigned char bus, rest[71];
    } info = {0};
    _Static_assert(sizeof info == 92, "HCI device information");
    int fd = socket(AF_BLUETOOTH, SOCK_RAW | SOCK_CLOEXEC, 1);
    int error = (fd < 0 || ioctl(fd, _IOR('H', 211, int), &info)) ? errno : 0;
    if (fd >= 0)
        close(fd);
    say("HCI phase=%s error=%d bus=%u up=%u running=%u raw=%u\n", phase, error, info.bus,
        info.flags & 1u, (info.flags >> 2) & 1u, (info.flags >> 8) & 1u);
}
#endif
#ifdef PR13_NETWORKS
static void bluetooth_modules(int protocol) {
    static const char *const drivers[] = {BT_MODULES, NULL};
    const char *const *modules = drivers;
#ifdef BT_PROTOCOL_MODULES
    static const char *const stack[] = {BT_PROTOCOL_MODULES, NULL};
    if (protocol)
        modules = stack;
#else
    (void)protocol;
#endif
    for (int i = 0; modules[i]; i++)
        if (module(modules[i]))
            break;
}
#endif
#ifdef USB_GADGET
#define G "/config/usb_gadget/h"
#ifdef INSTALLED_DESKTOP
#define USB_PRODUCT "Fajita Harmattan Companion"
#define USB_CONFIGURATION "Companion"
#else
#define USB_PRODUCT "Fajita Harmattan RAM"
#define USB_CONFIGURATION "Diagnostics"
#endif
static int gadget(void) {
    if (mount("configfs", "/config", "configfs", 0, 0))
        return -1;
    if (mkdir(G, 0700) || put(G "/idVendor", "0x1d6b") || put(G "/idProduct", "0x0104") ||
        put(G "/bDeviceClass", "0xef") || put(G "/bDeviceSubClass", "0x02") ||
        put(G "/bDeviceProtocol", "0x01") || mkdir(G "/strings/0x409", 0700) ||
        put(G "/strings/0x409/serialnumber", DEVICE_ID) ||
        put(G "/strings/0x409/manufacturer", "Linux") ||
        put(G "/strings/0x409/product", USB_PRODUCT) || mkdir(G "/configs/c.1", 0700) ||
        mkdir(G "/configs/c.1/strings/0x409", 0700) ||
        put(G "/configs/c.1/strings/0x409/configuration", USB_CONFIGURATION))
        return -1;
#ifdef WITH_USB
    if (mkdir(G "/functions/acm.usb0", 0700) ||
        symlink(G "/functions/acm.usb0", G "/configs/c.1/acm.usb0"))
        return -1;
#endif
#ifdef WITH_COMPANION
    if (mkdir(G "/functions/acm.usb1", 0700) ||
        symlink(G "/functions/acm.usb1", G "/configs/c.1/acm.usb1") ||
        mkdir(G "/functions/acm.usb2", 0700) ||
        symlink(G "/functions/acm.usb2", G "/configs/c.1/acm.usb2"))
        return -1;
#endif
#ifdef WITH_USB_NET
    /* Preserve the serial interface and configure the optional ECM function
     * before the one UDC bind. Never disconnect ACM to change USB roles. */
    if (mkdir(G "/functions/ecm.usb0", 0700) ||
        symlink(G "/functions/ecm.usb0", G "/configs/c.1/ecm.usb0"))
        return -1;
#endif
    return 0;
}
static void bind_usb(void) {
    if (!controller[0]) {
#ifdef INSTALLED_DESKTOP
        /* The installed desktop never waits for a cable. Advertise only
         * once both ports are raw and the original desktop is ready. */
        if (access("/run/companion-ready", F_OK))
            return;
#endif
        DIR *dir = opendir("/sys/class/udc");
        if (!dir)
            return;
        struct dirent *d;
        while ((d = readdir(dir))) {
            if (d->d_name[0] == '.')
                continue;
            if (!put(G "/UDC", d->d_name)) {
                snprintf(controller, sizeof controller, "%s", d->d_name);
                say("USB ACM bound to %s\n", controller);
                break;
            }
        }
        closedir(dir);
    }
#ifdef WITH_USB
    if (controller[0] && port < 0) {
        port = open("/dev/ttyGS0", O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
        if (port < 0)
            return;
        struct termios t;
        if (tcgetattr(port, &t) == 0) {
            cfmakeraw(&t);
            tcsetattr(port, TCSANOW, &t);
        }
    }
#endif
}
#endif
static void as_user(void) {
    if (setgroups(0, NULL) || setgid(1000) || setuid(1000) || getuid() != 1000)
        _exit(126);
}
#ifdef PR13_UPSTART
static void poll_indicator(void);
#ifdef PR13_EARLY_RADIO
static void cellular_progress(void);
#endif
#endif
static int run(const char *tag, char *const argv[], const char *expected) {
    int f = open("/tmp/out", O_CREAT | O_TRUNC | O_RDWR | O_CLOEXEC, 0600);
    if (f < 0)
        return 0;
    int status = 0;
    pid_t p = fork();
    if (!p) {
        dup2(f, 1);
        dup2(f, 2);
        close(f);
#ifdef PROBE_CELLULAR
        if (!strcmp(argv[0], "/bin/cellular") && (dup2(cellular_pair[1], 0) < 0 || unshare(CLONE_NEWNET)))
            _exit(124);
#endif
#ifdef PROBE_WLANCOND
        if (!strcmp(argv[0], "/bin/connectivity-board") && argv[1] && !strcmp(argv[1], "daemon") &&
            unshare(CLONE_NEWNET))
            _exit(124);
#endif
        as_user();
        alarm(8);
        execv(argv[0], argv);
        dprintf(2, "exec errno=%d %s\n", errno, strerror(errno));
        _exit(127);
    }
    if (p < 0) {
        close(f);
        return 0;
    }
    long end = ms() + 9000;
    while (1) {
#ifdef PR13_UPSTART
        poll_indicator();
#ifdef PR13_EARLY_RADIO
        cellular_progress();
#endif
#endif
        int r = waitpid(p, &status, WNOHANG);
        if (r == p)
            break;
        if (r < 0 && errno != EINTR) {
            close(f);
            return 0;
        }
        if (ms() >= end) {
            kill(p, SIGKILL);
            waitpid(p, &status, 0);
            break;
        }
        usleep(20000);
    }
    /* The full owner list spans more than a KiB. Only the fixed
     * bus observer gets the extra space in the public report. */
    char output[2048] = {0};
    int owners = !strcmp(argv[0], "/bin/bus-check");
    ssize_t n = pread(f, output, owners ? sizeof output - 1 : 1023, 0);
    close(f);
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    int ok = !code && (!owners || n < (ssize_t)sizeof output - 1) &&
             (!expected || (n > 0 && strstr(output, expected) != NULL));
    say("[%s] %s rc=%d\n%s\n", ok ? "OK" : "FAIL", tag, code, output);
    return ok;
}
static int check_qt(void) {
    int ok = run("Qt version", (char *[]){"/bin/qt-smoke", "--version-only", 0},
                 "libc=2.10.1 Qt=4.7.4 pointer=4");
    ok &= run("Qt threads + timer", (char *[]){"/bin/qt-smoke", 0}, "HARMATTAN_QTCORE_OK");
    return ok;
}
static void devices(void) {
    char buf[256], path[256];
    if (!get("/sys/class/graphics/fb0/virtual_size", buf, sizeof buf))
        say("fb0=%s\n", buf);
    if (!get("/sys/class/graphics/fb0/name", buf, sizeof buf))
        say("display=%s\n", buf);
    for (int i = 0; i < 20; i++) {
        snprintf(path, sizeof path, "/sys/class/input/event%d/device/name", i);
        if (!get(path, buf, sizeof buf))
            say("input%d=%s\n", i, buf);
    }
}
#include "power.h"
#ifdef WITH_RESIDENT
#include "supply.h"
#endif
#ifdef SYSTEM_UI
#include "walltime.h"
#endif
#include "ramlog.h"
#include <linux/fb.h>
#include <sys/ioctl.h>
#include "display.h"
#ifdef WITH_MCOMPOSITOR
#include "startup_fb.h"
#endif
#ifdef PANEL_STATE
#include "panel_read.h"
#endif
#if defined(MYDOCS_CHECK) || defined(MYDOCS_PIN)
#include "userdata.h"
#endif
static int cgroup_ready;
#include "session.h"
#ifdef WITH_HARDWARE
static pid_t hardware_service;
#endif
#ifdef WITH_RADIO_GUARD
#include "host_power.h"
#endif
#ifdef WITH_HARDWARE
#include "extension.h"
#ifdef PR13_MODEM_OBSERVER
static void observe_reception(void) {
    static struct reception { int64_t since; unsigned phase; } state;
    extern unsigned up_reception(struct reception *, int64_t, int, const void *, size_t);
    /* Observe registration only after the selected original UI has its
     * turn. DEVICE_LOCK_DONE alone predates the visible desktop. */
#ifndef PR13_SETUP
    int placed = !access("/run/device-lock-done", F_OK);
#else
    struct stat marker;
    int placed = !stat(PR13_SETUP_HANDOFF, &marker) && marker.st_size > 0;
#endif
    unsigned step = up_reception(&state, ms(), placed, report, used);
    if (!step)
        return;
    char *labels[] = {NULL, "home", "lost", "back"};
    if (!run("Reception", (char *[]){"/bin/bus-check", "hal", labels[step], NULL}, "CELLULAR phase="))
        return;
    if (step != 2) {
        const char *file = step == 1 ? "/run/registration-check" : "/run/registration-done";
        int fd = open(file, O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_EXCL | O_CREAT, 0600);
        if (fd < 0 || close(fd))
            say("Reception marker failed\n");
    }
}

#endif
#ifdef PR13_EARLY_RADIO
static int starting_desktop;
static void cellular_progress(void) {
    /* The session worker can spend several seconds waiting for retail
     * jobs. Drain its nonblocking event pipe without starting other work. */
    static long next;
    if (starting_desktop && ms() >= next) {
        next = ms() + 200;
        size_t before = used;
        read_hardware_events();
#ifdef WCN739_DAILY
        monitor_host_power();
#endif
        if (used > before && port >= 0)
            send_frame();
    }
}
#endif
#endif
#if defined(WITH_RESCUE_COPY) || defined(INSTALL_STAGE)
#include "rescue.h"
#endif
#ifdef INSTALL_STAGE
#include "commission.h"
#endif
#ifdef WITH_PERFORMANCE
#include "performance.h"
#endif
#ifdef PANEL_REPORT
#include "panel_report.h"
#endif
#ifdef REVIEW_UTC
#if !defined(PANEL_REPORT) || !defined(SYSTEM_UI) || defined(WITH_HARDWARE) || defined(WITH_STANDALONE)
#error Crash review requires a plain paired panel image
#endif
#include "crash_review.h"
#endif
#ifdef WAIT_ON_BATTERY
#define MAX_IDLE_SECONDS 5400
#include "idle.h"
#else
#define MAX_IDLE_SECONDS 0
#endif
static void base_environment(void) {
    clearenv();
    setenv("USER", "user", 1);
    setenv("LOGNAME", "user", 1);
    setenv("HOME", "/home/user", 1);
#ifdef WITH_HARDWARE
    setenv("PULSE_RUNTIME_PATH", "/run/pulse", 1);
    setenv("PULSE_STATE_PATH", "/run/pulse", 1);
    setenv("PULSE_COOKIE", "/run/pulse/cookie", 1);
    setenv("PULSE_SERVER", "unix:/run/pulse/native", 1);
#ifdef WITH_RETAIL_UI
    /* Repeated external scanner launches can stall a boosted applet.
     * Let GStreamer register the pinned plugins in process. */
    setenv("GST_REGISTRY_FORK", "no", 1);
    setenv("GST_REGISTRY", "/home/user/.cache/registry.arm.bin", 1);
    setenv("GST_PLUGIN_SCANNER", "/usr/lib/gstreamer-0.10/gst-plugin-scanner", 1);
#endif
#endif
    setenv("TMPDIR", "/tmp", 1);
    setenv("PATH", "/bin", 1);
    setenv("LC_ALL", "C", 1);
#ifndef WITH_RETAIL_UI
    setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
    setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/tmp/unused-system", 1);
#endif
}

#ifdef PR13_UPSTART
extern const char *up_launch(const char *);
static int user_service(int argc, char **argv) {
    const char *job = getenv("UPSTART_JOB");
    if (getuid() || getppid() != 1 || !job)
        return 2;
    if (argc == 3 && !strcmp(argv[1], "--signal"))
        return jobs_signal(job, argv[2]);
    if (argc != 2)
        return 2;
#ifdef PR13_BLUETOOTH
    if (!strcmp(argv[1], "--configure-bt") && !strcmp(job, up_names[UP_BLUEZ])) {
#ifdef WCN739_RESIDENT
        /* BlueZ starts with zero adapters. The board handles hotplug. */
        if (access("/run/hci-present", F_OK))
            return 0;
#endif
        extern int up_bluetooth(void);
        int result = up_bluetooth();
        int fd = open("/run/hci-setup", O_CREAT | O_CLOEXEC | O_TRUNC | O_WRONLY, 0600);
        if (fd < 0)
            return 125;
        dprintf(fd, "%d", result);
        close(fd);
        return result < 0 ? 125 : 0;
    }
#endif
#if defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
    int observer = !strcmp(argv[1], "--networks") && !strcmp(job, "xsession/group-networks");
#else
    int observer = !strcmp(argv[1], "--networks") && !strcmp(job, "fajita-networks-started");
#endif
    if (observer
#if defined(PR13_LIVE_ICD) && !defined(WCN739_DAILY)
        || (!strcmp(argv[1], "--wait-icd") && !strcmp(job, up_names[UP_ICD]))
#endif
    ) {
#ifdef WCN739_RESIDENT
        if (!observer)
            return 0; /* ICD2 starts disconnected, as on the offline desktop. */
#endif
        as_user();
        base_environment();
        session_environment();
        if (setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1) ||
            setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1))
            return 125;
        execl("/bin/bus-check", "bus-check", "networks", observer ? "started" : "wait", (char *)NULL);
        return 127;
    }
#endif
#ifdef PR13_SETUP
    if (!strcmp(argv[1], "--checker") &&
        (!strcmp(job, "xsession/mstartup") || !strcmp(job, "xsession/cherryui"))) {
        int cherry = !strcmp(job, "xsession/cherryui");
        if (cherry && unshare(CLONE_NEWNET))
            return 125;
        as_user();
        base_environment();
        session_environment();
        if (setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1) ||
            setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1))
            return 125;
        if (cherry)
            execl("/usr/bin/cherry-checker", "cherry-checker", (char *)NULL);
        else
            execl("/usr/bin/mstartup-checker", "mstartup-checker", (char *)NULL);
        return 127;
    }
#endif
    if (!strcmp(argv[1], "--launch")) {
        const char *script = up_launch(job);
        if (!script)
            return 2;
#ifdef PR13_SETUP
        const char *param = getenv("PAR1");
        const char *respawn = getenv("UPSTART_JOB_RESPAWNED");
        extern const char *up_launch_arg(const char *, const char *, const char *);
        const char *arg = up_launch_arg(job, param ? param : "", respawn ? respawn : "");
        if (unshare(CLONE_NEWNET))
            return 125;
#endif
        as_user();
        base_environment();
        session_environment();
#ifdef PR13_SETUP
        if (setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1) ||
            setenv("PAR1", arg, 1))
            return 125;
#endif
        if (setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1))
            return 125;
        execl("/bin/sh", "sh", script, (char *)NULL);
        return 127;
    }
    for (int i = 0; i < UP_COUNT; ++i) {
        if (!up_names[i][0] || strcmp(up_names[i], job) || strcmp(up_programs[i], argv[1]))
            continue;
        if (up_channels(i) > 0) {
            const char *param = getenv("PAR1");
            int prestart = param && !strcmp(param, "-prestart");
            int boot_mode = param && !strcmp(param, "--boot-mode");
#ifdef PR13_OVERLAY
            if (i == UP_LAUNCHER) {
                extern int up_launcher_mode(const char *, const char *);
                boot_mode = up_launcher_mode(param, getenv("UPSTART_JOB_RESPAWNED"));
                if (!boot_mode)
                    return 125;
            }
#endif
            base_environment();
            session_environment();
            if (setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1) ||
                setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1))
                return 125;
            return jobs_exec(i, argv[1], prestart, boot_mode);
        }
        if (!strcmp(job, "xsession/dbus") &&
            (!up_output("/tmp/dbus-info-address", 5) || !up_output("/tmp/dbus-info-pid", 6)))
            return 125;
        if (!strcmp(job, "mce") && !mode_namespace())
            return 125;
#ifdef REPLAY_KEY_DIR
        if (i == UP_KEYS && !replay_key_namespace())
            return 125;
#endif
        /* libohm_upstart distinguishes first start from respawn. Preserve the
         * retail flag across base_environment(), which clears the environment. */
        /* Only the live ICD needs the real interfaces. CSD and SSC stay isolated. */
        if ((i == UP_CSD || i == UP_SSC
#ifndef PR13_LIVE_ICD
             || i == UP_ICD
#endif
             ) && unshare(CLONE_NEWNET))
            return 125;
        const char *respawn = getenv("UPSTART_JOB_RESPAWNED");
        int again = respawn && !strcmp(respawn, "1");
        const char *param = getenv("PAR1");
        const char *prestart = !again && param && !strcmp(param, "-prestart") ? "-prestart" : NULL;
#if defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
        station_user(argv[1]);
#else
        as_user();
#endif
        base_environment();
        session_environment();
        setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/var/run/dbus/system_bus_socket", 1);
        if (!strcmp(job, "dbus")) {
            execl(argv[1], argv[1], "--system", "--nofork", (char *)NULL);
            return 127;
        }
        if (strcmp(job, "gconfd"))
            setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
        if (!strcmp(job, "xsession/dbus")) {
            execl(argv[1], argv[1], "--session", "--nofork", "--print-address=5", "--print-pid=6", (char *)NULL);
            return 127;
        }
        if (!strcmp(job, "dsme")) {
            if (!up_connect() || setenv("LD_PRELOAD", "/usr/lib/libfajita-mode-peer.so", 1) ||
                setenv("BOOTSTATE", "USER", 1) || setenv("DSME_INIT", "1", 1))
                return 125;
            execl(argv[1], argv[1], DSME_ARGUMENTS, (char *)NULL);
            return 127;
        }
        if (!strcmp(job, "mce")) {
#ifdef WCN739_RESIDENT
            if (!up_radio_connect())
                return 125;
#endif
            if (setenv("LD_PRELOAD", "/usr/lib/libfajita-mode-input.so", 1))
                return 125;
            execl(argv[1], argv[1], "--force-stderr", "--quiet", (char *)NULL);
            return 127;
        }
        /* No descriptors for the clock, context or key reader. The same
         * path works on every retail respawn, with console output in RAM. */
        if (i == UP_OHM) {
            if ((!again && setenv("LD_PRELOAD", "/usr/lib/libfajita-ohm-event.so", 1)) ||
                setenv("TZ", "twilightzone", 1) || setenv("UPSTART_JOB", "ohmd", 1) ||
                setenv("UPSTART_INSTANCE", "", 1) || setenv("UPSTART_JOB_RESPAWNED", again ? "1" : "0", 1))
                return 125;
            execl(argv[1], argv[1], "--no-daemon", (char *)NULL);
            return 127;
        }
        if (i == UP_TIMED && setenv("LD_PRELOAD", "/usr/lib/libfajita-time-device.so", 1))
            return 125;
        if (i == UP_CSD) {
#ifdef PR13_OVERLAY
            execl("/bin/sh", "sh", "-e", "/usr/lib/csd/csd.sh", "start", (char *)NULL);
#else
            execl("/bin/sh", "sh", "-e", "/etc/init/csd.sh", "start", (char *)NULL);
#endif
            return 127;
        }
        if (i == UP_SSC) {
#if defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
            if (setenv("LD_PRELOAD", "/usr/lib/libfajita-ssc.so", 1))
                return 125;
#endif
            execl(argv[1], argv[1], "--no-info", "-f", (char *)NULL);
            return 127;
        }
        if (i == UP_DEVLOCK &&
            (setenv("LD_PRELOAD", "/usr/lib/libfajita-lock-orientation.so", 1) ||
             setenv("LD_BIND_NOW", "1", 1)))
            return 125;
        if (i == UP_CELL || i == UP_DEVLOCK) {
            if (i == UP_DEVLOCK)
                execl(argv[1], argv[1], "-remote-theme", prestart, (char *)NULL);
            else
                execl(argv[1], argv[1], prestart, (char *)NULL);
            return 127;
        }
        if (i == UP_BLUEZ || i == UP_ICD) {
            execl(argv[1], argv[1], i == UP_BLUEZ ? "-n" : "-l2", (char *)NULL);
            return 127;
        }
        if (i == UP_TONE) {
            /* The retail no-MCC branch, without a SIM identity read. */
            execl(argv[1], argv[1], "-b", "100", "-r", "20", (char *)NULL);
            return 127;
        }
        if (i == UP_CONTEXT) {
            execl(argv[1], argv[1], "-c", "/etc/pcfd.conf", (char *)NULL);
            return 127;
        }
        session_client(argv[1]);
        execl(argv[1], argv[1], (char *)NULL);
        return 127;
    }
    return 2;
}
int main(int argc, char **argv) {
    if (getpid() != 1)
        return user_service(argc, argv);
#else
int main(void) {
    if (getpid() != 1)
        return 2;
#endif
    long start = ms();
#ifdef INSTALLED_DESKTOP
    /* The installed system has no session deadline. Require independent
     * heartbeats from PID 1 and the X bridge instead. */
    int pulse[2];
    if (pipe2(pulse, O_CLOEXEC | O_NONBLOCK))
        reboot_loader();
#endif
    pid_t watchdog = fork();
    if (!watchdog) {
#ifdef INSTALLED_DESKTOP
        close(pulse[1]);
        struct pollfd p = {pulse[0], POLLIN, 0};
        unsigned char ticks[32];
        int limit = 145000;
        while (poll(&p, 1, limit) > 0 && (p.revents & POLLIN) && read(p.fd, ticks, sizeof ticks) > 0)
            limit = 35000;
#else
#ifdef INSTALL_STAGE
        sleep(360);
#elif defined(WITH_RESCUE_COPY)
        sleep(1800);
#else
        sleep(MAX_IDLE_SECONDS + LIFETIME + 20);
#endif
#endif
        reboot_loader();
    }
    if (watchdog < 0)
        reboot_loader();
#ifdef INSTALLED_DESKTOP
    close(pulse[0]);
    /* The first initramfs console can be absent. Keep the pipe out of
     * stdin/stdout/stderr before those descriptors are initialized. */
    if (pulse[1] < 3) {
        int fd = fcntl(pulse[1], F_DUPFD_CLOEXEC, 3);
        if (fd < 0)
            reboot_loader();
        close(pulse[1]);
        pulse[1] = fd;
    }
    int marker = open("/run/resident", O_CREAT | O_EXCL | O_CLOEXEC | O_WRONLY, 0444);
    if (marker < 0)
        reboot_loader();
    close(marker);
#endif
    if (mount("devtmpfs", "/dev", "devtmpfs", MS_NOSUID, 0) ||
        mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, 0) ||
        mount("sysfs", "/sys", "sysfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, 0) ||
        mount("tmpfs", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV, "size=128m,mode=1777") ||
        !make_home())
        reboot_loader();
#if defined(WITH_RETAIL_UI) && !defined(PR13_OVERLAY)
    /* MeeGo Terminal opens /dev/ptmx as the desktop user. Keep each slave private. */
    if ((mkdir("/dev/pts", 0755) && errno != EEXIST) ||
        mount("devpts", "/dev/pts", "devpts", MS_NOSUID | MS_NOEXEC, "mode=0600"))
        say("Terminal devpts unavailable errno=%d\n", errno);
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    {
        const char *step = NULL;
        if (mkdir("/sys/fs/cgroup", 0755) && errno != EEXIST)
            step = "mkdir_root";
        else if (mount("cgroup2", "/sys/fs/cgroup", "cgroup2",
                       MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL))
            step = "mount";
        else {
            int f = open("/sys/fs/cgroup/cgroup.subtree_control", O_WRONLY | O_CLOEXEC);
            if (f < 0 || write(f, "+cpu", 4) != 4)
                step = "subtree_cpu";
            if (f >= 0)
                close(f);
        }
        for (uint32_t i = 0; !step; ++i) {
            struct boost_group_config group = boost_group_at(i);
            if (!group.name)
                break;
            char dir[64];
            snprintf(dir, sizeof dir, "/sys/fs/cgroup/%s", group.name);
            if (mkdir(dir, 0755) && errno != EEXIST) {
                step = "mkdir_group";
                break;
            }
            char wpath[80];
            snprintf(wpath, sizeof wpath, "%s/cpu.weight", dir);
            int f = open(wpath, O_WRONLY | O_CLOEXEC);
            size_t len = strlen(group.weight);
            if (f < 0 || write(f, group.weight, len) != (ssize_t)len)
                step = "weight";
            if (f >= 0)
                close(f);
        }
        if (step)
            say("GOV unavailable=%s errno=%d\n", step, errno);
        else
            cgroup_ready = 1;
    }
#endif
    umask(0022);
    mkdir("/tmp/.X11-unix", 01777);
    chmod("/tmp/.X11-unix", 01777);
    const char *dirs[] = {"/home/user",
                          "/home/user/.config",
                          "/home/user/.gconf",
                          "/home/user/.cache",
                          "/home/user/.local",
                          "/home/user/.local/share",
                          "/home/user/.local/share/applications",
#ifdef WITH_RETAIL_UI
                          "/var/run/dbus",
                          "/var/run/applauncherd.lock",
                          "/var/run/single-instance-locks",
                          "/var/cache/timed",
                          "/var/cache/timed/aegis",
                          "/home/user/MyDocs",
                          "/home/user/MyDocs/.wallpapers",
                          "/home/user/.wallpapers",
#endif
                          "/home/user/.calendar",
#ifndef PR13_OVERLAY
                          "/home/user/.calendar/db",
                          "/etc/osso-af-init/gconf-dir",
                          "/etc/osso-af-init/gconf-dir/meegotouch",
                          "/etc/osso-af-init/gconf-dir/meegotouch/theme",
                          "/etc/osso-af-init/gconf-dir/meegotouch/%gconf.xml",
                          "/etc/osso-af-init/gconf-dir/meegotouch/theme/%gconf.xml",
#endif
#ifdef PR13_NETWORKS
                          "/var/lib/bluetooth",
#endif
                          "/var/lib/xkb",
                          "/var/cache/meegotouch",
                          "/var/cache/meegotouch/css",
                          "/var/cache/meegotouch/themedaemon",
                          "/var/cache/meegotouch/themedaemon/images",
                          NULL};
    for (int i = 0; dirs[i]; i++)
        if (chown(dirs[i], 1000, 1000))
            reboot_loader();
    chmod("/home/user", 0700);
#ifndef PR13_OVERLAY
    chmod("/etc/osso-af-init/gconf-dir", 0700);
#endif
    int null = open("/dev/null", O_RDWR);
    if (null >= 0) {
        for (int i = 0; i < 3; i++)
            dup2(null, i);
        if (null > 2)
            close(null);
    }
#ifndef WITH_MCOMPOSITOR
    vt = open("/dev/tty1", O_WRONLY | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (vt < 0)
        vt = open("/dev/console", O_WRONLY | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (vt >= 0)
        dprintf(vt, "\033[2J\033[H\033[1;36mHARMATTAN / ONEPLUS 6T / RAM ONLY\033[0m\n\n");
#endif
    struct utsname u = {0};
    uname(&u);
    char model[256] = "unknown";
    get("/proc/device-tree/model", model, sizeof model);
    say("HARMATTAN-RAM %s\n%s | Linux %s %s | page=%ld\n", RUN_ID, model, u.release, u.machine,
        sysconf(_SC_PAGESIZE));
#ifdef MYDOCS_CHECK
    say("Read-only userdata check. Automatic return to bootloader.\n");
#elif defined(MYDOCS_PIN)
    say("Paired MyDocs. Use the Power application for maintenance.\n");
#elif defined(INSTALLED_DESKTOP)
    say("No disk mounts. Use the Power application for maintenance.\n");
#else
    say("No disk mounts. Automatic return to bootloader.\n");
#endif
    if (strcmp(model, "OnePlus 6T") || strcmp(u.machine, "aarch64") ||
        sysconf(_SC_PAGESIZE) != 4096)
        reboot_loader();
#ifdef WITH_MCOMPOSITOR
    /* Keep the text report in RAM and on the paired USB link. */
    say("BOOT_LOGO graphics=%d\n", startup_graphics());
#endif
    base_environment();
#ifdef USB_GADGET
    if (gadget())
        say("configfs error %s\n", strerror(errno));
    bind_usb();
#endif
#ifdef SYSTEM_UI
    if (!sample_time()) {
        say("CLOCK unavailable, returning to bootloader\n");
#ifdef WITH_USB
        for (int attempt = 0; attempt < 14; ++attempt) {
            bind_usb();
            if (port >= 0)
                send_frame();
            usleep(250000);
        }
#endif
        reboot_loader();
    }
#endif
#ifdef REVIEW_UTC
    review_crash();
#endif
#ifdef FAJITA_AMS641RW
    module("/fajita_ams641rw.ko");
#endif
#ifdef PR13_OVERLAY
    int overlay_loaded = !module("/modules/overlay.ko");
#endif
    module("/gpi.ko");
    module("/rmi_core.ko");
    module("/rmi_i2c.ko");
    module("/bq27xxx_battery.ko");
    module("/bq27xxx_battery_i2c.ko");
#ifdef INSTALL_STAGE
    if (!access("/etc/install", R_OK)) {
        say("Paired maintenance. Keep USB connected.\n");
        int result = commission();
        say("Maintenance status=%d\n", result);
        sleep(2);
        reboot_loader();
    }
#endif
#ifdef WITH_RESCUE_COPY
    if (!access("/etc/rescue", R_OK)) {
        say("One-use rescue copy. Keep USB connected.\n");
        int done = rescue_copy();
        say("Rescue copy complete=%d\n", done);
        sleep(2);
        reboot_loader();
    }
#endif
#ifdef WAIT_ON_BATTERY
    if (!wait_on_usb()) {
        say("Early return: power guard\n");
        gauge(&(struct reading){0}, 1);
        for (int i = 0; i < 10; i++) {
            bind_usb();
            if (port >= 0)
                send_frame();
            usleep(350000);
        }
        reboot_loader();
    }
    start = ms();
    pid_t active_timer = fork();
    if (!active_timer) {
        sleep(LIFETIME + 15);
        reboot_loader();
    }
    if (active_timer < 0)
        reboot_loader();
#endif
#ifdef WCN739_DAILY
    /* Try the original still before the runtime and bus probes. The
     * normal loop retries discovery if the panel is still binding. */
    if (!power_sample(0))
        show_startup_logo(start);
#endif
    int ok = run("arm64", (char *[]){"/bin/arm64", 0}, "HARMATTAN_ARM64_EXEC_OK");
    ok &= run("arm32", (char *[]){"/bin/armv7", 0}, "HARMATTAN_ARM32_EXEC_OK");
    ok &= run("Nokia BusyBox",
              (char *[]){"/bin/busybox", "sh", "-c", "echo PR13_BusyBox_$((20+22))", 0},
              "PR13_BusyBox_42");
#ifdef PR13_OVERLAY
    ok &= overlay_loaded;
#else
    ok &= check_qt();
#endif
    say("CORE=%s\n", ok ? "PASS" : "FAIL");
#ifdef WITH_RETAIL_UI
    session_environment();
#endif
    /* With the retail overlay, start_loaded_hardware gates all consumers
     * on start_buses() after load-pack has published the guest root. */
#ifndef PR13_OVERLAY
#ifdef WITH_RETAIL_UI
    int bus = start_buses();
#else
    int bus = run("PR1.3 dbus-daemon",
                  (char *[]){"/bin/dbus-daemon", "--config-file=/etc/bus.conf", "--fork",
                             "--print-address=1", 0},
                  "unix:path=/tmp/bus");
    if (bus)
        bus = run("PR1.3 qdbus ListNames",
                  (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                             "org.freedesktop.DBus.ListNames", 0},
                  "org.freedesktop.DBus");
#endif
    say("SESSION_BUS=%s\n", bus ? "PASS" : "FAIL");
    ok &= bus;
#endif

    int sampled = 0, button = -1;
    long check_after = 0, finish_at = 0;
#ifdef WITH_USB
    long next = 0;
#endif
#ifdef INSTALLED_DESKTOP
    while (1) {
#else
    while (ms() < start + LIFETIME * 1000L) {
#endif
#ifdef USB_GADGET
        bind_usb();
#endif
        if (!finish_at && ms() >= check_after) {
#ifdef INSTALLED_DESKTOP
            int verbose = !sampled;
            long beat = 0;
            int fd = open("/run/ui-alive", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            if (fd >= 0) {
                if (read(fd, &beat, sizeof beat) != sizeof beat)
                    beat = 0;
                close(fd);
            }
            if ((ms()-start < 40000 || (beat > 0 && beat <= ms() && ms()-beat < 15000)) &&
                write(pulse[1], "1", 1) != 1)
                reboot_loader();
#else
            int verbose = !sampled || ms() > start + LIFETIME * 1000L - 4000;
#endif
#ifdef WITH_RADIO_GUARD
            static long next_gauge;
            if (ms() >= next_gauge) {
                verbose = 1;
                next_gauge = ms() + 60000;
            }
#endif
            int stop = power_sample(verbose);
#ifdef WITH_RESIDENT
            stop |= !resident_supply_ok();
#endif
#ifdef INSTALLED_DESKTOP
            if (stop) {
                installed_power(P_OFF);
            }
#endif
            if (stop || !ok) {
                say("Early return: %s\n", stop ? "power guard" : "core services");
                finish_at = ms() + 2600;
            }
            check_after = ms() + 3500;
        }
#ifdef WITH_MCOMPOSITOR
        if (!finish_at && !sampled)
            show_startup_logo(start);
#endif
#ifdef EARLY_UI_PACK
        /* Overlap the checked RAM transfer with panel observation once
         * USB enumerates. Only the paired reader sends a matching pack.
         * Driver startup still waits for the panel and the pack result.
         * Desktop acceptance keeps its original Gallery miner order. */
        if (!finish_at && !sampled && !loader && port >= 0) {
            char path[sizeof controller + 32], state[32];
            snprintf(path, sizeof path, "/sys/class/udc/%s/state", controller);
            if (!get(path, state, sizeof state) && !strcmp(state, "configured"))
                request_hardware();
        }
#endif
        if (!finish_at && !sampled && ms() > start + 4500) {
            devices();
#ifdef PANEL_REPORT
            panel_snapshot("boot");
#endif
#ifdef FAJITA_AMS641RW
            if (panel_initialized() && !module("/fajita_panel_state.ko"))
                report_dcs("online", say);
            else {
                say("Early return: AMS641RW setup failed\n");
                finish_at = ms() + 3200;
                continue;
            }
#ifdef PANEL_CYCLE
            if (!exercise_panel()) {
                say("Early return: panel cycle failed\n");
                finish_at = ms() + 3200;
                continue;
            }
            report_dcs("warm", say);
#endif
#else
#ifdef PANEL_STATE
            if (is_fajita_panel() && display_active() && !module("/fajita_panel_state.ko"))
                report_dcs("before", say);
#endif
            if (!cycle_display())
                say("Display power sequence was not confirmed\n");
#ifdef PANEL_STATE
            report_dcs("after", say);
#endif
#endif
            say("DEVICES_SAMPLED\n");
            sampled = 1;
            button = power_key();
            say("Power key available=%d\n", button >= 0);
#ifndef WITH_MCOMPOSITOR
            start_view();
#endif
        }
#ifdef WITH_MCOMPOSITOR
        static int started;
        if (sampled && !finish_at && !started) {
            if (hardware_service > 0) {
                int complete = sensors_ready();
#ifdef PR13_UPSTART
                if (complete < 0) {
                    say("Early return: missing initial sensor data\n");
                    finish_at = ms() + 2700;
                    continue;
                }
#endif
#ifdef WCN739_DAILY
                extern unsigned char fajita_startup_step(unsigned char *, _Bool, _Bool);
                static unsigned char startup_state;
                unsigned char actions = fajita_startup_step(&startup_state,
                    strstr(report, "\nDSP slpi=1 rpc=1 reader=1\n") != NULL, complete);
                if (actions & 1)
                    prepare_view();
                started = actions & 2;
#else
                started = complete;
#endif
                if (started) {
#ifdef PR13_EARLY_RADIO
                    starting_desktop = 1;
#endif
                    start_view();
#ifdef PR13_EARLY_RADIO
                    starting_desktop = 0;
#endif
                }
            } else if (loader < 0 || ms() - start > 15000 + 1000 * LAYER_WAIT) {
                say("Early return: compositor extension unavailable\n");
                finish_at = ms() + 2600;
            }
        }
#endif
        if (!finish_at && button >= 0) {
            int power = released_power(button);
#ifdef WITH_RESIDENT
            if (power)
                power_disarm();
#endif
            if (power) {
#ifdef WITH_HARDWARE
                say("Early return: %s\n", power > 0 ? "power key" : "power input error");
                finish_at = ms() + 1250;
#else
                say("Early return: power key or input error\n");
                finish_at = ms() + 250;
#endif
            }
        }
#ifdef WITH_RETAIL_UI
        if (!finish_at && mode_status[0] >= 0 && !shutdown_since) {
            unsigned peer;
            ssize_t count = read(mode_status[0], &peer, sizeof peer);
            long now = ms();
            if (count == sizeof peer && heartbeat > 0 && peer == (unsigned)heartbeat &&
                mce_pid > 0 && matching_hold(power_hold, now)) {
                shutdown_since = now;
                say("MODE shutdown=dsme pid=%u ms=%ld held=%d\n", peer, now, !power_hold.up);
            } else if (!count) {
                /* The observer closes normally with xbridge. check_view()
                 * reaps both and detects any premature exit separately. */
                close(mode_status[0]);
                mode_status[0] = -1;
            } else if (count > 0 || (errno != EAGAIN && errno != EINTR)) {
                say("Early return: unconfirmed mode service\n");
                finish_at = now + 2600;
            }
        }
#ifdef WITH_RESIDENT
        if (shutdown_since || (power_hold.down && !power_hold.up))
            power_disarm();
        else if (sampled && !finish_at)
            poll_power_menu();
#endif
        /* PR1.3 shutdown.conf gives sysuid five seconds. No power-off
         * command on a temporary boot. A fixed replay runs to its end. */
#ifndef UI_CHECK
        if (!finish_at && shutdown_since && ms() - shutdown_since >= 5000) {
#ifdef INSTALLED_DESKTOP
            installed_power(P_OFF);
#else
            say("Early return: power key\n");
#endif
            finish_at = ms() + 1250;
        }
#endif
#endif
        if (sampled && (!finish_at || exited)
#ifdef WITH_MCOMPOSITOR
            && started
#endif
            )
            check_view();
        if (!finish_at && exited) {
            power_sample(1);
#ifdef WITH_PERFORMANCE
            performance_end();
#endif
#ifdef PR13_UPSTART
#if defined(PROBE_HISTORY) || defined(PR13_POLICY_RECOVERY)
            /* The screen service can exit first. Require the real bridge
             * status before allowing either post-replay fault sequence. */
            for (int i = 0; i < 20 && bridge > 1; ++i) {
                usleep(10000);
                poll_display_exit();
            }
#endif
#ifdef PROBE_HISTORY
            int recovery = strstr(report, "\nEXIT bridge=0\n") && strstr(report, "\nEXIT history-check=0\n") &&
                           strstr(report, "label=final_home front=home ");
#elif defined(PR13_POLICY_RECOVERY)
            int recovery = strstr(report, "\nEXIT bridge=0\n") ? 2 : -1;
#else
            int recovery = 0;
#endif
            if (up_pid > 1)
#if defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
                run("Modem final", (char *[]){"/bin/bus-check", "hal", "final", NULL}, NULL);
#else
                run("Offline final", (char *[]){"/bin/bus-check", "hal", "final", NULL}, NULL);
#endif
#if defined(PR13_NETWORKS) || defined(PR13_LIVE_ICD)
            if (up_pid > 1) {
#ifdef PR13_BLUETOOTH
                char setup[12];
                if (!get("/run/hci-setup", setup, sizeof setup))
                    say("HCI setup=%s\n", setup);
#ifdef WCN739_RESIDENT
                if (!access("/run/hci-present", F_OK))
#endif
                    bluetooth_status("final");
#endif
                char stamp[64], peers[192];
#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
                if (!get("/run/networks-begin", stamp, sizeof stamp))
                    say("NETWORK begin=%s\n", stamp);
#endif
                if (!get("/run/networks-started", stamp, sizeof stamp))
                    say("NETWORK event=%s\n", stamp);
                if (!get("/run/network-owners", peers, sizeof peers))
                    say("%s\n", peers);
                run("Networks final", (char *[]){"/bin/bus-check", "networks", "final", NULL}, "NETWORK phase=final ");
#ifdef PR13_SETUP
                run("Activation final", (char *[]){"/bin/bus-check", "activation", "final", NULL}, NULL);
                say("TRACKER_STOP waiting=%d\n", access("/run/tracker-result", F_OK) && errno == ENOENT);
                up_setup_report();
                run("First use", (char *[]){"/bin/bus-check", "first-use", NULL}, NULL);
#endif
            }
#endif
#ifdef PR13_OVERLAY
            if (up_pid > 1)
                jobs_launcher_report();
#endif
            if (up_pid > 1 && !up_shutdown(recovery))
                say("UP shutdown=failed\n");
            else if (up_pid > 1)
                say("SESSION cleared=%d\n", access("/tmp/session_bus_address.user", F_OK) && errno == ENOENT &&
                    access("/tmp/dbus-info-address", F_OK) && errno == ENOENT &&
                    access("/tmp/dbus-info-pid", F_OK) && errno == ENOENT);
#ifdef PR13_SETUP
            if (up_pid > 1)
                up_tracker_result();
#endif
#endif
            say("VIEWER_EXIT=finished\n");
#ifdef WITH_USB
            finish_at = ms() + 2700;
#else
            break;
#endif
        }
#ifdef PANEL_REPORT
#ifdef WITH_HARDWARE
        if (sampled && !finish_at) {
            monitor_hardware();
#if defined(PR13_BLUETOOTH) && defined(WCN739_DAILY)
            if (host_granted && !host_fault() && host_connected()) {
                static int uart_started, sampled_hci;
                /* WLAN has already installed rfkill and pwrseq by this point. */
                if (!uart_started && daily_driver_ready
#ifdef WCN739_RESIDENT
                    && !access("/run/bluetooth-request", F_OK)
#endif
                ) {
                    uart_started = 1;
                    bluetooth_modules(0);
                }
                /* The Upstart namespace has a private /sys. Export only
                 * the appearance of hci0, never the host sysfs tree. */
                if (uart_started == 1 && !access("/sys/class/bluetooth/hci0", F_OK) &&
                    !mkdir("/run/hci-present", 0500)) {
                    uart_started = 2;
#ifdef WCN739_RESIDENT
                    extern int up_bluetooth(void);
                    if (up_bluetooth() < 0)
                        say("WCN_DAEMON failed=1\n");
#endif
                }
                if (uart_started == 2 && !sampled_hci && !access("/run/network-owners", F_OK)) {
                    sampled_hci = 1;
                    bluetooth_status("started");
                }
            }
#endif
#ifdef PR13_MODEM_OBSERVER
            /* Observe the same read-only services on both diagnostic
             * samples. Neither check initiates a QMI transaction. */
            static int observed;
            if (host_granted && !host_fault() && host_connected()) {
#ifdef PR13_BLUETOOTH
                static int uart_started;
                if (!uart_started) {
                    uart_started = 1;
                    bluetooth_modules(0);
                }
#endif
                if (started && mpi_end) {
#ifdef PR13_BLUETOOTH
                    static int sampled_hci;
                    if (!sampled_hci && !access("/run/network-owners", F_OK)) {
                        sampled_hci = 1;
                        bluetooth_status("started");
                    }
#endif
                    observe_reception();
                }
                if (!observed && strstr(report, "\nBASEBAND uim=") &&
                    strstr(report, "\nWCN739 settings=1\n") && strstr(report, "\nGLES swaps=10 ")) {
                    observed = 1;
                    run("Modem refresh", (char *[]){"/bin/bus-check", "hal", "refresh", NULL}, NULL);
                }
                if (observed == 1 && strstr(report, "\nBASEBAND complete=1 ")) {
                    observed = 2;
                    run("Modem snapshot", (char *[]){"/bin/bus-check", "hal", "snapshot", NULL}, NULL);
                }
            }
#endif
#ifdef WITH_PERFORMANCE
            if (hardware_service > 0 && bridge > 0)
                performance_poll(port, cpid, xpid, bridge, system_ui);
#endif
#ifdef WITH_RADIO_GUARD
            finish_at = host_stop_deadline(hardware_service > 0, used);
#if defined(WCN739_RESIDENT) && defined(INSTALLED_DESKTOP)
            /* There is no USB report on an installed phone. After checking
             * every event, keep boot evidence and the latest whole lines.
             * Periodic gauge and lease samples must not end the session. */
            if (!finish_at && used > sizeof report * 3 / 4) {
                char *head = strchr(report + sizeof report / 2, '\n');
                char *tail = strchr(report + sizeof report * 5 / 8, '\n');
                if (head && tail && head < tail) {
                    memmove(head, tail, used - (tail - report) + 1);
                    used -= tail - head;
                }
            }
#endif
#endif
#if defined(WITH_STANDALONE) || defined(WITH_USB_NET)
            if (loader < 0 && hardware_service <= 0) {
#ifdef WITH_USB_NET
                say("Early return: USB network service unavailable\n");
#else
                say("Early return: no matching ROM payload or hardware service\n");
#endif
                finish_at = ms() + 2500;
            }
#endif
        }
#endif
#ifdef WITH_RADIO_GUARD
        if (finish_at)
            revoke_host_power();
#endif
        if (sampled
#ifdef WITH_MCOMPOSITOR
            && started
#endif
            )
            monitor_panel(start);
#endif
#ifdef WITH_USB
        if (port >= 0 && ms() > next) {
#ifdef WITH_HARDWARE
            static size_t sent;
            static long repeat;
            if (sent != used || ms() >= repeat || finish_at || loader > 0) {
                send_frame();
                sent = used;
                repeat = ms() + 5000;
            }
#else
            send_frame();
#endif
#if defined(UI_CHECK) || defined(WCN739_WEB) || defined(WCN739_SETTINGS_CHECK) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
            send_preview();
#endif
#ifdef LIVE_SESSION
            /* Send a new receipt on the next supervisor tick. Unchanged
             * reports still use the normal five second keepalive. */
            next = ms() + (strstr(report, "\nLIVE opened=") ? 25 : 480);
#elif defined(WITH_RADIO_GUARD)
            next = ms() + (loader < 0 ? 50 : 480);
#else
            next = ms() + 480;
#endif
        }
#endif
        if (finish_at && ms() >= finish_at)
            break;
        usleep(50000);
    }
    say("Returning to bootloader.\n");
    reboot_loader();
}
