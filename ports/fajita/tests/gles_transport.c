// SPDX-License-Identifier: GPL-2.0-or-later
/* Real SCM_RIGHTS, file mapping and acknowledgment records. No GPU needed. */
#define _GNU_SOURCE
#include <assert.h>
#include "../../../adapters/graphics/gles_connection.h"

static int pair[2], ram;
static unsigned closed_socket, unmapped, mapped, bytes_sent;

static int owned_socket(void) { return pair[0]; }
static int no_socket(void) { return -1; }
static int no_ram(int fd) { assert(fd == pair[0]); return -1; }
static int borrowed_ram(int fd) { assert(fd == 0); return dup(ram); }
static int release(int fd) {
    if (fd == pair[0])
        ++closed_socket;
    assert(fd >= 3);
    return close(fd);
}
static struct gl_channel *map(int fd, size_t n) {
    assert(n == sizeof(struct gl_channel));
    ++mapped;
    return map_ram(fd, n);
}
static void unmap(struct gl_channel *p, size_t n) {
    assert(n == sizeof *p);
    ++unmapped;
    client_unmap(p, n);
}

static void sockets(void) {
#ifdef __linux__
    int kind = SOCK_SEQPACKET;
#else
    int kind = SOCK_DGRAM;
#endif
    assert(!socketpair(AF_UNIX, kind, 0, pair));
}

static void offer(int marker, unsigned size, unsigned count) {
    assert(size <= 2 && count <= 4);
    unsigned char bytes[2] = {marker, 0};
    struct iovec iov = { .iov_base = bytes, .iov_len = size };
    union { struct cmsghdr align; char data[CMSG_SPACE(4 * sizeof(int))]; } c = {0};
    struct msghdr m = { .msg_iov = &iov, .msg_iovlen = 1 };
    if (count) {
        m.msg_control = c.data;
        m.msg_controllen = CMSG_SPACE(count * sizeof(int));
        struct cmsghdr *h = CMSG_FIRSTHDR(&m);
        h->cmsg_level = SOL_SOCKET;
        h->cmsg_type = SCM_RIGHTS;
        h->cmsg_len = CMSG_LEN(count * sizeof(int));
        for (unsigned i = 0; i < count; ++i)
            memcpy(CMSG_DATA(h) + i * sizeof(int), &ram, sizeof ram);
    }
    assert(sendmsg(pair[1], &m, 0) == (ssize_t)size);
}

static void rejected(int marker, unsigned size, unsigned count) {
    sockets();
    offer(marker, size, count);
    /* Reserve and release the next four numbers before recvmsg installs fds. */
    int slots[4];
    for (unsigned i = 0; i < 4; ++i)
        assert((slots[i] = dup(ram)) >= 0);
    for (unsigned i = 0; i < 4; ++i)
        close(slots[i]);
    assert(receive_ram(pair[0]) < 0);
    for (unsigned i = 0; i < 4; ++i)
        assert(fcntl(slots[i], F_GETFD) < 0 && errno == EBADF);
    close(pair[0]);
    close(pair[1]);
}

static void truncated(void) {
    union { struct cmsghdr align; char data[CMSG_SPACE(2 * sizeof(int))]; } c = {0};
    struct msghdr m = { .msg_control = c.data, .msg_controllen = sizeof c.data,
                        .msg_flags = MSG_CTRUNC };
    struct cmsghdr *h = CMSG_FIRSTHDR(&m);
    h->cmsg_level = SOL_SOCKET;
    h->cmsg_type = SCM_RIGHTS;
    h->cmsg_len = CMSG_LEN(4 * sizeof(int));
    int fds[] = {dup(ram), dup(ram)};
    assert(fds[0] >= 0 && fds[1] >= 0);
    memcpy(CMSG_DATA(h), fds, sizeof fds);
    assert(take_ram(&m, 1) < 0);
    for (unsigned i = 0; i < 2; ++i)
        assert(fcntl(fds[i], F_GETFD) < 0 && errno == EBADF);
}

