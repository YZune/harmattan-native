/* An ordinary screen-off / screen-on request for the 6T. The first
 * prepare can inherit a dark bootloader display. A successful ioctl does
 * not confirm that the panel emits light. Keep the kernel's sequencing. */
#include "panel.h"

#ifdef FAJITA_AMS641RW
/* Linux's AMS641RW driver has already reset and initialized the panel.
 * Do not interrupt that sequence with the workaround for the older driver. */
static int panel_initialized(void) {
    const char *base = "/sys/bus/mipi-dsi/devices/ae94000.dsi.0/driver";
    char path[256];
    ssize_t n = readlink(base, path, sizeof(path) - 1);
    int bound = 0;
    if (n > 0 && n < (ssize_t)sizeof(path) - 1) {
        path[n] = 0;
        const char *name = strrchr(path, '/');
        bound = name && !strcmp(name + 1, "fajita-ams641rw");
    }
    int prepared = field_is("/sys/module/fajita_ams641rw/parameters/prepared", "1");
    int enabled = field_is("/sys/module/fajita_ams641rw/parameters/enabled", "1");
    int active = is_fajita_panel() && display_active();
    say("DISPLAY_INIT driver=ams641rw bound=%d prepared=%d enabled=%d active=%d\n",
        bound, prepared, enabled, active);
    return bound && prepared && enabled && active;
}
#ifdef PANEL_CYCLE
/* Before X starts, exercise the bound panel without disabling the DPU. */
static int exercise_panel(void) {
    if (!is_fajita_panel() || !display_active())
        return 0;
    long start = ms();
    if (put("/sys/bus/mipi-dsi/devices/ae94000.dsi.0/panel_restart", "1"))
        return 0;
    usleep(200000);
    int on = display_active() && is_fajita_panel();
    if (!on || !field_is("/sys/module/fajita_ams641rw/parameters/prepared", "2") ||
        !field_is("/sys/module/fajita_ams641rw/parameters/enabled", "2"))
        return 0;
    say("PANEL_CYCLE elapsed=%ld prepared=2 enabled=2\n", ms()-start);
    return 1;
}
#endif
#else
static int cycle_display(void) {
    if (!is_fajita_panel()) {
        say("DISPLAY_CYCLE unsupported panel\n");
        return 0;
    }
    int fd = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        say("DISPLAY_CYCLE no fb0 errno=%d\n", errno);
        return 0;
    }
    long start = ms();
    int down = ioctl(fd, FBIOBLANK, (unsigned long)FB_BLANK_POWERDOWN) == 0 ? 0 : errno;
    usleep(260000);
    int asleep = field_is(DSI "/dpms", "Off");
    int up = ioctl(fd, FBIOBLANK, (unsigned long)FB_BLANK_UNBLANK) == 0 ? 0 : errno;
    close(fd);
    usleep(200000);
    int awake = display_active();
    say("DISPLAY_CYCLE down=%d off=%d up=%d on=%d elapsed=%ld\n", down, asleep, up, awake,
        ms() - start);
    return !down && asleep && !up && awake;
}
#endif
