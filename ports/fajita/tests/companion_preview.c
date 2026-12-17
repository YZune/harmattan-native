/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>

enum { W = 90, H = 63, PITCH = W + 8 };
struct rows { int begin, end; };
#include "../companion_preview.h"

static struct preview p;
static int writer = 2, reader = 1, last = -1;
static uint32_t page[H][PITCH], submitted[H][PITCH];

static void publish(int begin, int end, int n) {
    memset(submitted, 0xff, sizeof submitted);
    for (int y = begin; y < end; ++y)
        for (int x = 0; x < W; ++x)
            submitted[y][x] = page[y][x] = n * W * H + y * W + x;
    preview_publish(&p, &writer, &last, (const unsigned char *)submitted,
                    sizeof submitted[0], (struct rows){begin, end});
}

static void check(void) {
    assert(preview_take(&p, &reader));
    assert(!preview_take(&p, &reader));
    for (int y = 0; y < H/3; ++y)
        for (int x = 0; x < W/3; ++x)
            assert(!memcmp(p.frame[reader] + y*PREVIEW_ROW + x*4, &page[3*y+1][3*x+1], 4));
}

enum { FINAL = 10000 };

static void *produce(void *unused) {
    (void)unused;
    for (int i = 1; i <= FINAL; ++i)
        publish(0, H, i);
    return NULL;
}

int main(void) {
    assert(!preview_take(&p, &reader));
    publish(0, H, 0);
    check();
    unsigned char held[PREVIEW_BYTES];
    for (int y = 0; y < H; ++y) {
        memcpy(held, p.frame[reader], sizeof held);
        for (int end = y+1; end <= H; ++end) {
            publish(y, end, y*H+end);
            assert(!memcmp(held, p.frame[reader], sizeof held));
            if (end % 5 == 0 || end == H) {
                check();
                memcpy(held, p.frame[reader], sizeof held);
            }
        }
    }
    pthread_t thread;
    assert(!pthread_create(&thread, NULL, produce, NULL));
    uint32_t n = 0;
    while (n < FINAL) {
        if (!preview_take(&p, &reader))
            continue;
        uint32_t first;
        memcpy(&first, p.frame[reader], 4);
        assert(first / (W*H) > n);
        n = first / (W*H);
        for (int y = 0; y < H/3; ++y)
            for (int x = 0; x < W/3; ++x) {
                uint32_t expected = n*W*H + (3*y + 1)*W + 3*x + 1;
                assert(!memcmp(p.frame[reader] + y*PREVIEW_ROW + x*4, &expected, 4));
            }
    }
    assert(!pthread_join(thread, NULL));
}
