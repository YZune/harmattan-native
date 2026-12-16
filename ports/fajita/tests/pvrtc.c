#include <assert.h>
#include <string.h>
#include "../pvrtc.h"
#include "../rotate.h"

typedef struct {
    int width, height, bits_per_pixel, bytes_per_line;
    char *data;
} XImage;
#include "../startup_sample.h"

static void check_grid(void) {
    static uint32_t original[854*480], rotated[854*480];
    for (unsigned i = 0; i < 854*480; ++i)
        original[i] = 12345u*i;
    rotate_screen(rotated, original);
    XImage a = {854, 480, 32, 854*4, (char *)original};
    XImage b = {480, 854, 32, 480*4, (char *)rotated};
    assert(startup_grid(&a, 0) == startup_grid(&b, 1));
    assert(!startup_grid(&a, 1));
    rotated[479] ^= 0xff000000u;
    assert(startup_grid(&a, 0) == startup_grid(&b, 1));
    rotated[479] ^= 1;
    assert(startup_grid(&a, 0) != startup_grid(&b, 1));
}

int main(void) {
    check_grid();
    uint8_t block[32], pixels[8*8*4];
    memset(block, 0xff, sizeof block);
    assert(!pv_decode(pixels, block, 8, 31, 1));
    assert(!pv_decode(pixels, block, 12, 72, 1));
    assert(!pv_decode(pixels, block, 4096, 8388608, 1));
    assert(!pv_decode(pixels, NULL, 8, 32, 1));
    assert(pv_decode(pixels, block, 8, 32, 1));
    for (unsigned i = 0; i < sizeof pixels; ++i)
        assert(pixels[i] == 255);
    /* Each block has opaque red and blue endpoints. Alternate between
     * the exact endpoints, punch-through and a 50% blend. */
    for (unsigned i = 0; i < sizeof block; i += 8) {
        memset(block+i, 0xe4, 4);
        block[i+4] = 1;
        block[i+5] = 0xfc;
        block[i+6] = 31;
        block[i+7] = 0x80;
    }
    uint8_t expected[] = {255,0,0,255, 127,0,127,255, 127,0,127,0, 0,0,255,255};
    for (int alpha = 1; alpha >= 0; --alpha) {
        assert(pv_decode(pixels, block, 8, 32, alpha));
        for (unsigned i = 0; i < sizeof pixels; i += sizeof expected)
            assert(!memcmp(pixels+i, expected, sizeof expected));
        expected[11] = 255;
    }
    return 0;
}
