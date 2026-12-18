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

/* The overflowing Applications page owns a transient vertical scrollbar
 * in columns 470..479. Its timeout is independent of a horizontal pan. */
static int pan_row(const unsigned char *home, const unsigned char *moving,
                   int columns, int home_col, int moving_col) {
    /* The original launcher scrollbar covers exactly columns 470..479 of
     * its page. Exclude only that ten-column segment and keep checking the
     * static pixels on both sides and both boundaries. */
    int skip_from = 470 - (home_col > moving_col ? home_col : moving_col);
    int skip_to = skip_from + 10;
    if (skip_from < 0)
        skip_from = 0;
    if (skip_to < 0)
        skip_to = 0;
    if (skip_from > columns)
        skip_from = columns;
    if (skip_to > columns)
        skip_to = columns;
    if (skip_from > skip_to)
        skip_from = skip_to;
    if (skip_from && !same_pixels(home, moving, skip_from*4))
        return 0;
    if (skip_to < columns &&
        !same_pixels(home + skip_to*4, moving + skip_to*4, (columns-skip_to)*4))
        return 0;
    return 1;
}

static int pan_aligned(const unsigned char *home, const unsigned char *moving, int dx) {
    int columns = WIDTH - abs(dx);
    int home_col = dx < 0 ? -dx : 0;
    int moving_col = dx > 0 ? dx : 0;
    home += home_col*4;
    moving += moving_col*4;
    /* First reject wrong offsets using a single high-detail scanline. */
    if (!pan_row(home + 226*WIDTH*4, moving + 226*WIDTH*4, columns, home_col, moving_col))
        return 0;
    for (int y = PAN_TOP; y < HEIGHT; y++) {
        int row = y*WIDTH*4;
        if (!pan_row(home+row, moving+row, columns, home_col, moving_col))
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
