// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_SCREEN_WIRE_H
#define FAJITA_SCREEN_WIRE_H
#include <stdint.h>

/* Local, native-endian X requests carry no fds. The single-use ticket
 * matches the head of one private SOCK_SEQPACKET queue. */
#define SCREEN_EXTENSION "FAJITA-SCREEN"
#define SCREEN_RENDER_FD "FAJITA_SCREEN_RENDER"
#define SCREEN_SCAN_FD "FAJITA_SCREEN_SCAN"
#define SCREEN_RASTER_FD "FAJITA_SCREEN_RASTER"
enum { SCREEN_RASTER_PITCH = 864 * 4 };
enum { SCREEN_PUBLISH = 1, SCREEN_SAMPLE = 2 };
struct screen_ticket { uint32_t low, high; };
struct screen_offer {
    struct screen_ticket ticket;
    uint32_t tag, sum;
};
enum { SWAP_COPY, SWAP_OFFER, SWAP_RECOVER };
struct screen_request {
    uint8_t opcode, action;
    uint16_t words;
    uint32_t window;
    struct screen_ticket ticket;
};
struct screen_reply {
    uint8_t type, success;
    uint16_t sequence;
    uint32_t extra, changes, declined, copies, reason, raster, reused;
};
struct screen_record {
    struct screen_ticket ticket;
    uint32_t pitch, generation;
};
struct screen_receipt {
    struct screen_ticket ticket;
    uint32_t installed;
};
_Static_assert(sizeof(struct screen_request) == 16 && sizeof(struct screen_reply) == 32 &&
               sizeof(struct screen_record) == 16 && sizeof(struct screen_receipt) == 12,
               "ARMv7 and ARM64 screen ABI");
#endif
