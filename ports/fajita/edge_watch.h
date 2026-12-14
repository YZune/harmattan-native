/* Isolated replay only. Look for the application itself, independently
 * of the WM's transform or its notifications. During the first 200 ms
 * the fastest stroke travels 186 logical pixels. Leave a small margin.
 * Keep samples inside the remaining window in every candidate position.
 * Avoid the status bar and texels that change under bilinear filtering. */
#ifndef FAJITA_EDGE_WATCH_H
#define FAJITA_EDGE_WATCH_H
#include <string.h>
#include "touch.h"

enum { EDGE_SPAN_US = 200000, EDGE_RANGE = 216, EDGE_GRID = 18 };

struct edge_watch {
    long start;
    int step, count;
    unsigned pages, checked, redirects, releases;
    struct {
        int offset;
        unsigned rgb;
    } samples[(WIDTH/EDGE_GRID+1)*(HEIGHT/EDGE_GRID+1)];
};

static unsigned edge_rgb(const unsigned char *p) {
    unsigned pixel;
    memcpy(&pixel, p, sizeof pixel);
    return pixel & 0xffffff;
}

static void edge_begin(struct edge_watch *edge, const unsigned char *pixels, int dx, int dy, long start) {
    int x = (dx > 0) - (dx < 0), y = (dy > 0) - (dy < 0);
    edge->start = start;
    edge->step = (x + y*WIDTH)*4;
    edge->count = 0;
    edge->pages = edge->checked = edge->redirects = edge->releases = 0;
    for (int j = 42; j < HEIGHT-2; j += EDGE_GRID) {
        for (int i = 3; i < WIDTH-2; i += EDGE_GRID) {
            int u = i + EDGE_RANGE*x, v = j + EDGE_RANGE*y;
            if (u < 2 || u >= WIDTH-2 || v < 42 || v >= HEIGHT-2)
                continue;
            int offset = (j*WIDTH+i)*4;
            const unsigned char *p = pixels + offset;
            unsigned color = edge_rgb(p);
            if (edge_rgb(p-edge->step) != color || edge_rgb(p+edge->step) != color)
                continue;
            edge->samples[edge->count].offset = offset;
            edge->samples[edge->count++].rgb = color;
        }
    }
}

/* A single rigid translation along the actual input axis must explain
 * the grid. Report the fraction in thousandths. Do not use this score
 * to select, suppress or repair any frame. */
static int edge_coverage(const struct edge_watch *edge, const unsigned char *pixels) {
    int best = 0;
    for (int pos = 0; pos <= EDGE_RANGE && best < edge->count; ++pos) {
        int matched = 0;
        for (int i = 0; i < edge->count; ++i) {
            int offset = edge->samples[i].offset + pos*edge->step;
            matched += edge_rgb(pixels + offset) == edge->samples[i].rgb;
        }
        if (matched > best)
            best = matched;
    }
    return edge->count ? 1000*best/edge->count : 0;
}
#endif
