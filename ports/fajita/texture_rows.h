/* Match QGLWidget::convertToGLFormat on full-size X pixmaps. XRGB is
 * opaque. Qt unpremultiplies ARGB before swapping red/blue and reversing
 * rows. Skip the divisions only if every pixel is opaque or zero. Keep
 * all partially transparent images on Qt's original conversion path. */
#include <stdint.h>

static int binary_alpha(const uint32_t *pixels, unsigned count) {
    uint32_t partial = 0;
    for (unsigned i = 0; i < count; ++i) {
        uint32_t p = pixels[i];
        partial |= p < 0xff000000u ? p : 0;
    }
    return partial == 0;
}

static void texture_rows(uint32_t *restrict dst, const uint32_t *restrict src,
                         unsigned width, unsigned height, int opaque) {
    uint32_t mask = opaque ? 0xff000000u : 0;
    for (unsigned y = 0; y < height; ++y) {
        const uint32_t *row = src + (height-1-y)*width;
        for (unsigned x = 0; x < width; ++x) {
            uint32_t p = row[x];
            dst[x] = mask | (p & 0xff00ff00u) | ((p & 255) << 16) | ((p >> 16) & 255);
        }
        dst += width;
    }
}
