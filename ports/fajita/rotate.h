/* N9 X pixels (854 x 480) to the logical portrait image (480 x 854).
 * A 4x4 transpose keeps reads and writes contiguous. Two columns at the
 * right of the X screen form the last two rows on the phone. */
#include <stdint.h>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

static void rotate_rows(uint32_t *restrict dst, const uint32_t *restrict src, int pitch,
                        int first, int limit) {
    enum { WIDE = 854, TALL = 480 };
    int y = first;
#ifdef __ARM_NEON
    /* Keep only a strip of X rows hot. Walking all 480 rows for each
     * four-pixel read quickly evicts the translations for the next read.
     * Each group of four iterations prefetches one line per row. */
    enum { STRIP = 32 };
    _Static_assert(TALL % STRIP == 0, "rotate whole strips");
    for (int strip = 0; strip < TALL; strip += STRIP) {
        for (y = first; y + 4 <= limit; y += 4) {
            for (int x = strip; x < strip + STRIP; x += 4) {
                const uint32_t *p = src + (TALL - 1 - x)*pitch + y;
                if (y + 16 < WIDE)
                    __builtin_prefetch(p - (y / 4 % 4)*pitch + 16, 0, 3);
                uint32x4x2_t ab = vtrnq_u32(vld1q_u32(p), vld1q_u32(p - pitch));
                uint32x4x2_t cd = vtrnq_u32(vld1q_u32(p - 2*pitch), vld1q_u32(p - 3*pitch));
                uint32_t *q = dst + y*TALL + x;
                if (x + 16 < TALL)
                    __builtin_prefetch(q + (x / 4 % 4)*TALL + 16, 1, 3);
                vst1q_u32(q, vcombine_u32(vget_low_u32(ab.val[0]), vget_low_u32(cd.val[0])));
                vst1q_u32(q + TALL, vcombine_u32(vget_low_u32(ab.val[1]), vget_low_u32(cd.val[1])));
                vst1q_u32(q + 2*TALL, vcombine_u32(vget_high_u32(ab.val[0]), vget_high_u32(cd.val[0])));
                vst1q_u32(q + 3*TALL, vcombine_u32(vget_high_u32(ab.val[1]), vget_high_u32(cd.val[1])));
            }
        }
    }
#endif
    for (; y < limit; y++)
        for (int x = 0; x < TALL; x++)
            dst[y*TALL + x] = src[(TALL - 1 - x)*pitch + y];
}

static void rotate_pitch(uint32_t *restrict dst, const uint32_t *restrict src, int pitch) {
    rotate_rows(dst, src, pitch, 0, 854);
}

static void rotate_screen(uint32_t *restrict dst, const uint32_t *restrict src) {
    rotate_pitch(dst, src, 854);
}
