/* Track a 37 by 36 grid through XShmPutImage, rotation and KMS scanout.
 * X may process a newer image between a swap event and XShmGetImage.
 * Only compare RGB. This sampling complements the full page readbacks. */
#include "touch.h"
#ifdef WITH_BILINEAR
#include "bilinear.h"
#endif
enum tag_layout { TAG_UPRIGHT, TAG_X11, TAG_PANEL, TAG_FILTERED_SOURCE };

static unsigned motion_grid(const void *data, int pitch, enum tag_layout layout, unsigned *sum) {
    unsigned total = 0;
    const unsigned char *pixels = data;
    unsigned tag = 2166136261u;
    for (int y = 42; y < HEIGHT; y += 23) {
        for (int x = 1; x < WIDTH; x += 13) {
            unsigned pixel;
            int sx = x, sy = y;
            if (layout == TAG_X11) {
                sx = y;
                sy = WIDTH - 1 - x;
            } else if (layout == TAG_PANEL) {
                sx = panel_x(x);
                sy = panel_y(y);
            }
#ifdef WITH_BILINEAR
            if (layout == TAG_FILTERED_SOURCE)
                pixel = filtered_rgb(pixels, pitch, sample_axis(panel_x(x), WIDTH, W),
                                     sample_axis(panel_y(y)-TOP, HEIGHT, VIEW));
            else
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
