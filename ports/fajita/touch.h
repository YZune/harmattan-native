/* OnePlus 6T portrait surface and single-finger edge swipes. No X11 dependency. */
#ifndef FAJITA_TOUCH_H
#define FAJITA_TOUCH_H

#include <stdlib.h>
#include <stdint.h>

enum {
    W = 1080,
    H = 2340,
    WIDTH = 480,
    HEIGHT = 854,
    VIEW = (W * HEIGHT + WIDTH / 2) / WIDTH,
    TOP = (H - VIEW) / 2,
    EDGE = 32,
    SLOP = 24,
    DISTANCE = W / 3,
    VERTICAL_DISTANCE = VIEW / 3
};

static inline int map_pixel(int x, int from, int to) { return ((2 * x + 1) * to) / (2 * from); }
static inline int ui_x(int x) { return map_pixel(x, W, WIDTH); }
static inline int ui_y(int y) { return map_pixel(y - TOP, VIEW, HEIGHT); }
static inline int panel_x(int x) { return map_pixel(x, WIDTH, W); }
static inline int panel_y(int y) { return TOP + map_pixel(y, HEIGHT, VIEW); }
static inline int in_view(int x, int y) { return x >= 0 && x < W && y >= TOP && y < TOP + VIEW; }

enum event_kind { NONE, DOWN, MOVE, UP, TAP, DRAG, RESET, HOME, DISMISS };
struct action {
    enum event_kind kind;
    int x, y;
};
enum phase { IDLE, FORWARD, POSSIBLE, SWIPING, IGNORED, MARGIN };
enum edge_policy { PASSTHROUGH, LOCAL_EDGES, WM_EDGES };
struct touch {
    enum phase state;
    /* +1 from the left, -1 from the right, 0 for either vertical edge. */
    int x0, y0, x, y, dir;
};

static inline int from_bottom(const struct touch *t) {
    return !t->dir && t->y0 >= TOP + VIEW - EDGE;
}

static inline struct action cancel_touch(struct touch *t) {
    enum event_kind a = t->state == FORWARD ? UP : t->state == SWIPING ? RESET : NONE;
    t->state = IGNORED;
    return (struct action){a, t->x, t->y};
}

/* All coordinates here are physical pixels, including for the diagnostic replay. */
static inline struct action track(struct touch *t, int down, int x, int y, int edges) {
    int can_leave = edges == LOCAL_EDGES;
    struct action quiet = {NONE, 0, 0};
    if (!down) {
        enum phase state = t->state;
        t->state = IDLE;
        if (state == FORWARD)
            return (struct action){UP, t->x, t->y};
        if (state == POSSIBLE)
            return in_view(t->x0, t->y0) ? (struct action){TAP, t->x0, t->y0} : quiet;
        if (state == SWIPING) {
            if (!t->dir) {
                int bottom = from_bottom(t);
                int dy = bottom ? t->y0 - t->y : t->y - t->y0;
                int pass = can_leave && dy >= VERTICAL_DISTANCE && abs(t->x - t->x0) * 2 < dy;
                return (struct action){pass ? (bottom ? HOME : DISMISS) : RESET, t->x, t->y};
            }
            int dx = (t->x - t->x0) * t->dir;
            int dy = abs(t->y - t->y0);
            int pass = can_leave && dx >= DISTANCE && dy * 2 < dx;
            return (struct action){pass ? HOME : RESET, t->x, t->y};
        }
        return quiet;
    }
    if (t->state == IGNORED)
        return quiet;
    /* Defer a press from a black margin until the first contact in
     * the picture. Keep the actual point for the first motion event.
     * The native WM alone decides direction, threshold and completion. */
    if (edges == WM_EDGES && (t->state == IDLE || t->state == MARGIN)) {
        if (x < 0 || x >= W || y < 0 || y >= H)
            return cancel_touch(t);
        if (t->state == IDLE && !in_view(x, y)) {
            t->state = MARGIN;
            t->x0 = x;
            t->y0 = y;
        }
        if (t->state == MARGIN) {
            if (!in_view(x, y))
                return (t->y0 < TOP) == (y < TOP) ? quiet : cancel_touch(t);
            t->state = FORWARD;
            t->x = x;
            t->y = y;
            return (struct action){DOWN, x, t->y0 < TOP ? TOP : TOP + VIEW - 1};
        }
    }
    /* An inward drag can start in either empty band. Exclude the band
     * from the distance threshold and never send a tap there to an app. */
    if (can_leave && t->state == IDLE && x >= EDGE && x < W - EDGE && y >= 0 && y < H &&
        (y < TOP + EDGE || y >= TOP + VIEW - EDGE)) {
        t->x = t->x0 = x;
        t->y = t->y0 = y < TOP ? TOP - 1 : y >= TOP + VIEW ? TOP + VIEW : y;
        t->state = POSSIBLE;
        t->dir = 0;
        return quiet;
    }
    if (t->state == POSSIBLE && !t->dir && x >= 0 && x < W &&
        ((t->y0 < TOP && y >= 0 && y < TOP) ||
         (t->y0 >= TOP + VIEW && y >= TOP + VIEW && y < H)))
        return quiet;
    if (!in_view(x, y))
        return cancel_touch(t);
    if (t->state == IDLE) {
        t->x = t->x0 = x;
        t->y = t->y0 = y;
        if (can_leave && (x < EDGE || x >= W - EDGE)) {
            t->dir = x < EDGE ? 1 : -1;
            t->state = POSSIBLE;
            return quiet;
        }
        t->state = FORWARD;
        return (struct action){DOWN, x, y};
    }
    if (t->x == x && t->y == y)
        return quiet;
    t->x = x;
    t->y = y;
    if (t->state == FORWARD)
        return (struct action){MOVE, x, y};
    if (!can_leave)
        return cancel_touch(t);
    if (t->state == POSSIBLE) {
        int along = t->dir ? (x - t->x0) * t->dir : y - t->y0;
        if (from_bottom(t))
            along = -along;
        int across = t->dir ? abs(y - t->y0) : abs(x - t->x0);
        if (across >= SLOP && across >= along)
            return cancel_touch(t);
        if (along < SLOP)
            return quiet;
        t->state = SWIPING;
    }
    return (struct action){DRAG, x, y};
}

#endif
