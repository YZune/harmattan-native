/* Exercise the actual C readback encoder in a private test directory. */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "../touch.h"
#define FRAME_DIR "."

static const int stride = 4352;
static unsigned char back[4352 * H];
#ifdef WITH_BILINEAR
#include "../motion_tag.h"
static unsigned char previous[WIDTH * HEIGHT * 4];
#include "../sound_probe.h"

static void filtered_slider(void) {
    for (int x = 0; x <= 16; x += 16) {
        struct sound_probe probe = {0};
        memset(previous, 0, sizeof previous);
        for (int y = 208; y < 232; ++y) {
            for (int col = 0; col < 448; ++col) {
                uint32_t color = col < 90 ? 0xcc09ba : 0x323232;
                memcpy(previous + 4*(y*WIDTH + x + col), &color, 4);
            }
        }
        scale_bilinear(back, stride, previous, WIDTH*4);
        unsigned char *edge = back + panel_y(216)*stride + 4*panel_x(x+89);
        assert(*edge != 0xba && *edge != 0x32);
        assert(!sound_target(&probe, 4000, back, stride) && probe.inset == x);
        *edge ^= 1;
        assert(!sound_target(&probe, 4250, back, stride) && !probe.stable);
        *edge ^= 1;
        assert(!sound_target(&probe, 4300, back, stride));
        assert(sound_target(&probe, 4550, back, stride) == 1);
        /* A perfectly filtered page at the wrong level must still fail. */
        previous[4*(216*WIDTH + x + 89)] ^= 1;
        scale_bilinear(back, stride, previous, WIDTH*4);
        assert(!sound_target(&probe, 4800, back, stride) && !probe.stable);
    }
}
#endif
#include "../capture.h"

int main(void) {
#ifdef WITH_BILINEAR
    filtered_slider();
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x) {
            unsigned char *p = previous + (y*WIDTH + x)*4;
            p[0] = x*37 + y*19;
            p[1] = y*87 - x;
            p[2] = (x ^ y)*71;
            p[3] = y;
        }
    scale_bilinear(back, stride, previous, WIDTH*4);
    unsigned expected = motion_tag(previous, WIDTH*4, TAG_FILTERED_SOURCE);
    assert(motion_tag(back, stride, TAG_PANEL) == expected);
    assert(motion_tag(previous, WIDTH*4, TAG_UPRIGHT) != expected);
    assert(capture(0));
    back[panel_y(42)*stride + panel_x(1)*4] ^= 1;
    assert(motion_tag(back, stride, TAG_PANEL) != expected);
    assert(capture(1));
#else
    for (int y = TOP; y < TOP + VIEW; ++y) {
        unsigned char *p = back + stride * y;
        for (int x = 0; x < W; x++, p += 4) {
            p[0] = 0xb3;
            p[1] = 0x55;
            p[2] = 0x29;
            p[3] = 0xff;
        }
        memset(p, 0x88, stride - W * 4);
    }
    assert(!capture(-1) && !capture(FRAME_COUNT_LIMIT));
    assert(capture(0) && capture(24) && capture(FRAME_COUNT_LIMIT - 1));
#endif
    printf("%d %d\n", FRAME_COUNT_LIMIT, FRAME_BYTES_LIMIT);
    return 0;
}
