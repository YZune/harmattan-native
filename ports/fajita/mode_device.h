/* The original DSME and MCE run without root. The radio state plugin
 * has no modem control. MCE reads light and proximity from
 * the board driver separately from the two private evdev streams. */
#include "apds_sample.h"
#include "accel_sample.h"
#include <poll.h>
#define DSME_PROGRAM "/sbin/dsme-server"
#define DSME_ARGUMENTS "-l", "stderr", "-v", "3", "-p", "/lib/dsme/heartbeat.so", \
    "-p", "/lib/dsme/dbusproxy.so", "-p", "/lib/dsme/state.so", \
    "-p", "/lib/dsme/iphb.so", "-p", "/lib/dsme/dbusautoconnector.so"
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

/* Both the MCE ALS filter and sensorfw read during module initialization.
 * Leave PID 1's power, USB and hardware checks live while the DSP starts. */
static int sensors_ready(void) {
    static int fd = -1, accel = -1;
    static long start;
    if (!start)
        start = ms();
    if (fd < 0)
        fd = open(APDS_NODE, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (accel < 0)
        accel = open(ACCEL_DEVICE, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    struct pollfd input = {.fd = accel, .events = POLLIN};
    struct apds_sample first;
    int ready = fd >= 0 && poll(&input, 1, 0) == 1 && input.revents == POLLIN &&
                read(fd, &first, sizeof first) == sizeof first && first.status == APDS_BOTH;
    if (!ready && ms() - start < SENSOR_START_SECONDS * 1000L)
        return 0;
    if (fd >= 0)
        close(fd);
    if (accel >= 0)
        close(accel);
    say("SENSOR ready=%d wait=%ld\n", ready, ms() - start);
#ifdef PR13_UPSTART
    if (!ready)
        return -1;
#endif
    return 1;
}

#if defined(WCN739_DAILY) && !defined(WCN739_RESIDENT)
/* Seed the volatile store in the namespace where retail MCE will run. */
static int mode_daily_radios(void) {
    return mode_property("/var/lib/mce/radio_states.online", "15", 1) &&
           mode_property("/var/lib/mce/radio_states.offline", "15", 1);
}
#endif

static int mode_devices(void) {
#if defined(WCN739_STATION) || defined(WCN739_MOBILE) || defined(PR13_UPSTART)
    /* libradiostates discards the INI settings if either atomic save fails. */
    if (mkdir("/var/lib/mce", 0700) || chown("/var/lib/mce", 1000, 1000))
        return 0;
#if defined(WCN739_DAILY) && !defined(WCN739_RESIDENT) && !defined(PR13_OVERLAY)
    if (!mode_daily_radios())
        return 0;
#endif
#endif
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
    return mode_keys >= 0 && mode_touch >= 0 &&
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
#ifdef PR13_UPSTART
    if (!mode_property("/run/mode-next", pid, 0) || rename("/run/mode-next", "/run/mode-pid"))
        return 0;
#else
    if (!mode_property("/run/mode-pid", pid, 0))
        return 0;
#endif
    return panel_namespace() &&
           !mount(MODE_INPUT, "/dev/input", NULL, MS_BIND, NULL) &&
           !mount(MODE_LIGHT "/blank", "/dev/fb0", NULL, MS_BIND, NULL);
}
