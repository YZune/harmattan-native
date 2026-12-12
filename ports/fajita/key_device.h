/* Match the kernel input name instead of assuming a fixed event number. */
static int key_device(const char *wanted) {
    for (int i = 0; i < 24; i++) {
        char name[96] = {0}, path[64];
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0)
            continue;
        if (ioctl(fd, EVIOCGNAME(sizeof name - 1), name) > 0 && !strcmp(name, wanted))
            return fd;
        close(fd);
    }
    return -1;
}
