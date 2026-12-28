// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_IO_H
#define FAJITA_GLES_IO_H
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/time.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#include "gles_wire.h"
#include <sys/uio.h>

/* Use the same five-second reply limit on the dedicated client socket
 * for its entire lifetime. A worker waits until the peer closes. */
static inline int channel_reply_timeout(int fd) {
    struct timeval limit = {.tv_sec = 5};
    return !setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
}

/* A prefix of an oversized packet must never acknowledge a batch.
 * Blocking sockets can sleep in recvmsg itself. */
static int channel_read(int fd, unsigned *value, int timeout) {
    if (timeout >= 0) {
        struct pollfd wait = { .fd = fd, .events = POLLIN };
        int rc;
        do {
            rc = poll(&wait, 1, timeout);
        } while (rc < 0 && errno == EINTR);
        if (rc != 1 || !(wait.revents & POLLIN))
            return 0;
    }
    struct iovec iov = { .iov_base = value, .iov_len = sizeof(*value) };
    struct msghdr msg = { .msg_iov = &iov, .msg_iovlen = 1 };
    ssize_t n;
    do {
        n = recvmsg(fd, &msg, 0);
    } while (n < 0 && errno == EINTR);
    return n == (ssize_t)sizeof(*value) &&
           !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC));
}

static inline int channel_send(int fd, unsigned value) {
    return send(fd, &value, sizeof(value), MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t)sizeof(value);
}
#endif
