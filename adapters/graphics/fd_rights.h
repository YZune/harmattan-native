// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_FD_RIGHTS_H
#define FAJITA_FD_RIGHTS_H
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

/* Accept exactly one fd. recvmsg can install descriptors even when
 * the record is truncated or the payload is wrong. */
static inline int take_ram(struct msghdr *msg, int ok) {
    int fd = -1;
    if (msg->msg_flags & (MSG_TRUNC | MSG_CTRUNC))
        ok = 0;
    /* musl's CMSG_NXTHDR compares size_t with a pointer difference. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wsign-compare"
    for (struct cmsghdr *h = CMSG_FIRSTHDR(msg); h; h = CMSG_NXTHDR(msg, h)) {
#pragma GCC diagnostic pop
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

#endif
