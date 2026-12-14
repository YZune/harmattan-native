/* Fixed replay only. Track the launcher part of every submitted source
 * frame. One translation must explain all of it, even between readbacks.
 * The other page and the live status bar legitimately change. */
#ifndef FAJITA_PAN_WATCH_H
#define FAJITA_PAN_WATCH_H
#include <stdlib.h>
#include "presentation.h"

enum { PAN_RANGE = 350, PAN_TOP = 36 };
struct pan_watch {
    unsigned frames, positions, splits;
    int left, right, last, jump;
    unsigned char seen[2*PAN_RANGE+1];
    unsigned char home[SURFACE_BYTES];
};

static int pan_aligned(const unsigned char *home, const unsigned char *moving, int dx) {
    int bytes = (WIDTH - abs(dx))*4;
    home += dx < 0 ? -dx*4 : 0;
    moving += dx > 0 ? dx*4 : 0;
    /* First reject wrong offsets using a single high-detail scanline. */
    int row = 226*WIDTH*4;
    if (memcmp(home+row, moving+row, bytes))
        return 0;
    for (int y = PAN_TOP; y < HEIGHT; y++) {
        row = y*WIDTH*4;
        if (!same_pixels(home+row, moving+row, bytes))
            return 0;
    }
    return 1;
}

static void pan_observe(struct pan_watch *pan, const unsigned char *pixels) {
    pan->frames++;
    for (int i = 0; i <= 2*PAN_RANGE; i++) {
        int dx = i%2 ? -(i+1)/2 : i/2;
        if (!pan_aligned(pan->home, pixels, dx))
            continue;
        int jump = abs(dx - pan->last);
        if (jump > pan->jump)
            pan->jump = jump;
        if (dx < pan->left)
            pan->left = dx;
        if (dx > pan->right)
            pan->right = dx;
        if (!pan->seen[dx+PAN_RANGE]) {
            pan->seen[dx+PAN_RANGE] = 1;
            pan->positions++;
        }
        pan->last = dx;
        return;
    }
    pan->splits++;
}
#endif
