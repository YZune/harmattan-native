/* Read the 6T fuel gauge only. No charger commands, calibration or sysfs writes. */
#include "battery.h"
#include <linux/input.h>
#include <sys/ioctl.h>
#include "key_device.h"

static int power_key(void) {
    return key_device("pm8941_pwrkey");
}

/* Require a complete press/release after startup. Ignore repeats, a release
 * left over from boot selection, and input lost due to a dropped report. */
static int released_power(int fd) {
    static int pressed;
    struct input_event events[16];
    ssize_t n = read(fd, events, sizeof events);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return 0;
    if (n < 1 || n % sizeof events[0])
        return -1;
    for (unsigned i = 0; i < n / sizeof events[0]; ++i) {
        struct input_event e = events[i];
        if (e.type == EV_SYN && e.code == SYN_DROPPED)
            pressed = 0;
        if (e.type != EV_KEY || e.code != KEY_POWER)
            continue;
        if (e.value == 1)
            pressed = 1;
        if (!e.value && pressed)
            return 1;
    }
    return 0;
}
static int gauge(struct reading *value, int report_stats) {
    DIR *dir = opendir("/sys/class/power_supply");
    if (!dir)
        return 0;
    int found = 0;
    struct dirent *e;
    while ((e = readdir(dir))) {
        if (strncmp(e->d_name, "bq27411-", 8))
            continue;
        static const char *const keys[] = {"type",        "capacity", "voltage_now",
                                           "current_now", "temp",     "status"};
        char v[6][60];
        for (unsigned k = 0; k < 6; k++) {
            char file[384];
            snprintf(file, sizeof file, "/sys/class/power_supply/%s/%s", e->d_name, keys[k]);
            if (get(file, v[k], sizeof v[k]))
                strcpy(v[k], "?");
        }
        if (strcmp(v[0], "Battery"))
            continue;
        if (report_stats)
            say("POWER %s capacity=%s voltage_uV=%s current_uA=%s temp_dC=%s status=%s\n",
                e->d_name, v[1], v[2], v[3], v[4], v[5]);
        value->charging = !strcmp(v[5], "Charging");
        found = number(v[1], &value->capacity) && number(v[2], &value->voltage_uv) &&
                number(v[3], &value->current_ua) && number(v[4], &value->decicelsius);
        break;
    }
    if (report_stats && !found)
        say("POWER no valid battery reading\n");
    closedir(dir);
    return found;
}
static int power_sample(int report_stats) {
    struct reading r = {0};
    return !gauge(&r, report_stats) || decide(&r, 0) != ALLOW_SESSION;
}
