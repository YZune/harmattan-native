/* Publish only the translated panel as evdev. Xorg runs as the UI user
 * with no access to physical input nodes. The writer belongs to xbridge. */
#include <linux/uinput.h>
#include <sys/ioctl.h>

static int panel_mt = -1;

static int panel_node(int fd) {
    char dev[32] = {0};
    if (ioctl(fd, UI_GET_SYSNAME(sizeof dev), dev) < 0 || strncmp(dev, "input", 5) ||
        !dev[5] || strspn(dev + 5, "0123456789") != strlen(dev + 5))
        return 0;
    for (int attempt = 0; attempt < 20; ++attempt) {
        for (int i = 0; i < 32; ++i) {
            char path[128], node[64];
            snprintf(path, sizeof path, "/sys/class/input/%s/event%d", dev, i);
            snprintf(node, sizeof node, "/dev/input/event%d", i);
            if (access(path, F_OK) || access(node, F_OK))
                continue;
            return !chmod(node, 0600) && !chown(node, 1000, 1000) &&
                   !symlink(node, "/dev/input/pr13-touch");
        }
        usleep(10000);
    }
    return 0;
}

static int panel_input(void) {
    if (module("/uinput.ko"))
        return 0;
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    struct uinput_setup setup = {.name = "Harmattan touch", .id.bustype = BUS_VIRTUAL};
    /* Xorg scales against the axis extent. A maximum of 853 maps 480
     * to 481. The coordinates themselves remain in [0,854) x [0,480). */
    const struct uinput_abs_setup axes[] = {
        {.code = ABS_X, .absinfo.maximum = CANVAS_W},
        {.code = ABS_Y, .absinfo.maximum = CANVAS_H},
        {.code = ABS_MT_POSITION_X, .absinfo.maximum = CANVAS_W},
        {.code = ABS_MT_POSITION_Y, .absinfo.maximum = CANVAS_H},
        {.code = ABS_MT_TRACKING_ID, .absinfo.maximum = 9},
        {.code = ABS_MT_TOUCH_MAJOR, .absinfo.maximum = 863}
    };
    if (fd < 0)
        return 0;
    if (ioctl(fd, UI_SET_EVBIT, EV_ABS) || ioctl(fd, UI_SET_EVBIT, EV_KEY) ||
        ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH) || ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT))
        goto fail;
    for (unsigned i = 0; i < sizeof axes / sizeof *axes; ++i)
        if (ioctl(fd, UI_SET_ABSBIT, axes[i].code) || ioctl(fd, UI_ABS_SETUP, &axes[i]))
            goto fail;
    if (ioctl(fd, UI_DEV_SETUP, &setup) || ioctl(fd, UI_DEV_CREATE) || !panel_node(fd))
        goto fail;
    panel_mt = fd;
    return 1;
fail:
    close(fd);
    return 0;
}
