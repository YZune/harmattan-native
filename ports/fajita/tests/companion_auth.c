/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../companion_auth.h"

static void print_hex(const unsigned char tag[32]) {
    for (unsigned i = 0; i < 32; ++i)
        printf("%02x", tag[i]);
    putchar('\n');
}

static void packet(struct share_packet *head, const char magic[4],
                   const unsigned char nonce[16], uint32_t seq, uint32_t op,
                   uint32_t arg, uint32_t size) {
    memset(head, 0, sizeof *head);
    memcpy(head->magic, magic, 4);
    memcpy(head->nonce, nonce, 16);
    head->seq = seq;
    head->op = op;
    head->arg = arg;
    head->size = size;
}

int main(void) {
    const unsigned char key[32] = {
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
        16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31,
    };
    const unsigned char nonce[16] = {
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
    };
    const unsigned char touch[8] = {2, 0, 0x2c, 0x01, 0x37, 0x04, 0x23, 0x09};
    static unsigned char payload[100003];
    for (size_t i = 0; i < sizeof payload; ++i)
        payload[i] = (unsigned char)(i * 37 + 11);
    GHmac *keyed = g_hmac_new(G_CHECKSUM_SHA256, key, sizeof key);
    assert(keyed);
    unsigned char tag[32], bad[32];
    struct share_packet head;

    packet(&head, "HC01", nonce, 1, 11, 0, 0);
    assert(share_mac(keyed, &head, NULL, tag));
    print_hex(tag);
    assert(share_tag_equal(tag, tag));
    for (unsigned i = 0; i < 32; ++i) {
        memcpy(bad, tag, sizeof bad);
        bad[i] ^= 1;
        assert(!share_tag_equal(tag, bad));
    }

    packet(&head, "HT01", nonce, 1, 2, 2, sizeof touch);
    assert(share_mac(keyed, &head, touch, tag));
    print_hex(tag);
    assert(share_tag_equal(tag, tag));

    packet(&head, "HA01", nonce, 1, 0, 0, 0);
    assert(share_mac(keyed, &head, NULL, tag));
    print_hex(tag);
    assert(!share_tag_equal(tag, (unsigned char[32]){0}));

    packet(&head, "HC01", nonce, 3, 3, 17, sizeof payload);
    assert(share_mac(keyed, &head, payload, tag));
    print_hex(tag);
    assert(share_tag_equal(tag, tag));
    for (unsigned i = 0; i < 32; ++i) {
        memcpy(bad, tag, sizeof bad);
        bad[i] ^= 0x80;
        assert(!share_tag_equal(tag, bad));
    }

    assert(!share_mac(NULL, &head, payload, tag));
    assert(!share_mac(keyed, NULL, payload, tag));
    head.size = 1;
    assert(!share_mac(keyed, &head, NULL, tag));
    g_hmac_unref(keyed);
    return 0;
}
