// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_IO_H
#define FAJITA_GLES_IO_H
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

static inline int channel_send(int fd, unsigned value) {
    return send(fd, &value, sizeof(value), MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t)sizeof(value);
}
#endif
