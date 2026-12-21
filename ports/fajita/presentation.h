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

/* Merge nonempty 1x damage and a visible Qt glyph band in panel rows. */
static inline struct rows include_ink(struct rows damage, struct rows ink) {
    return (struct rows){damage.begin < ink.begin ? damage.begin : ink.begin,
                         damage.end > ink.end ? damage.end : ink.end};
}

/* scale.comp has eight output rows per workgroup. An empty range must
 * remain empty, even when its first row is not a multiple of eight. */
static inline struct rows row_groups(struct rows range) {
    return range.begin < range.end ? (struct rows){range.begin / 8, (range.end + 7) / 8} :
                                    (struct rows){0, 0};
}

/* First physical row sampling source row y or higher. Use the very same
 * pixel centres as the shader, including at non-integral scale factors. */
static int row_boundary(int y) {
    int lo = TOP, hi = TOP + VIEW;
    while (lo < hi) {
        int mid = (lo + hi) / 2;
        if (ui_y(mid) < y)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo;
}

/* Compare normal cached X memory. Reading the display or a mapped Vulkan
 * buffer here would lose most of the benefit of limiting framebuffer I/O. */
static struct rows update_rows(unsigned char *previous, const unsigned char *image, int pitch,
                               int repaint) {
    const int bytes = WIDTH * 4;
    int first = 0, end = HEIGHT;
    if (!repaint) {
        while (first < end && same_pixels(previous + first * bytes, image + first * pitch, bytes))
            ++first;
        if (first == end)
            return (struct rows){0, 0};
        while (same_pixels(previous + (end - 1) * bytes, image + (end - 1) * pitch, bytes))
            --end;
    }
    if (pitch == bytes)
        memcpy(previous + first * bytes, image + first * bytes, (end - first) * bytes);
    else
        for (int i = first; i < end; ++i)
            memcpy(previous + i * bytes, image + i * pitch, bytes);
    return repaint ? (struct rows){0, H} :
                     (struct rows){row_boundary(first), row_boundary(end)};
}

/* Keep the fractional milliseconds across frames. Do not run a burst of
 * late frames after an idle interval, a slow render or a debug capture. */
static long frame_deadline(long *phase, long now, long last_flip_us, unsigned pending, int home_drag) {
    if (!*phase || now * 60 > *phase + 4 * 60)
        *phase = now * 60;
    *phase += 1000;
    /* A missed flip can leave the reader a refresh ahead. With both
     * slots full, aim just before the newer page completes. Home can
     * wait longer because it also corrects late reads below. Phase
     * units are sixtieths of a millisecond. */
    if (pending == 2 && last_flip_us > 0) {
        long lead = home_drag ? 4 : 8;
        long delay = last_flip_us * 60 / 1000 + 2 * 1000 - lead * 60 - *phase;
        if (delay > 0)
            *phase += delay < 4 * 60 ? delay : 4 * 60;
    } else if (home_drag && pending == 1 && last_flip_us > 0 &&
               last_flip_us <= now * 1000 && now * 1000 - last_flip_us < 16667) {
        /* The next read feeds the second flip after last_flip_us. Allow
         * 16 ms for wakeup, X damage, GPU and KMS. Advance by at most
         * 2 ms and never pull the poll inside the next 15 ms. */
        long target = last_flip_us * 60 / 1000 + 2 * 1000 - 16 * 60;
        long advance = *phase - target;
        long available = *phase - (now + 15) * 60;
        if (advance > available)
            advance = available;
        if (advance > 0)
            *phase -= advance < 2 * 60 ? advance : 2 * 60;
    }
    return (*phase + 59) / 60;
}
#endif /* WITH_HARDWARE */
#endif /* FAJITA_PRESENTATION_H */
