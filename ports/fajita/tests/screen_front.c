// SPDX-License-Identifier: GPL-2.0-or-later
/* Run the real GBM adapter with a local descriptor channel. Simulate the
 * allocator, native readback and Xorg receipts, including reordered input. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <unistd.h>
#ifndef MSG_CMSG_CLOEXEC
#define MSG_CMSG_CLOEXEC 0
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

struct gbm_surface { int unlocks; };
struct frame_map { int fd; };
struct gbm_bo {
    unsigned pitch, modifier, reads, unlocks;
    struct frame_map mapping;
};
static unsigned char swap_pixels[4];
static unsigned gbm_bo_get_stride(struct gbm_bo *b) { return b->pitch; }
static unsigned gbm_bo_get_modifier(struct gbm_bo *b) { return b->modifier; }
static struct frame_map *map_frame(struct gbm_bo *b, unsigned pitch) {
    return b->pitch == pitch ? &b->mapping : NULL;
}
static int read_frame(struct gbm_bo *b, unsigned pitch, unsigned char *pixels) {
    assert(!b->unlocks && b->pitch == pitch && pixels == swap_pixels);
    ++b->reads;
    return 1;
}
static void gbm_surface_release_buffer(struct gbm_surface *s, struct gbm_bo *b) {
    assert(!b->unlocks);
    ++s->unlocks;
    ++b->unlocks;
}
static ssize_t ticket_bytes(void *dst, size_t bytes, unsigned flags) {
    static unsigned count;
    assert(!flags && bytes == 8);
    memset(dst, ++count, bytes);
    return bytes;
}
#define getrandom ticket_bytes
#include "../screen_gbm.h"
#undef getrandom

static int server;

static struct screen_receipt receive(struct screen_offer offer, unsigned installed) {
    struct screen_record record;
    int fd = screen_receive_fd(server, offer.ticket, &record);
    assert(fd >= 0 && record.pitch == 3584 && lseek(fd, 0, SEEK_END) == 3584*480);
    close(fd);
    return (struct screen_receipt){offer.ticket, installed};
}

static void ack(struct screen_receipt a) {
    assert(screen_send(server, &a, sizeof a));
}

int main(void) {
    struct gbm_surface s = {0}, other = {0};
    struct screen_offer offer = {0};
    FILE *storage = tmpfile();
    assert(storage && !ftruncate(fileno(storage), 3584*480));
    struct gbm_bo first = {.pitch = 3584, .mapping = {fileno(storage)}};
    struct gbm_bo second = first, third = first;
    int pair[2];
#ifdef __linux__
    int type = SOCK_SEQPACKET;
#else
    int type = SOCK_DGRAM;
#endif
    assert(!socketpair(AF_UNIX, type, 0, pair));
    server = pair[0];
    assert(!publish_front(&s, &first, 3584, &offer));
    publish_fd = pair[1];
    first.modifier = 1;
    assert(!publish_front(&s, &first, 3584, &offer));
    first.modifier = 0;
    assert(publish_front(&s, &first, 3584, &offer));
    struct screen_receipt a = receive(offer, 1);
    assert(!collect_front(NULL));
    assert(!publish_front(&s, &second, 3584, &offer));
    ack(a);
    assert(collect_front(NULL) && !s.unlocks);
    assert(publish_front(&s, &second, 3584, &offer));
    struct screen_receipt b = receive(offer, 0);
    ack(a);
    assert(!collect_front(&s) && !s.unlocks);
    ack(b);
    assert(collect_front(&s) && s.unlocks == 1);
    assert(second.reads == 1 && second.unlocks == 1 && !first.reads && !first.unlocks);
    assert(publish_front(&other, &third, 3584, &offer));
    ack(receive(offer, 1));
    assert(collect_front(NULL) && first.unlocks == 1 && !third.unlocks);
    destroy_front(&s);
    assert(!third.unlocks);
    destroy_front(&other);
    assert(!third.reads && third.unlocks == 1);
    close(server);
    close(publish_fd);
    fclose(storage);
}
