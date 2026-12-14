/* Fixed replay only. Select a real in-flight X frame for a checked KMS
 * readback. The host independently measures the complete translation. */
#include "pan_watch.h"
static struct pan_watch pan_watch;
static const char *motion_label;
static enum role motion_role;
static int motion_edge, motion_sampled;
static void save_motion(void);

static int sample_moving_image(const XImage *im) {
    if (!motion_label || locking())
        return 0;
    if (motion_role == DESKTOP) {
        int y;
        for (y = HEIGHT - 1; y >= 36; --y) {
            const unsigned *row = (const unsigned *)(im->data + y * im->bytes_per_line);
            int x = 0;
            while (x < 174 && !(row[x] & 0xffffff))
                ++x;
            if (x < 174)
                break;
        }
        motion_sampled = win[DESKTOP] && y >= 60 && y <= motion_edge;
    } else {
        if (abs(swap_x) < 60 || abs(swap_x) > 335 ||
            swap_tag != motion_tag(im->data, im->bytes_per_line, TAG_UPRIGHT))
            return 0;
        /* The WM and the screen are observed over separate X connections.
         * Confirm the actual foreground for this swap, even on a warm raise. */
        if (front != motion_role || !win[motion_role])
            inspect();
        motion_sampled = front == motion_role && win[motion_role];
        if (motion_sampled)
            printf("WM sample=%u x=%d front=%s\n", swap_serial, swap_x, name_of[front]);
    }
    return motion_sampled;
}
