/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Stand in for the Linux socket ABI under the production Rust archive.
 * All peers and packets are synthetic. No system socket is opened. */
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

struct address {
    uint16_t family, pad;
    uint32_t node, port;
};
_Static_assert(sizeof(struct address) == 12, "sockaddr_qrtr");
extern int baseband_tick(int64_t now, uint32_t local, int permit);

static const uint8_t lookups[] = {49, 11, 3, 26, 1, 5, 9, 33};
static const uint8_t services[] = {11, 3, 33, 33};
static const uint8_t messages[] = {47, 36, 32, 33};
static const char *fault;
static unsigned sockets, listed, queries, closed;
static uint8_t service, pending;
static struct address peer;
static int error;

#ifdef LOCAL_REQUEST
static int requested;
int access(const char *path, int mode) {
    assert(!mode && !strcmp(path, "/run/cellular-request"));
    return requested ? 0 : -1;
}
#endif

int *__errno_location(void) { return &error; }

int socket(int domain, int type, int protocol) {
    assert(domain == 42 && type == (2 | 0x800 | 0x80000) && !protocol);
    assert(sockets < 5 && (!sockets || sockets == closed + 1));
    return 100 + sockets++;
}

int close(int fd) {
    assert(fd >= 100 && fd <= 104 && closed < sockets);
    if (fd == 100)
        assert(closed + 1 == sockets);
    else
        assert(fd == 101 + (int)closed);
    ++closed;
    return 0;
}

long sendto(int fd, const uint8_t *p, size_t n, int flags, const struct address *to, uint32_t len) {
    assert(!flags && len == sizeof *to && to->family == 42 && !to->pad);
    if (fd == 100) {
        assert(!service && listed < 8 && to->node == 1 && to->port == 0xfffffffe);
        uint32_t expected[5] = {10, lookups[listed], listed ? 0 : 0x201, 0, 0};
        assert(n == sizeof expected && !memcmp(p, expected, n));
        service = lookups[listed++];
        return n;
    }
    assert(listed == 8 && !pending && queries < 4 && fd == 101 + (int)queries);
    assert(to->node == 3 && to->port == 1000u + services[queries]);
    uint8_t expected[] = {0, queries + 1, 0, messages[queries], 0, 0, 0};
    assert(n == sizeof expected && !memcmp(p, expected, n));
    peer = *to;
    pending = ++queries;
    return !strcmp(fault, "short") ? n - 1 : n;
}

long recvfrom(int fd, uint8_t *p, size_t capacity, int flags, struct address *from, uint32_t *len) {
    assert(!flags && *len == sizeof *from);
    if (fd == 100 && service) {
        *from = (struct address){42, 0, 1, 0xfffffffe};
        uint32_t record[5] = {4};
        if (service != 255) {
            record[1] = service;
            record[2] = service == 49 ? 0x201 : 1;
            record[3] = 3;
            record[4] = 1000 + service;
            service = 255;
        } else
            service = 0;
        assert(capacity > sizeof record);
        memcpy(p, record, sizeof record);
        return sizeof record;
    }
    if (fd != 100) {
        assert(pending && fd == 100 + pending && capacity == 4097);
        *from = peer;
        if (!strcmp(fault, "family"))
            from->family = 0;
        if (!strcmp(fault, "address"))
            --*len;
        if (!strcmp(fault, "oversize")) {
            memset(p, 0, capacity);
            return capacity;
        }
        if (!strcmp(fault, "receive")) {
            error = 5;
            return -1;
        }
        const uint8_t reply[] = {2, pending, 0, messages[pending - 1], 0, 7, 0, 2, 4, 0, 1, 0, 52, 0};
        memcpy(p, reply, sizeof reply);
        pending = 0;
        return sizeof reply;
    }
    error = 11; /* Linux EAGAIN */
    return -1;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    fault = argv[1];
#ifdef LOCAL_REQUEST
    for (int t = 0; t < 55000; t += 500)
        assert(baseband_tick(t, 1, 1) && !sockets && !listed);
    if (!strcmp(fault, "waiting")) {
        assert(!baseband_tick(55000, 1, 0) && !sockets);
        requested = 1;
        assert(!baseband_tick(55100, 1, 1) && !sockets);
        return 0;
    }
    requested = 1;
#endif
    int ok = 1;
    for (int64_t now = 55000; ok && now < 315000; now += 100)
        ok = baseband_tick(now, 1, 1);
    assert(listed == 8);
    if (!strcmp(fault, "revoke")) {
        assert(ok && queries == 4 && sockets == 5 && closed == 4);
        assert(!baseband_tick(315000, 1, 0));
    } else
        assert(!ok && queries == 1 && sockets == 2);
    assert(!baseband_tick(315100, 1, 1) && closed == sockets);
    return 0;
}
