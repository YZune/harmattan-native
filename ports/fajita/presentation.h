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

/* The inactive page missed exactly one successful update. Redraw the union
 * from the current source, never copy from a live, write-combined mapping.
 * Remember the actual change only, so a full repaint ages out in two flips. */
static inline struct rows page_rows(struct rows *missed, struct rows change) {
    struct rows last = *missed;
    if (change.begin == change.end)
        return change;
    *missed = change;
    if (last.begin == last.end)
        return change;
    if (last.begin < change.begin)
        change.begin = last.begin;
    if (last.end > change.end)
        change.end = last.end;
    return change;
}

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
static long frame_deadline(long *phase, long now, long last_flip_us) {
    if (!*phase || now * 60 > *phase + 4 * 60)
        *phase = now * 60;
    *phase += 1000;
    /* A missed flip can leave a 60 Hz reader a refresh ahead for the
     * rest of a drag. With both slots full, aim 8 ms before the newer
     * page completes. Shift the next poll by at most 4 ms at a time.
     * Times in phase are sixtieths of a millisecond. */
    if (last_flip_us > 0) {
        long target = last_flip_us * 60 / 1000 + 2 * 1000 - 8 * 60;
        long delay = target - *phase;
        if (delay > 0)
            *phase += delay < 4 * 60 ? delay : 4 * 60;
    }
    return (*phase + 59) / 60;
}
#endif /* WITH_HARDWARE */
#endif /* FAJITA_PRESENTATION_H */
