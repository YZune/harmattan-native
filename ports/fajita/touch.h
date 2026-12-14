/* Map the OnePlus 6T portrait display to the original 480 x 854 content. */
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
};

static inline int map_pixel(int x, int from, int to) { return ((2 * x + 1) * to) / (2 * from); }
static inline int ui_x(int x) { return map_pixel(x, W, WIDTH); }
static inline int ui_y(int y) { return map_pixel(y - TOP, VIEW, HEIGHT); }
static inline int panel_x(int x) { return map_pixel(x, WIDTH, W); }
static inline int panel_y(int y) { return TOP + map_pixel(y, HEIGHT, VIEW); }
static inline int in_view(int x, int y) { return x >= 0 && x < W && y >= TOP && y < TOP + VIEW; }

enum event_kind { NONE, DOWN, MOVE, UP };
struct action {
    enum event_kind kind;
    int x, y;
};
enum phase { IDLE, FORWARD, IGNORED, MARGIN };
enum edge_policy { PASSTHROUGH, WM_EDGES };
struct touch {
    enum phase state;
    int x0, y0, x, y;
};

static inline struct action cancel_touch(struct touch *t) {
    enum event_kind a = t->state == FORWARD ? UP : NONE;
    t->state = IGNORED;
    return (struct action){a, t->x, t->y};
}

/* All coordinates here are physical pixels, including for the diagnostic replay. */
static inline struct action track(struct touch *t, int down, int x, int y, int edges) {
    struct action quiet = {NONE, 0, 0};
    if (!down) {
        enum phase state = t->state;
        t->state = IDLE;
        if (state == FORWARD)
            return (struct action){UP, t->x, t->y};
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
    if (!in_view(x, y))
        return cancel_touch(t);
    if (t->state == IDLE) {
        t->x = t->x0 = x;
        t->y = t->y0 = y;
        t->state = FORWARD;
        return (struct action){DOWN, x, y};
    }
    if (t->x == x && t->y == y)
        return quiet;
    t->x = x;
    t->y = y;
    return (struct action){MOVE, x, y};
}

#endif
