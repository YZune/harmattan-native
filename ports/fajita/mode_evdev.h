/* ARM EABI input_event. The PR1.3 daemons are 32-bit even with a
 * 64-bit kernel. Publish whole SYN_REPORT groups in one atomic write. */
#ifndef FAJITA_MODE_EVDEV_H
#define FAJITA_MODE_EVDEV_H
#include <linux/input.h>
#include <time.h>
#include <unistd.h>

#define MODE_INPUT "/run/mode-input"
struct mode_record {
    int sec, usec;
    unsigned short type, code;
    int value;
};
_Static_assert(sizeof(struct mode_record) == 16, "ARM32 evdev record");

static inline int mode_event(int fd, int type, int code, int value) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        return 0;
    struct mode_record data[2] = {
        {(int)t.tv_sec, (int)(t.tv_nsec/1000), type, code, value},
        {(int)t.tv_sec, (int)(t.tv_nsec/1000), EV_SYN, SYN_REPORT, 0}
    };
    return write(fd, data, sizeof data) == sizeof data;
}
#endif
