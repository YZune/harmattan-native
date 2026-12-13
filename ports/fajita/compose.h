/* Reference for checked dispatches and for repainting the latest requested
 * scene on any GPU error. Keep the original desktop clean underneath a HUD. */
#include "level_display.h"

static void compose_reference(unsigned char *image, const unsigned char *source, struct scene view) {
    const int pitch = WIDTH * 4;
    memcpy(image, source, SURFACE_BYTES);
    if (view.pair && abs(view.dx) < WIDTH && abs(view.dy) < HEIGHT) {
        int start = view.dx > 0 ? view.dx : 0;
        int width = WIDTH - abs(view.dx);
        int begin = view.dy > 0 ? view.dy : 0;
        int end = begin + HEIGHT - abs(view.dy);
        for (int y = begin; y < end; ++y)
            memcpy(image + y * pitch + start * 4,
                   source + SURFACE_BYTES + (y - view.dy) * pitch + (start - view.dx) * 4, width * 4);
    }
    level_display(image, pitch, view.level, view.opacity);
}
