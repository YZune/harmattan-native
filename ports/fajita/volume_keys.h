/* The board worker and xbridge see the supervisor's /dev. Reach
 * the guest's input nodes through the private mount of its PID 1. */
#pragma once
#define VOLUME_PAD "/dev/input/gpio-keys"
#ifdef PR13_UPSTART
#define GPIO_KEYS "/proc/1/root" VOLUME_PAD
#else
#define GPIO_KEYS VOLUME_PAD
#endif

#if defined(UI_CHECK) && defined(PR13_UPSTART) && defined(PR13_OVERLAY) && \
    (defined(DESKTOP_CHECK) || defined(APPS_CHECK))
#define REPLAY_KEY_DIR "/dev/.qmkeyd"
#define REPLAY_PAD REPLAY_KEY_DIR "/gpio-keys"
#define GPIO_KEYS_SOURCE "/proc/1/root" REPLAY_PAD
#else
#define GPIO_KEYS_SOURCE GPIO_KEYS
#endif

#ifdef UI_CHECK
static inline int replay_pipe_mode(const struct stat *st) {
    return S_ISFIFO(st->st_mode) && st->st_uid == 0 && st->st_gid == 1000 && (st->st_mode & 07777) == 0640;
}

/* Write the two ARM32 input_event records only to the private replay FIFO. */
static inline int replay_volume_key(int sec, int usec, unsigned short code, int value) {
    struct arm_key { int sec, usec; unsigned short type, code; int value; };
    struct arm_key events[] = {
        {sec, usec, EV_KEY, code, value},
        {sec, usec, EV_SYN, SYN_REPORT, 0}
    };
    int fd = open(GPIO_KEYS_SOURCE, O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    struct stat st;
    int ok = !fstat(fd, &st) && replay_pipe_mode(&st) && write(fd, events, sizeof events) == sizeof events;
    return !close(fd) && ok;
}
#endif
