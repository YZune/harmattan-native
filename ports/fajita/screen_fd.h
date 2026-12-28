// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_SCREEN_FD_H
#define FAJITA_SCREEN_FD_H
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/uio.h>
#include "../../adapters/graphics/fd_rights.h"
#include "../../adapters/graphics/screen_wire.h"

static inline int screen_endpoint(const char *key) {
    const char *name = getenv(key);
    int fd = name ? atoi(name) : -1;
    unsetenv(key);
    return fd >= 3 && !fcntl(fd, F_SETFD, FD_CLOEXEC) ? fd : -1;
}

/* DMA_BUF_IOCTL_SYNC was added after the PR1.3 SDK. Keep the Linux UAPI
 * identical on both ABIs, including the size encoded in the ioctl. */
static inline int screen_sync(int fd, int end, int writable) {
    uint64_t flags = (writable ? 3 : 1) | (end ? 4 : 0);
    int result;
    do {
        result = ioctl(fd, _IOW('b', 0, uint64_t), &flags);
    } while (result < 0 && (errno == EINTR || errno == EAGAIN));
    return !result;
}

static inline int screen_send(int fd, const void *packet, size_t bytes) {
    ssize_t n;
    do {
        n = send(fd, packet, bytes, MSG_NOSIGNAL | MSG_DONTWAIT);
    } while (n < 0 && errno == EINTR);
    return n == (ssize_t)bytes;
}

static inline ssize_t screen_recv(int fd, void *packet, size_t bytes, int flags) {
    ssize_t n;
    do {
        n = recv(fd, packet, bytes, flags | MSG_DONTWAIT);
    } while (n < 0 && errno == EINTR);
    return n;
}

static inline int screen_send_fd(int socket_fd, const struct screen_record *record, int fd) {
    struct iovec io = {(void *)record, sizeof *record};
    union { struct cmsghdr align; char data[CMSG_SPACE(sizeof(int))]; } control = {0};
    struct msghdr msg = {.msg_iov = &io, .msg_iovlen = 1,
                         .msg_control = control.data, .msg_controllen = sizeof control.data};
    struct cmsghdr *h = CMSG_FIRSTHDR(&msg);
    h->cmsg_level = SOL_SOCKET;
    h->cmsg_type = SCM_RIGHTS;
    h->cmsg_len = CMSG_LEN(sizeof fd);
    memcpy(CMSG_DATA(h), &fd, sizeof fd);
    ssize_t n;
    do {
        n = sendmsg(socket_fd, &msg, MSG_NOSIGNAL | MSG_DONTWAIT);
    } while (n < 0 && errno == EINTR);
    return n == sizeof *record;
}

static inline int screen_receive_fd(int socket_fd, struct screen_ticket ticket, struct screen_record *record) {
    struct iovec io = {record, sizeof *record};
    union { struct cmsghdr align; char data[CMSG_SPACE(4 * sizeof(int))]; } control = {0};
    struct msghdr msg = {.msg_iov = &io, .msg_iovlen = 1,
                         .msg_control = control.data, .msg_controllen = sizeof control.data};
    ssize_t n;
    do {
        n = recvmsg(socket_fd, &msg, MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
    } while (n < 0 && errno == EINTR);
    if (n < 0)
        return -1;
    return take_ram(&msg, n == sizeof *record && !memcmp(&ticket, &record->ticket, sizeof ticket));
}
#endif