static void exchange(void) {
    sockets();
    char handle[32];
    int fd = dup(ram);
    assert(fd >= 3);
    snprintf(handle, sizeof handle, "%d", fd);
    assert(!setenv("FAJITA_GLES_RAM", handle, 1));
    assert(client_io.acquire(pair[0]) == fd && reply_wait_ms == -1);
    assert(!getenv("FAJITA_GLES_RAM"));
    assert(channel_send(pair[1], 200));
    assert(client_io.exchange(pair[0], 100) == 200);
    unsigned packet;
    assert(channel_read(pair[1], &packet, 100) && packet == 100);
    close(fd);
    close(pair[0]);
    close(pair[1]);
}

static void lifecycle(void) {
    struct fgl_io io = client_io;
    io.socket = no_socket;
    io.acquire = no_ram;
    io.map = map;
    io.close = release;
    io.unmap = unmap;
    struct fgl_transport t = {0};
    assert(!fgl_open(&t, &io) && !closed_socket && !mapped);
    sockets();
    io.socket = owned_socket;
    assert(!fgl_open(&t, &io) && !t.mapping && closed_socket == 1 && !mapped);
    assert(fcntl(pair[0], F_GETFD) < 0 && errno == EBADF);
    close(pair[1]);

    sockets();
    io.acquire = receive_ram;
    assert(!ftruncate(ram, sizeof(struct gl_channel) - 1));
    offer(1, 1, 1);
    int slot = dup(ram);
    assert(slot >= 0 && !close(slot));
    assert(!fgl_open(&t, &io) && !t.mapping && closed_socket == 2 && mapped == 1);
    assert(fcntl(slot, F_GETFD) < 0 && errno == EBADF);
    close(pair[1]);

    assert(!ftruncate(ram, sizeof(struct gl_channel)));
    for (unsigned i = 0; i < 4; ++i) {
        sockets();
        offer(1, 1, 1);
        assert(fgl_open(&t, &io) && fgl_open(&t, &io));
        assert(t.mapping && t.segment == -1 && mapped == i + 2);
        assert(fcntl(slot, F_GETFD) < 0 && errno == EBADF);
        if (i == 0) {
            assert(fgl_start(&t, &io, 0) == -1 && !t.mapping);
        } else {
            assert(fgl_start(&t, &io, 8) == 7);
            struct fgl_targets targets = {7, 8, 9};
            assert(!fgl_reserve(&t, &io, 1, targets, 1));
            assert(fgl_reserve(&t, &io, 1, targets, 0) == 52);
            uint32_t result = 0;
            t.mapping->result = 17;
            assert(channel_send(pair[1], i == 2 ? 99 : 100));
            assert(fgl_submit(&t, &io, 0, &result) == (i != 2));
            assert(result == (i == 2 ? 0 : 17));
            assert(channel_read(pair[1], &bytes_sent, 100) && bytes_sent == 100);
            assert(t.mapping->context == 7 && t.mapping->draw == 8 && t.mapping->read == 9);
        }
        fgl_close(&t, &io);
        fgl_close(&t, &io);
        assert(!t.mapping && !t.batch.used && !t.batch.owner);
        assert(closed_socket == i + 3 && unmapped == i + 1);
        assert(fcntl(pair[0], F_GETFD) < 0 && errno == EBADF);
        close(pair[1]);
    }

    /* The compositor retains its inherited socket across display resets. */
    io.socket = NULL;
    io.acquire = borrowed_ram;
    pair[0] = -1;
    assert(fgl_open(&t, &io));
    fgl_close(&t, &io);
    assert(closed_socket == 6 && unmapped == 5);
}

int main(void) {
    FILE *f = tmpfile();
    assert(f && (ram = fileno(f)) >= 3);
    rejected(0, 1, 1);
    rejected(1, 2, 1);
    rejected(1, 1, 0);
    rejected(1, 1, 2);
    rejected(1, 1, 4);
    truncated();
    lifecycle();
    exchange();
    assert(app_hub_peer_ok(1000, 1000, 0));
    assert(app_hub_peer_ok(1000, 1000, 2));
    assert(app_hub_peer_ok(1000, 1000, 42));
    assert(!app_hub_peer_ok(1000, 1000, 1));
    assert(!app_hub_peer_ok(1000, 1000, -1));
    assert(!app_hub_peer_ok(0, 1000, 0));
    assert(!app_hub_peer_ok(0, 1000, 42));
    fclose(f);
    return 0;
}
