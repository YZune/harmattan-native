/* MPI and Xorg use a landscape 854 x 480 canvas. Apply the desktop's
 * rotation and pixel-centre mapping, with black margins and row padding. */
#include "touch.h"
#include <string.h>
static void logo_pixels(unsigned char *page, int stride, const unsigned char *rgb) {
    memset(page, 0, H * stride);
    for (int y = TOP; y < TOP + VIEW; ++y) {
        uint32_t *row = (uint32_t *)(page + y * stride);
        int sx = ui_y(y);
        for (int x = 0; x < W; ++x) {
            int sy = WIDTH - 1 - ui_x(x);
            const unsigned char *p = rgb + 3 * (sy * HEIGHT + sx);
            row[x] = 0xff000000u | p[0] << 16 | p[1] << 8 | p[2];
        }
    }
}
