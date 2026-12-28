/* Private, inherited SOCK_SEQPACKET endpoints in Home and xbridge only.
 * No native pointers or ABI-sized fields cross the ARM32/ARM64 boundary.
 * A successful request returns a snapshot notice and then a filtered RGB32
 * texture, each with the same ticket. A bare ticket indicates failure. */
#ifndef FAJITA_CARD_WIRE_H
#define FAJITA_CARD_WIRE_H
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <limits.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <sys/shm.h>
#include <string.h>

enum { CARD_WIDTH = 216, CARD_HEIGHT = 368, CARD_BYTES = CARD_WIDTH * CARD_HEIGHT * 4,
       CARD_CROPPED = 1, CARD_SECOND = 2, CARD_LAYOUTS = 4 };
/* The wire texture stays in X order. The original Home transform
 * cancels the screen rotation, leaving an axis-aligned scale. */
#ifdef WITH_MCOMPOSITOR
enum { CARD_PITCH = CARD_HEIGHT, CARD_ROWS = CARD_WIDTH };
#else
enum { CARD_PITCH = CARD_WIDTH, CARD_ROWS = CARD_HEIGHT };
#endif
struct card_request {
    uint32_t ticket, pixmap, layout;
};

struct card_snapshot {
    uint32_t ticket;
    int32_t segment;
};

/* Each recvmsg consumes exactly one packet. A stale packet cannot supply a
 * segment number or pixels for the current request. */
static inline int card_part(int fd, uint32_t ticket, void *data, size_t size) {
    uint32_t received;
    struct iovec parts[] = {{&received, sizeof received}, {data, size}};
    struct msghdr reply;
    memset(&reply, 0, sizeof reply);
    reply.msg_iov = parts;
    reply.msg_iovlen = 2;
    ssize_t n = recvmsg(fd, &reply, MSG_DONTWAIT);
    if (n < (ssize_t)sizeof received)
        return -1;
    if (received != ticket)
        return 0;
    return n == (ssize_t)(sizeof ticket + size) && !(reply.msg_flags & MSG_TRUNC) ? 1 : -1;
}

/* Only the fixed-size, owner-only XShm snapshot from the renderer. */
static inline const void *card_pixels(int segment) {
    if (segment < 0)
        return NULL;
    void *data = shmat(segment, NULL, SHM_RDONLY);
    if (data == (void *)-1)
        return NULL;
    struct shmid_ds info;
    if (!shmctl(segment, IPC_STAT, &info) && info.shm_perm.uid == getuid() &&
        (info.shm_perm.mode & 0777) == 0600 && info.shm_segsz == 480 * 854 * 4)
        return data;
    shmdt(data);
    return NULL;
}

/* Device Y controls the vertical sampler's ties. In N9 orientation
 * this is the right edge in X coordinates (480 - 14 or 480 - 250). */
static inline int card_origin(unsigned layout) {
#ifdef WITH_MCOMPOSITOR
    return layout & CARD_SECOND ? 230 : 466;
#else
    return layout & CARD_SECOND ? 448 : 60;
#endif
}
static inline int card_crop(unsigned layout) { return layout & CARD_CROPPED ? 36 : 0; }

static inline int card_endpoint(void) {
    const char *value = getenv("FAJITA_CARD_FD");
    if (!value)
        return -1;
    char *end;
    long number = strtol(value, &end, 10);
    int valid = *value >= '0' && *value <= '9' && !*end && number >= 3 && number < INT_MAX;
    unsetenv("FAJITA_CARD_FD");
    if (!valid)
        return -1;
    int fd = (int)number;
    int type;
    socklen_t length = sizeof type;
    if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &length) ||
        type != SOCK_SEQPACKET || fcntl(fd, F_SETFD, FD_CLOEXEC))
        return -1;
    return fd;
}
#endif
