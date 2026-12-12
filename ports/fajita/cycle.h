/* Diagnostic only. No signals, direct X close messages or process launches.
 * Distinguish an application that quit from one hidden behind Home. */
static int first_pid;

static int calculator_pid(void) {
    int lock = open("/tmp/calc.lock", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (lock < 0)
        return 0;
    char value[32] = {0};
    ssize_t bytes = read(lock, value, sizeof value - 1);
    close(lock);
    if (bytes < 1 || bytes > 8)
        return 0;
    char *end;
    long pid = strtol(value, &end, 10);
    if (pid < 2 || pid > 4194304 || end != value + bytes - 1 || *end != '\n')
        return 0;
    char file[48], actual[128] = {0};
    snprintf(file, sizeof file, "/proc/%ld/exe", pid);
    if (readlink(file, actual, sizeof actual - 1) < 0 || strcmp(actual, "/usr/bin/calc"))
        return 0;
    return (int)pid;
}

static int calculator_gone(int pid) {
    char file[48], buf[2];
    snprintf(file, sizeof file, "/proc/%d/exe", pid);
    return readlink(file, buf, sizeof buf) < 0 && errno == ENOENT;
}

static int drop_calculator(void) {
    if (front != CALC || !can_leave() || finger.state != IDLE)
        return 0;
    int prior = dismissals;
    pointer(540, TOP + 4, 1);
    for (int i = 1; i <= 10; ++i) {
        pointer(540, TOP + 4 + 112 * i, 1);
        usleep(21000);
        if (!present())
            return 0;
        if (i == 6 && !snapshot("dropping"))
            return 0;
    }
    pointer(540, TOP + 1124, 0);
    return dismissals == prior + 1 && finger.state == IDLE && !sliding;
}
