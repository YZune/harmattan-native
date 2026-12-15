/* The original DSME and MCE run without root. No OMAP, radio, runlevel
 * or watchdog module is present. The only input to MCE consists of a
 * power key and anonymous activity, in Linux ARM32 evdev format. */
#define DSME_PROGRAM "/sbin/dsme-server"
#define MCE_PROGRAM "/sbin/mce"
#include "mode_evdev.h"
#include "mode_heartbeat.h"
#define MODE_LIGHT "/run/mode-light"
#define MODE_PANEL MODE_LIGHT "/display0"
static int mode_keys = -1, mode_touch = -1;
static pid_t mce_pid;
static int mode_status[2] = {-1, -1};
static int pulse_pair[2] = {-1, -1};
static struct pulse_source pulses;
static long pulse_start;

static int mode_property(const char *path, const char *value, int writable) {
    int f = open(path, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0644);
    if (f < 0)
        return 0;
    size_t length = strlen(value);
    int ok = write(f, value, length) == (ssize_t)length && (!writable || !fchown(f, 1000, 1000));
    close(f);
    return ok;
}

static int mode_stream(const char *path) {
    if (mkfifo(path, 0600) || chown(path, 0, 1000) || chmod(path, 0640))
        return -1;
    return open(path, O_RDWR | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
}

static int mode_devices(void) {
    if (pipe2(mode_status, O_NONBLOCK | O_CLOEXEC) || mkdir(MODE_INPUT, 0755) ||
        mkdir(MODE_LIGHT, 0755) || mkdir(MODE_PANEL, 0755) ||
        /* libdisplay probes display0 itself with access(W_OK) before
         * selecting the display0/device/lpm interface. Only this RAM
         * directory is group-writable. No physical sysfs access. */
        chown(MODE_PANEL, 0, 1000) || chmod(MODE_PANEL, 01770) ||
        mkdir(MODE_PANEL "/device", 0755) || mkdir("/var/run/mce", 0700) ||
        chown("/var/run/mce", 1000, 1000))
        return 0;
    mode_keys = mode_stream(MODE_INPUT "/event0");
    mode_touch = mode_stream(MODE_INPUT "/event1");
    /* Keep the read-only proximity stream open. No sensor changes are
     * available on this port. Refuse a pre-existing device node. */
    return mode_keys >= 0 && mode_touch >= 0 && mode_stream("/dev/apds990x0") >= 0 &&
           mode_property(MODE_LIGHT "/blank", "0\n", 1) &&
           mode_property(MODE_PANEL "/max_brightness", "100\n", 0) &&
           mode_property(MODE_PANEL "/brightness", "60\n", 1) &&
           mode_property(MODE_PANEL "/device/lpm", "0\n", 1);
}

/* The original screen-lock extension sets device/lpm when its clock
 * surface is ready. Share only these RAM properties between it and MCE. */
static int panel_namespace(void) {
    return !unshare(CLONE_NEWNS) &&
           !mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL) &&
           !mount(MODE_LIGHT, "/sys/class/backlight", NULL, MS_BIND, NULL);
}

static int mode_namespace(void) {
    char pid[24];
    snprintf(pid, sizeof pid, "%d\n", (int)getpid());
    return mode_property("/run/mode-pid", pid, 0) && panel_namespace() &&
           !mount(MODE_INPUT, "/dev/input", NULL, MS_BIND, NULL) &&
           !mount(MODE_LIGHT "/blank", "/dev/fb0", NULL, MS_BIND, NULL);
}
