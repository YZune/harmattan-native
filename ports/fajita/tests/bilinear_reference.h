// SPDX-License-Identifier: GPL-2.0-or-later
/* Original 1x CPU scaler. Keep this test oracle independent of Rust and
 * scale.comp so a rounding or sampling change cannot update both sides. */
#ifndef FAJITA_BILINEAR_REFERENCE_H
#define FAJITA_BILINEAR_REFERENCE_H
#include "../touch.h"
#include <string.h>

struct filter_taps {
    int first, last;
    unsigned weight;
};

static inline struct filter_taps sample_axis(int p, int count, int span) {
    int fixed = ((2*p+1)*count*128 + span/2)/span - 128;
    if (fixed <= 0)
        return (struct filter_taps){0, 0, 0};
    if (fixed >= (count-1)*256)
        return (struct filter_taps){count-1, count-1, 0};
    return (struct filter_taps){fixed/256, fixed/256+1, fixed%256};
}

static inline unsigned filtered_rgb(const unsigned char *src, int pitch, struct filter_taps x, struct filter_taps y) {
    const unsigned char *top = src + y.first*pitch, *bottom = src + y.last*pitch;
    unsigned pixel = 0xff000000u;
    for (int c = 0; c < 3; ++c) {
        int i = x.first*4+c, j = x.last*4+c;
        unsigned a = top[i]*(256-x.weight) + top[j]*x.weight;
        unsigned b = bottom[i]*(256-x.weight) + bottom[j]*x.weight;
        pixel |= ((a*(256-y.weight) + b*y.weight + 32768) >> 16) << (8*c);
    }
    return pixel;
}

static inline void reference_bilinear(unsigned char *dst, int stride, const unsigned char *src, int pitch) {
    struct filter_taps columns[W];
    for (int x = 0; x < W; ++x)
        columns[x] = sample_axis(x, WIDTH, W);
    for (int y = 0; y < VIEW; ++y) {
        struct filter_taps rows = sample_axis(y, HEIGHT, VIEW);
        unsigned char *out = dst + (TOP+y)*stride;
        for (int x = 0; x < W; ++x) {
            unsigned pixel = filtered_rgb(src, pitch, columns[x], rows);
            memcpy(out+4*x, &pixel, sizeof pixel);
        }
    }
}
#endif
