/* SPDX-License-Identifier: GPL-2.0-only */
/* HMAC-SHA256 for the companion wire protocol through GLib's user-space GHmac. */
#ifndef FAJITA_COMPANION_AUTH_H
#define FAJITA_COMPANION_AUTH_H
#include <glib.h>
#include <stddef.h>
#include <stdint.h>

struct share_packet {
    char magic[4];
    unsigned char nonce[16];
    uint32_t seq, op, arg, size;
};
_Static_assert(sizeof(struct share_packet) == 36, "wire header");

/* GLib's GHmac object with the key can be copied before each update. The
 * original is never updated, so both protocol threads can hash concurrently
 * from independent copies without sharing mutable HMAC state. */
static int share_mac(const GHmac *keyed, const struct share_packet *head,
                     const unsigned char *data, unsigned char tag[32]) {
    if (!keyed || !head || !tag || (head->size && !data))
        return 0;
    GHmac *mac = g_hmac_copy(keyed);
    if (!mac)
        return 0;
    g_hmac_update(mac, (const guchar *)head, (gssize)sizeof *head);
    if (head->size)
        g_hmac_update(mac, (const guchar *)data, (gssize)head->size);
    gsize length = 32;
    g_hmac_get_digest(mac, tag, &length);
    g_hmac_unref(mac);
    return length == 32;
}

/* Compare all 32 tag bytes without short-circuiting. */
static int share_tag_equal(const unsigned char left[32], const unsigned char right[32]) {
    unsigned diff = 0;
    for (unsigned i = 0; i < 32; ++i)
        diff |= left[i] ^ right[i];
    return diff == 0;
}

#endif
