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
#include "../capture.h"

int main(void) {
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
    printf("%d %d\n", FRAME_COUNT_LIMIT, FRAME_BYTES_LIMIT);
    return 0;
}
