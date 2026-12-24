/* Helpers for the local 480x854 desktop. Bounds are half-open scanlines.
 * Preserve the panel's original letterboxing and any framebuffer padding. */
#ifndef FAJITA_PRESENTATION_H
#define FAJITA_PRESENTATION_H
#include <string.h>
#include <stdint.h>
#include "touch.h"

struct rows {
    int begin, end;
};

/* musl's bytewise memcmp can dominate a mostly static frame. Reduce wide
 * XORs instead. memcpy handles unaligned X rows without aliasing casts. */
static inline int same_pixels(const unsigned char *a, const unsigned char *b, int bytes) {
    uint64_t different = 0;
    int x = 0;
    for (; x <= bytes - (int)sizeof(uint64_t); x += sizeof(uint64_t)) {
        uint64_t u, v;
        memcpy(&u, a + x, sizeof u);
        memcpy(&v, b + x, sizeof v);
        different |= u ^ v;
    }
    return !different && !memcmp(a + x, b + x, bytes - x);
}

#ifdef WITH_HARDWARE
/* Push constants for the scanout scaler and Home's thumbnail filter. */
struct dimensions {
    uint32_t pitch, crop, origin;
};
enum { SURFACE_BYTES = WIDTH * HEIGHT * 4 };

/* Rust remembers exactly one change for the inactive page. Only the
 * producer touches missed, including the reset after a lost GPU job. */
_Static_assert(sizeof(struct rows) == 8 && _Alignof(struct rows) == 4, "Rust damage layout");
struct rows page_rows(struct rows *missed, struct rows change);

/* Cached X pixels only. The shadow is packed. A zero input pitch
 * repeats one dark scanline. No pointer survives the call. */
struct rows packed_damage(const unsigned char *previous, const unsigned char *image, int repaint);
struct rows update_rows(unsigned char *previous, const unsigned char *image, int pitch, int repaint);
struct rows include_ink(struct rows damage, struct rows ink);
struct rows row_groups(struct rows range);
int row_boundary(int y);

long direct_deadline(long *phase, long now, long sampled_us, long last_flip_us, unsigned depth);

/* Keep the fallback policy here. With two occupied slots,
 * Home allows a 4 ms lead, other drags 8 ms. Only Home advances a
 * single-slot read, leaving 16 ms for wakeup, X damage, GPU and KMS. */
long scanout_deadline(long *phase, long now, long last_flip_us, unsigned pending,
                      int full_lead_ms, int single_lead_ms);

static inline long frame_deadline(long *phase, long now, long last_flip_us, unsigned pending, int home_drag) {
    return scanout_deadline(phase, now, last_flip_us, pending, home_drag ? 4 : 8,
                            home_drag ? 16 : 0);
}
#endif /* WITH_HARDWARE */
#endif /* FAJITA_PRESENTATION_H */
