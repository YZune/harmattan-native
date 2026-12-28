/* Fixed-size messages and snapshot ownership across the 32/64-bit boundary. */
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#include <assert.h>
#include <stdio.h>
#include "../../../adapters/graphics/card_wire.h"

static void remove_segment(int id) {
    if (shmctl(id, IPC_RMID, NULL)) {
        perror("card_wire IPC_RMID");
        exit(EXIT_FAILURE);
    }
}

static void check_segment(size_t size, int mode, int expected) {
    int id = shmget(IPC_PRIVATE, size, IPC_CREAT | mode);
    if (id < 0) {
        perror("card_wire shmget");
        exit(EXIT_FAILURE);
    }
    unsigned char *local = shmat(id, NULL, 0);
    if (local == (void *)-1) {
        /* Hosts can allow creation but deny attachment. Do not exhaust the
         * shared memory quota on subsequent test runs. */
        perror("card_wire shmat");
        remove_segment(id);
        exit(EXIT_FAILURE);
    }
    local[size - 1] = 27;
#ifdef __linux__
    /* The Linux host marks its X segment for deletion on last detach. */
    remove_segment(id);
#endif
    const unsigned char *pixels = card_pixels(id);
#ifndef __linux__
    /* Mark the segment before any assertion can terminate this test. */
    remove_segment(id);
#endif
    assert(!!pixels == expected);
    if (pixels) {
        assert(pixels[size - 1] == 27);
        assert(!shmdt(pixels));
    }
    assert(!shmdt(local));
    assert(!card_pixels(id));
}

int main(void) {
    assert(sizeof(struct card_request) == 12 && sizeof(struct card_snapshot) == 8);
    int pair[2];
    /* Exercise record boundaries on hosts without local SOCK_SEQPACKET. */
    assert(!socketpair(AF_UNIX, SOCK_DGRAM, 0, pair));
    struct card_snapshot a = {1, 37}, b = {2, 38};
    uint32_t long_reply[] = {2, 39, 40};
    int32_t id;
    assert(send(pair[0], &a, sizeof a, 0) == sizeof a);
    assert(send(pair[0], &b, sizeof b, 0) == sizeof b);
    assert(!card_part(pair[1], 2, &id, sizeof id));
    assert(card_part(pair[1], 2, &id, sizeof id) == 1 && id == 38);
    assert(send(pair[0], &b, sizeof b.ticket, 0) == sizeof b.ticket);
    assert(card_part(pair[1], 2, &id, sizeof id) == -1);
    assert(send(pair[0], long_reply, sizeof long_reply, 0) == sizeof long_reply);
    assert(card_part(pair[1], 2, &id, sizeof id) == -1);
    assert(card_part(pair[1], 2, &id, sizeof id) == -1);
    close(pair[0]);
    close(pair[1]);
    assert(!card_pixels(-1));
    check_segment(480 * 854 * 4, 0600, 1);
    check_segment(480 * 854 * 4, 0640, 0);
    check_segment(4096, 0600, 0);
    return 0;
}
