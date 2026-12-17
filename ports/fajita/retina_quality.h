#include <string.h>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

/* Keep the same two-pixel guard as the original Qt patch, even at
 * clipped edges. Compare visible pixels only, ignoring row padding. */
static inline bool ink_rows(const unsigned char *before, const unsigned char *after,
                            int bytes, int height, int pitch, int &first, int &end) {
    first = 0;
    end = height;
    while (first < end && !memcmp(before+first*pitch, after+first*pitch, bytes))
        ++first;
    if (first == end)
        return false;
    while (!memcmp(before+(end-1)*pitch, after+(end-1)*pitch, bytes))
        --end;
    first = first > 2 ? first-2 : 0;
    end = end+2 < height ? end+2 : height;
    return true;
}

/* Compare the added ink with the real post-draw pixels. In particular,
 * Qt 4 can omit a large glyph at a transformed size. An unchanged patch
 * or a worse approximation than the untouched background is unsafe. */
static inline bool matches_ink(const unsigned char *before, const unsigned char *after,
                               const unsigned char *high, int width, int height, int pitch) {
    unsigned ink = 0, error = 0;
#ifdef __ARM_NEON
    uint32x4_t added = vdupq_n_u32(0), difference = vdupq_n_u32(0);
#endif
    for (int y = 0; y < height; ++y, before += pitch, after += pitch, high += width*16) {
        int i = 0;
#ifdef __ARM_NEON
        // Deinterleave eight logical pixels. Sum all four samples before
        // rounding once, exactly as in the scalar tail. Ignore alpha.
        for (; i + 32 <= width*4; i += 32) {
            uint8x8x4_t bg = vld4_u8(before+i), real = vld4_u8(after+i);
            uint8x16x4_t a = vld4q_u8(high+2*i);
            uint8x16x4_t b = vld4q_u8(high+2*i+width*8);
            for (int c = 0; c < 3; ++c) {
                uint16x8_t sum = vpadalq_u8(vpaddlq_u8(a.val[c]), b.val[c]);
                uint8x8_t mean = vrshrn_n_u16(sum, 2);
                added = vaddw_u16(added, vpaddl_u8(vabd_u8(real.val[c], bg.val[c])));
                difference = vaddw_u16(difference, vpaddl_u8(vabd_u8(real.val[c], mean)));
            }
        }
#endif
        for (; i < width*4; i += 4) {
            for (int c = 0; c < 3; ++c) {
                const unsigned char *p = high + 2*i+c;
                int sum = p[0] + p[4] + p[width*8] + p[width*8+4];
                int delta = after[i+c] - before[i+c];
                int diff = after[i+c] - (sum+2)/4;
                ink += delta < 0 ? -delta : delta;
                error += diff < 0 ? -diff : diff;
            }
        }
    }
#ifdef __ARM_NEON
    uint32x2_t lhs = vadd_u32(vget_low_u32(added), vget_high_u32(added));
    uint32x2_t rhs = vadd_u32(vget_low_u32(difference), vget_high_u32(difference));
    ink += vget_lane_u32(lhs, 0) + vget_lane_u32(lhs, 1);
    error += vget_lane_u32(rhs, 0) + vget_lane_u32(rhs, 1);
#endif
    return ink && error*4 < ink*3;
}
