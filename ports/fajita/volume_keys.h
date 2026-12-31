/* Both the board worker and xbridge see the supervisor's /dev. The
 * original qmkeyd2 reads the private /dev of the guest's PID 1. */
#pragma once
#ifdef PR13_UPSTART
#define GPIO_KEYS "/proc/1/root/dev/input/gpio-keys"
#else
#define GPIO_KEYS "/dev/input/gpio-keys"
#endif

#ifdef UI_CHECK
/* Write the two ARM32 input_event records only to the private replay FIFO. */
static inline int replay_volume_key(int sec, int usec, unsigned short code, int value) {
    struct arm_key { int sec, usec; unsigned short type, code; int value; };
    struct arm_key events[] = {
        {sec, usec, EV_KEY, code, value},
        {sec, usec, EV_SYN, SYN_REPORT, 0}
    };
    int fd = open(GPIO_KEYS, O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    struct stat st;
    int ok = !fstat(fd, &st) && S_ISFIFO(st.st_mode) && st.st_uid == 0 && st.st_gid == 1000 &&
             (st.st_mode & 0777) == 0640 && write(fd, events, sizeof events) == sizeof events;
    return !close(fd) && ok;
}
#endif
