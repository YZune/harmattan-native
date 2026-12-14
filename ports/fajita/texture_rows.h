/* X11 pixmaps enter GLES without an extra vertical flip. Preserve
 * premultiplied colour, including partial alpha on redirected windows. */
#include <stdint.h>
static void texture_rows(uint32_t *restrict dst, const uint32_t *restrict src,
                         unsigned width, unsigned height, int opaque) {
    uint32_t mask = opaque ? 0xff000000u : 0;
    for (unsigned i = 0; i < width*height; ++i) {
        uint32_t v = src[i];
        dst[i] = mask | (v & 0xff00ff00u) | ((v & 255) << 16) | ((v >> 16) & 255);
    }
}
