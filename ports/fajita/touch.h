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

/* Private scanout/input ABI. C also uses the pixel helpers above for
 * scaling the display, hit testing the WM and constructing replay input. */
_Static_assert(sizeof(struct action) == 12 && _Alignof(struct action) == 4 &&
               sizeof(struct touch) == 20 && _Alignof(struct touch) == 4 &&
               sizeof(enum event_kind) == 4 && sizeof(enum phase) == 4,
               "Rust touch layout");

struct action cancel_touch(struct touch *);
struct action track(struct touch *, int down, int x, int y, int edges);

#endif
