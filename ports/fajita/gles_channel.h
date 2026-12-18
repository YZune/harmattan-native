/* File descriptors are supplied solely by PID 1, before the children exec.
 * Pass ownership of the mapping in one direction at a time. */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#include "gles_wire.h"
#include <sys/uio.h>

static struct gl_channel *channel;
/* The compositor and worker keep the original fd 0 convention. App
 * adapters set this to the accepted broker socket. */
static int gl_xfer_fd;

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

/* A prefix of an oversized packet must never acknowledge a batch. */
static int channel_read(int fd, unsigned *value, int timeout) {
    struct pollfd wait = { .fd = fd, .events = POLLIN };
    int rc;
    do {
        rc = poll(&wait, 1, timeout);
    } while (rc < 0 && errno == EINTR);
    if (rc != 1 || !(wait.revents & POLLIN))
        return 0;
    struct iovec iov = { .iov_base = value, .iov_len = sizeof(*value) };
    struct msghdr msg = { .msg_iov = &iov, .msg_iovlen = 1 };
    return recvmsg(fd, &msg, 0) == (ssize_t)sizeof(*value) &&
           !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC));
}

static inline int channel_write(unsigned value) {
    return send(gl_xfer_fd, &value, sizeof(value), MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t)sizeof(value);
}
