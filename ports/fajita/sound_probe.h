/* Isolated Settings replay only. The PR1.3 Sound applet loads on
 * demand. Its slider can still be moving when a fixed delay expires. */
#include <string.h>
#include "touch.h"
#ifdef WITH_BILINEAR
#include "bilinear.h"
#endif

struct sound_probe {
    long opened, stable;
    int inset, delay;
};

static int sound_inset(const unsigned char *pixels, int pitch) {
    /* A 448 px slider at step 1/5 has 90 px filled. Sample on both
     * sides of that boundary and at both ends of the active page. */
    const int points[] = {0, 89, 90, 447};
    for (int x = 0; x <= 16; x += 16) {
        int matches = 1;
        for (int y = 216; y <= 224; y += 8) {
            const unsigned char *row = pixels + pitch*panel_y(y);
            for (int i = 0; i < 4; ++i) {
                int col = x + points[i];
                uint32_t color, expected = i < 2 ? 0xcc09ba : 0x323232;
#ifdef WITH_BILINEAR
                /* The two samples straddling the fill edge blend together.
                 * Check the quiescent X image and the active page exactly. */
                memcpy(&color, previous + 4*(y*WIDTH + col), 4);
                if ((color & 0xffffff) != expected)
                    matches = 0;
                expected = filtered_rgb(previous, WIDTH*4, sample_axis(panel_x(col), WIDTH, W),
                                        sample_axis(panel_y(y)-TOP, HEIGHT, VIEW)) & 0xffffff;
#endif
                memcpy(&color, row + 4*panel_x(col), 4);
                if ((color & 0xffffff) != expected)
                    matches = 0;
            }
        }
        if (matches)
            return x;
    }
    return -1;
}

/* Keep the original 4 s minimum. Do not tap a moving widget, issue a
 * second tap on a miss, or consume the budget for the final idle lock. */
static int sound_target(struct sound_probe *probe, long elapsed, const unsigned char *pixels, int pitch) {
    if (elapsed > 6000)
        return -1;
    int x = pixels ? sound_inset(pixels, pitch) : -1;
    if (x < 0 || x != probe->inset)
        probe->stable = 0;
    if (x < 0)
        return 0;
    probe->inset = x;
    if (!probe->stable)
        probe->stable = elapsed;
    return elapsed >= 4000 && elapsed - probe->stable >= 250;
}
