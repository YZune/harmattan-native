// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_CONNECTION_H
#define FAJITA_GLES_CONNECTION_H
#include "gles_io.h"
#include "gles_transport.h"

/* Accept exactly one byte and one RAM fd. recvmsg can install descriptors
 * even when the record is truncated or the marker is wrong. */
static inline int take_ram(struct msghdr *msg, int ok) {
    int fd = -1;
    if (msg->msg_flags & (MSG_TRUNC | MSG_CTRUNC))
        ok = 0;
    for (struct cmsghdr *h = CMSG_FIRSTHDR(msg); h; h = CMSG_NXTHDR(msg, h)) {
        /* A truncated record can retain its original length. Only complete
         * descriptors in the returned control bytes belong to this process. */
        size_t offset = (char *)h - (char *)msg->msg_control;
        size_t available = msg->msg_controllen - offset;
        size_t len = h->cmsg_len;
        if (len < CMSG_LEN(0) || available < CMSG_LEN(0)) {
            ok = 0;
            break;
        }
        if (len > available || len != CMSG_LEN(sizeof(int)))
            ok = 0;
        if (h->cmsg_level == SOL_SOCKET && h->cmsg_type == SCM_RIGHTS) {
            size_t bytes = (len > available ? available : len) - CMSG_LEN(0);
            for (size_t i = 0; i < bytes / sizeof(int); ++i) {
                int next;
                memcpy(&next, CMSG_DATA(h) + i * sizeof next, sizeof next);
                if (fd < 0)
                    fd = next;
                else {
                    close(next);
                    ok = 0;
                }
            }
        } else {
            ok = 0;
        }
        if (len > available)
            break;
    }
    if (!ok && fd >= 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static inline int receive_ram(int socket_fd) {
    char byte = 0;
    struct iovec iov = { .iov_base = &byte, .iov_len = 1 };
    /* Leave space to reclaim extra rights in a rejected Linux message. */
    union { struct cmsghdr align; char data[CMSG_SPACE(256 * sizeof(int))]; } control = {0};
    struct msghdr msg = { .msg_iov = &iov, .msg_iovlen = 1,
                          .msg_control = control.data, .msg_controllen = sizeof control.data };
    int flags = 0;
#ifdef MSG_CMSG_CLOEXEC
    flags = MSG_CMSG_CLOEXEC;
#endif
    ssize_t size = recvmsg(socket_fd, &msg, flags);
    if (size < 0)
        return -1;
    if (msg.msg_controllen > sizeof control.data) {
        msg.msg_controllen = sizeof control.data;
        msg.msg_flags |= MSG_CTRUNC;
    }
    return take_ram(&msg, size == 1 && byte == 1);
}

#ifdef FAJITA_APP_GL
#include <sys/un.h>
static int client_socket(void) {
    return socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
}

static int open_ram(int s) {
    struct sockaddr_un addr = { .sun_family = AF_UNIX, .sun_path = "/tmp/fajita-app-gles.sock" };
    if (connect(s, (struct sockaddr *)&addr, sizeof addr))
        return -1;
    struct ucred peer;
    socklen_t length = sizeof peer;
    if (getsockopt(s, SOL_SOCKET, SO_PEERCRED, &peer, &length) || length != sizeof peer ||
        peer.uid != getuid() || peer.pid < 2)
        return -1;
    return receive_ram(s);
}
#else
static int open_ram(int s) {
    (void)s;
    const char *value = getenv("FAJITA_GLES_RAM");
    int fd = value ? atoi(value) : -1;
    unsetenv("FAJITA_GLES_RAM");
    return fd >= 3 ? fd : -1;
}
#endif

/* One transport per adapter under GL_GUARD. Reconfigure every newly
 * acquired socket, with the original poll limit as a fallback. */
static int reply_wait_ms = 5000;

static int client_ram(int fd) {
    int ram = open_ram(fd);
    if (ram >= 0)
        reply_wait_ms = channel_reply_timeout(fd) ? -1 : 5000;
    return ram;
}

static inline struct gl_channel *map_ram(int fd, size_t bytes) {
    struct stat st;
    if (fcntl(fd, F_SETFD, FD_CLOEXEC) || fstat(fd, &st) || !S_ISREG(st.st_mode) ||
        st.st_size != (off_t)bytes)
        return NULL;
    void *p = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (p == MAP_FAILED)
        return NULL;
    if (!p)
        munmap(p, bytes);
    return p;
}

static struct gl_channel *client_map(int fd, size_t bytes) {
#ifndef FAJITA_APP_GL
    if (getuid() != 1000)
        return NULL;
#endif
    return map_ram(fd, bytes);
}

static void client_unmap(struct gl_channel *p, size_t bytes) {
    munmap(p, bytes);
}

static uint32_t client_exchange(int fd, uint32_t bytes) {
    uint32_t received;
    return channel_send(fd, bytes) && channel_read(fd, &received, reply_wait_ms) ? received : 0;
}

static const struct fgl_io client_io = {
#ifdef FAJITA_APP_GL
    .socket = client_socket,
#endif
    .acquire = client_ram, .map = client_map, .close = close,
    .unmap = client_unmap, .exchange = client_exchange,
};
#endif
