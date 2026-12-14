#include <assert.h>
#include <stdio.h>
#include "../touch.h"
#include "../presentation.h"

int main(void) {
    /* The base bridge needs the range type without the hardware helpers. */
    struct rows screen = {0, H};
    assert(screen.end - screen.begin == 2340);
    assert(TOP == 209 && VIEW == 1922);
    for (int x = 0; x < WIDTH; ++x)
        assert(ui_x(panel_x(x)) == x);
    for (int y = 0; y < HEIGHT; ++y)
        assert(ui_y(panel_y(y)) == y);
    for (int i = 0; i < W; ++i)
        assert(ui_x(i) >= 0 && ui_x(i) < WIDTH);
    for (int y = TOP; y < TOP + VIEW; ++y)
        assert(ui_y(y) >= 0 && ui_y(y) < HEIGHT);
    struct touch t = {0};
    for (int edge = 0; edge <= 1; ++edge) {
        int x = edge ? W-1 : 0;
        for (int y = TOP; y < TOP+VIEW; ++y) {
            assert(track(&t, 1, x, y, WM_EDGES).kind == DOWN);
            assert(track(&t, 1, x, y, WM_EDGES).kind == NONE);
            assert(track(&t, 1, W-1-x, y, WM_EDGES).kind == MOVE);
            assert(track(&t, 0, W-1-x, y, WM_EDGES).kind == UP);
        }
    }
    assert(track(&t, 1, 44, TOP, WM_EDGES).kind == DOWN);
    assert(track(&t, 1, 44, TOP-1, WM_EDGES).kind == UP && t.state == IGNORED);
    assert(track(&t, 1, 44, TOP, WM_EDGES).kind == NONE);
    assert(track(&t, 0, 44, TOP, WM_EDGES).kind == NONE && t.state == IDLE);
    /* Neither margin generates taps. Deliver a clipped press only on
     * crossing the edge. The plugin, not track(), evaluates the swipe. */
    for (int y = 0; y < H; ++y) {
        if (in_view(444, y))
            continue;
        assert(track(&t, 1, 444, y, WM_EDGES).kind == NONE && t.state == MARGIN);
        assert(track(&t, 0, 444, y, WM_EDGES).kind == NONE && t.state == IDLE);
        assert(track(&t, 1, 444, y, WM_EDGES).kind == NONE);
        int edge = y < TOP ? TOP : TOP + VIEW - 1;
        int point = y < TOP ? edge + 87 : edge - 87;
        struct action press = track(&t, 1, 441, point, WM_EDGES);
        assert(press.kind == DOWN && press.x == 441 && press.y == edge);
        assert(t.y0 == y && t.y == point && t.state == FORWARD);
        assert(track(&t, 1, 444, 1100, WM_EDGES).kind == MOVE);
        assert(track(&t, 0, 444, 1100, WM_EDGES).kind == UP && t.state == IDLE);
    }
    assert(track(&t, 1, 542, 0, WM_EDGES).kind == NONE);
    assert(track(&t, 1, 542, H-1, WM_EDGES).kind == NONE && t.state == IGNORED);
    assert(track(&t, 0, 542, H-1, WM_EDGES).kind == NONE);
    assert(track(&t, 1, 1, 460, WM_EDGES).kind == DOWN);
    assert(track(&t, 1, 1060, 460, WM_EDGES).kind == MOVE);
    assert(track(&t, 0, 1060, 460, WM_EDGES).kind == UP);
    puts("PASS 1080x2340 mapping, four edges, cancel, clipping, taps and drags");
}
