/* A separate, read-only descriptor for the physical GPIO keypad opened
 * after startup. Do not accept X, D-Bus, replay, uinput or USB commands. */
struct wcn_consent {
    int64_t last, started, held, releasing;
    uint32_t pressed, done;
};
_Static_assert(sizeof(struct wcn_consent) == 40, "Rust consent ABI");
extern int wcn_key(struct wcn_consent *, int64_t, uint16_t, int);

static int wcn_keys_clear(int fd) {
    unsigned char keys[(KEY_MAX + 8) / 8] = {0};
    if (ioctl(fd, EVIOCGKEY(sizeof keys), keys) <= 0)
        return 0;
    return !memcmp(keys, (unsigned char[sizeof keys]){0}, sizeof keys);
}

static int wcn_keys_open(void) {
    /* sysuid.h creates the device alias only after checking the complete
     * physical gpio-keys bitmap. Leave its input and volume policy intact. */
    int fd = open("/dev/input/gpio-keys", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    int clock = CLOCK_MONOTONIC;
    struct input_id id;
    struct stat actual;
    if (fd < 0)
        return -1;
    if (ioctl(fd, EVIOCGID, &id) || id.bustype != BUS_HOST ||
        fstat(fd, &actual) || !S_ISCHR(actual.st_mode) || actual.st_uid || actual.st_gid != 1000 ||
        (actual.st_mode & 07777) != 0640 ||
        ioctl(fd, EVIOCSCLOCKID, &clock) || !wcn_keys_clear(fd)) {
        close(fd);
        return -1;
    }
    return fd;
}

static int wcn_consent(long now, long begin, int quiet) {
    static int fd = -1;
    static long opened;
    static struct wcn_consent keys;
    if (!opened) {
        if (now - begin < 30000)
            return 0;
        if (!quiet || access("/run/ui-until", R_OK))
            return now - begin < 45000 ? 0 : -1;
        if ((fd = wcn_keys_open()) < 0)
            return -1;
        opened = now_ms();
        dprintf(1, "MODEM confirm=volume-keys\n");
        return 0;
    }
    int verdict = 0;
    if (now < opened || now - opened >= 90000 || !quiet || (keys.started && now - keys.started > 7000))
        verdict = -1;
    for (int i = 0; !verdict && i < 16; i++) {
        struct input_event ev;
        ssize_t n = read(fd, &ev, sizeof ev);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            break;
        if (n != sizeof ev || (ev.type == EV_SYN && ev.code == SYN_DROPPED)) {
            verdict = -1;
            break;
        }
        if (ev.type != EV_KEY)
            continue;
        long time = ev.time.tv_sec * 1000L + ev.time.tv_usec / 1000;
        long seen = now_ms();
        if (time < opened + 1000 || time > seen || seen - time > 500) {
            verdict = -1;
            break;
        }
        verdict = wcn_key(&keys, time, ev.code, ev.value);
    }
    if (verdict) {
        if (verdict > 0 && !wcn_keys_clear(fd))
            verdict = -1;
        close(fd);
        fd = -1;
    }
    return verdict;
}
