// SPDX-License-Identifier: GPL-2.0-or-later
/* Both the full Rust page and the isolated grid/slider samples must match
 * the original CPU implementation. Include invisible bytes in the check. */
#include <assert.h>
#include <stdio.h>
#include "../bilinear.h"
#include "bilinear_reference.h"

static void compare(int pitch, int stride, int offset) {
    const size_t source_size = pitch ? (HEIGHT-1)*pitch + WIDTH*4 : WIDTH*4;
    const size_t panel_size = H*stride + offset + 8;
    unsigned char *source = malloc(source_size + offset);
    unsigned char *expected = malloc(panel_size), *actual = malloc(panel_size);
    assert(source && expected && actual);
    unsigned char *pixels = source + offset;
    uint32_t rng = 123456;
    for (size_t n = 0; n < source_size; ++n) {
        rng = 1664525u*rng + 1013904223u;
        pixels[n] = rng >> 24;
    }
    memset(expected, 0xa5, panel_size);
    memset(actual, 0xa5, panel_size);
    reference_bilinear(expected + offset, stride, pixels, pitch);
    scale_bilinear(actual + offset, stride, pixels, pitch);
    assert(!memcmp(expected, actual, panel_size));

    for (int y = TOP; y < TOP + VIEW; ++y) {
        for (int x = 0; x < W; ++x) {
            uint32_t want;
            memcpy(&want, expected + offset + y*stride + x*4, sizeof want);
            uint32_t got = bilinear_pixel(pixels, pitch, x, y);
            if (got != want) {
                fprintf(stderr, "sample (%d,%d) got %08x expected %08x\n", x, y, got, want);
                abort();
            }
        }
    }
    free(actual);
    free(expected);
    free(source);
}

int main(void) {
    unsigned char sentinel = 0x56;
    scale_bilinear(NULL, W*4, &sentinel, WIDTH*4);
    scale_bilinear(&sentinel, W*4, NULL, WIDTH*4);
    scale_bilinear(&sentinel, W*4-1, &sentinel, WIDTH*4);
    scale_bilinear(&sentinel, W*4, &sentinel, WIDTH*4-1);
    assert(sentinel == 0x56);
    assert(!bilinear_pixel(NULL, WIDTH*4, 0, TOP));
    assert(!bilinear_pixel(&sentinel, -1, 0, TOP));
    assert(!bilinear_pixel(&sentinel, WIDTH*4-1, 0, TOP));
    assert(!bilinear_pixel(&sentinel, WIDTH*4, -1, TOP));
    assert(!bilinear_pixel(&sentinel, WIDTH*4, W, TOP));
    assert(!bilinear_pixel(&sentinel, WIDTH*4, 0, TOP-1));
    assert(!bilinear_pixel(&sentinel, WIDTH*4, 0, TOP+VIEW));
    compare(WIDTH*4, W*4, 0);
    compare(WIDTH*4 + 3, 4352, 1);
    compare(WIDTH*4 + 64, 4609, 3);
    compare(0, 4352, 1);
    return 0;
}
