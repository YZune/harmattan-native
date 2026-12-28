/* Track a 37 by 36 grid through XShmPutImage, rotation and KMS scanout.
 * X may process a newer image between a swap event and XShmGetImage.
 * Only compare RGB. This sampling complements the full page readbacks. */
#include "gles_wire.h"
enum tag_layout {
    TAG_UPRIGHT, TAG_X11,
#ifdef MOTION_PANEL
    TAG_PANEL, TAG_FILTERED_SOURCE,
#endif
};

static unsigned motion_grid(const void *data, int pitch, enum tag_layout layout, unsigned *sum) {
    unsigned total = 0;
    const unsigned char *pixels = data;
    unsigned tag = 2166136261u;
    for (int y = 42; y < GL_WIDTH; y += 23) {
        for (int x = 1; x < GL_HEIGHT; x += 13) {
            unsigned pixel;
            int sx = x, sy = y;
            if (layout == TAG_X11) {
                sx = y;
                sy = GL_HEIGHT - 1 - x;
            }
#ifdef MOTION_PANEL
            else if (layout == TAG_PANEL) {
                sx = panel_x(x);
                sy = panel_y(y);
            }
#ifdef WITH_BILINEAR
            if (layout == TAG_FILTERED_SOURCE)
                pixel = bilinear_pixel(pixels, pitch, panel_x(x), panel_y(y));
            else
#endif
#endif
                memcpy(&pixel, pixels + pitch*sy + 4*sx, sizeof pixel);
            if (sum)
                total += (pixel & 255u) + ((pixel >> 8) & 255u) + ((pixel >> 16) & 255u);
            tag = (tag ^ (pixel & 0xffffffu)) * 16777619u;
        }
    }
    if (sum)
        *sum = total;
    return tag;
}

static inline unsigned motion_tag(const void *data, int pitch, enum tag_layout layout) {
    return motion_grid(data, pitch, layout, NULL);
}
