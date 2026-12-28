/* The ARM64 worker inherits a sealed mapping and socket 0 from PID 1. */
#include "gles_io.h"

static struct gl_channel *channel;

static int channel_fd(const char *name) {
    const char *p = getenv(name);
    int fd = p ? atoi(p) : -1;
    unsetenv(name);
    if (fd < 3 || fcntl(fd, F_SETFD, FD_CLOEXEC))
        return -1;
    return fd;
}

static inline int channel_open(void) {
    struct stat st;
    int fd = channel_fd("FAJITA_GLES_RAM");
    if (getuid() != 1000 || fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) ||
        st.st_size != (off_t)sizeof(*channel))
        return 0;
    void *p = mmap(NULL, sizeof(*channel), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED)
        return 0;
    channel = p;
    return 1;
}

static inline int channel_write(unsigned value) {
    return channel_send(0, value);
}
