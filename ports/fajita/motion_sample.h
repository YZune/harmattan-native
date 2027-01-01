/* Fixed replay only. Select a real in-flight X frame for a checked KMS
 * readback. The host independently measures the complete translation. */
#include "pan_watch.h"
static struct pan_watch pan_watch;
static const char *motion_label;
static enum role motion_role;
static int motion_edge, motion_sampled;
static void save_motion(void);

/* Compare the uncomposited launcher button with the pre-tap Home, before
 * measuring the translated window. PR1.3 can still be painting the pressed
 * icon and caption when MSGrabber freezes the other X clients. */
#include "replay_grid.h"
_Static_assert(BUTTON_X(CALC) >= 0 && BUTTON_X(CALC) + BUTTON_W <= WIDTH &&
               BUTTON_Y(CALC) >= 36 && BUTTON_Y(CALC) + BUTTON_H <= HEIGHT,
               "Motion needs the complete Calculator button");
#ifdef PR13_OVERLAY
_Static_assert(BUTTON_Y(CALC) + HOME_ROW_PITCH + BUTTON_H <= HEIGHT,
               "Motion needs the complete button at both scroll limits");
#endif
static unsigned char unpressed[BUTTON_H][BUTTON_W*4];
static int button_top;

static void remember_button(int centre) {
    int left = BUTTON_X(CALC);
    button_top = BUTTON_Y(CALC) + centre - SCROLLED_Y(CALC);
    for (int y = 0; y < BUTTON_H; ++y)
        memcpy(unpressed[y], previous + 4*((y+button_top)*WIDTH + left), BUTTON_W*4);
}

static void observe_button(void) {
    int left = BUTTON_X(CALC);
    XImage *tile = win[DESKTOP] ? XGetImage(screen_reader(), win[DESKTOP], button_top,
        WIDTH-left-BUTTON_W, BUTTON_H, BUTTON_W, AllPlanes, ZPixmap) : NULL;
    if (!tile)
        return;
    int peak[4] = {0};
    for (int y = 0; y < BUTTON_H; ++y) {
        for (int x = 0; x < BUTTON_W; ++x) {
            unsigned long pixel = XGetPixel(tile, y, BUTTON_W-1-x);
            for (int c = 0; c < 3; ++c) {
                int actual = (pixel >> (8*c)) & 255;
                int base = unpressed[y][4*x+c];
                /* Home paints the label as a separate child. During a
                 * warm raise the icon may already be at full strength. */
                int product = base * 191;
                int caption = y < BUTTON_CAPTION_Y ? base : ((product + (product >> 8) + 128) >> 8);
                int values[4] = {base, base >> 1, base >> 2, caption};
                for (int i = 0; i < 4; ++i) {
                    int delta = abs(actual - values[i]);
                    if (delta > peak[i])
                        peak[i] = delta;
                }
            }
        }
    }
    XDestroyImage(tile);
    printf("WM button=%u full=%d half=%d quarter=%d caption=%d\n",
           swap_serial, peak[0], peak[1], peak[2], peak[3]);
}

/* A fullscreen client can repaint in direct mode after the press but
 * before Swipe requests redirection. This is an application frame, e.g.
 * a clock hand tick. Compare every RGB pixel to an independent read of
 * that mapped client. Verify ordering on the root reader's connection.
 * This observer never substitutes or suppresses a frame. */
static void observe_direct(long source) {
    long elapsed = source - edge_probe.start;
    if (!edge_probe.start || edge_probe.redirects || elapsed > EDGE_SPAN_US)
        return;
    static uint32_t client[HEIGHT*WIDTH];
    XWindowAttributes a;
    Window id = win[front];
    int ok = can_leave() && XGetWindowAttributes(screen_reader(), id, &a) &&
             a.map_state == IsViewable && !a.x && !a.y && a.width == CANVAS_W && a.height == CANVAS_H &&
             shared_image(id) && overlay_ready();
    if (ok) {
        rotate_screen(client, (const uint32_t *)shared_surface->data);
        const uint32_t *screen = (const uint32_t *)previous;
        unsigned diff = 0;
        for (unsigned i = 0; i < HEIGHT*WIDTH; ++i)
            diff |= client[i] ^ screen[i];
        ok = !(diff & 0xffffff);
    }
    printf("WM direct=%ld id=%lx tag=%u exact=%d\n", elapsed, id,
           motion_tag(previous, WIDTH*4, TAG_UPRIGHT), ok);
}

static int sample_moving_image(const XImage *im) {
    if (!motion_label || locking())
        return 0;
    if (motion_role == DESKTOP) {
        /* The desktop stays visible under the stock dimmer. Follow
         * the solid centre of the bottom Bluetooth icon, verified
         * independently against the full native menu on the host. */
        int y;
        for (y = 372; y >= 60; --y) {
            const unsigned *row = (const unsigned *)(im->data + y * im->bytes_per_line);
            int hits = 0;
            for (int x = 39; x < 57; ++x) {
                unsigned pixel = row[x] & 0xffffff;
                int grey = pixel & 255;
                hits += grey >= 44 && grey <= 48 && pixel == 0x010101u * grey;
            }
            if (hits >= 12)
                break;
        }
        motion_sampled = win[DESKTOP] && y >= 60 && y <= motion_edge;
        if (motion_sampled)
            printf("WM menu=%s edge=%d\n", motion_label, y);
    } else {
        if (abs(swap_x) < 60 || abs(swap_x) > 335 ||
            swap_tag != motion_tag(im->data, im->bytes_per_line, TAG_UPRIGHT))
            return 0;
        /* The WM and the screen are observed over separate X connections.
         * Confirm the actual foreground for this swap, even on a warm raise. */
        if (front != motion_role || !win[motion_role])
            inspect();
        /* An M booster splash can occupy the visible plane before the
         * first application window maps. Record the actual X owner. */
        int splash = motion_role == CALC && !strcmp(motion_label, "opening_calc");
        motion_sampled = (front == motion_role && win[motion_role]) ||
                         (splash && front == DESKTOP && win[DESKTOP]);
        if (motion_sampled && motion_role == CALC)
            observe_button();
        if (motion_sampled)
            printf("WM sample=%u x=%d front=%s\n", swap_serial, swap_x, name_of[front]);
    }
    return motion_sampled;
}
