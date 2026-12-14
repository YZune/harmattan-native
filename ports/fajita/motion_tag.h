/* Track a 37 by 36 grid through XShmPutImage, rotation and KMS scanout.
 * X may process a newer image between a swap event and XShmGetImage.
 * Only compare RGB. This sampling complements the full page readbacks. */
#include "touch.h"
enum tag_layout { TAG_UPRIGHT, TAG_X11, TAG_PANEL };

static unsigned motion_tag(const void *data, int pitch, enum tag_layout layout) {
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
            memcpy(&pixel, pixels + pitch*sy + 4*sx, sizeof pixel);
            tag = (tag ^ (pixel & 0xffffffu)) * 16777619u;
        }
    }
    return tag;
}
