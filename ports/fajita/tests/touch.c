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
    for (int right = 0; right <= 1; ++right) {
        struct touch t = {0};
        int x = right ? W - 1 : 0, dir = right ? -1 : 1;
        assert(track(&t, 1, x, TOP, 1).kind == NONE);
        assert(track(&t, 0, x, TOP, 1).kind == TAP);
        assert(track(&t, 1, x, 500, 1).kind == NONE);
        assert(track(&t, 1, x + dir * 100, 503, 1).kind == DRAG);
        assert(track(&t, 0, x, 500, 1).kind == RESET);
        assert(track(&t, 1, x, 510, 1).kind == NONE);
        assert(track(&t, 1, x + dir * 5, 655, 1).kind == NONE);
        assert(track(&t, 0, x, 655, 1).kind == NONE);
        assert(track(&t, 1, x, 550, 1).kind == NONE);
        assert(track(&t, 1, x + dir * 480, 550, 1).kind == DRAG);
        assert(track(&t, 0, x + dir * 480, 550, 1).kind == HOME);
        assert(track(&t, 1, x, 550, 1).kind == NONE);
        assert(track(&t, 1, x + dir * 480, 550, 1).kind == DRAG);
        assert(track(&t, 0, x + dir * 480, 550, 0).kind == RESET);
        assert(track(&t, 1, x, 551, 0).kind == DOWN);
        assert(track(&t, 1, x + dir * 500, 551, 0).kind == MOVE);
        assert(track(&t, 0, x, 551, 0).kind == UP);
    }
    struct touch t = {0};
    assert(track(&t, 1, 12, TOP - 1, 1).kind == NONE);
    assert(track(&t, 1, 12, TOP, 1).kind == NONE);
    assert(track(&t, 0, 12, TOP, 1).kind == NONE);
    assert(track(&t, 1, 500, 1100, 1).kind == DOWN);
    assert(track(&t, 1, 500, 1100, 1).kind == NONE);
    assert(cancel_touch(&t).kind == UP);
    assert(track(&t, 0, 500, 1100, 1).kind == NONE);
    for (int x = 0; x < W; ++x) {
        assert(track(&t, 1, x, TOP + VIEW, 1).kind == NONE);
        assert(track(&t, 0, x, TOP + VIEW, 1).kind == NONE);
    }
    for (int start = 0; start < TOP + EDGE; ++start) {
        assert(track(&t, 1, 440, start, 1).kind == NONE);
        assert(track(&t, 0, 440, start, 1).kind == (start < TOP ? NONE : TAP));
        assert(track(&t, 1, 440, start, 1).kind == NONE);
        if (start < TOP)
            assert(track(&t, 1, 440, TOP - 1, 1).kind == NONE);
        assert(track(&t, 1, 448, TOP + 200, 1).kind == DRAG && t.dir == 0);
        assert(track(&t, 0, 448, TOP + 200, 1).kind == RESET);
        assert(track(&t, 1, 440, start, 1).kind == NONE);
        assert(track(&t, 1, 450, TOP + 900, 1).kind == DRAG);
        assert(track(&t, 0, 450, TOP + 900, 1).kind == DISMISS);
        int bottom = H - 1 - start;
        assert(track(&t, 1, 460, bottom, 1).kind == NONE);
        assert(track(&t, 0, 460, bottom, 1).kind == (start < TOP ? NONE : TAP));
        assert(track(&t, 1, 460, bottom, 1).kind == NONE);
        if (start < TOP)
            assert(track(&t, 1, 462, TOP + VIEW, 1).kind == NONE);
        assert(from_bottom(&t));
        int goal = t.y0 - VERTICAL_DISTANCE;
        assert(track(&t, 1, 464, goal+1, 1).kind == DRAG);
        assert(track(&t, 0, 464, goal+1, 1).kind == RESET);
        assert(track(&t, 1, 460, bottom, 1).kind == NONE);
        assert(track(&t, 1, 464, goal, 1).kind == DRAG);
        assert(track(&t, 0, 464, goal, 1).kind == HOME);
    }
    assert(track(&t, 1, 540, H-1, 1).kind == NONE);
    assert(track(&t, 1, 540, TOP+VIEW-900, 1).kind == DRAG);
    assert(track(&t, 0, 540, TOP+VIEW-900, 0).kind == RESET);
    assert(track(&t, 1, 540, TOP+VIEW-EDGE-1, 1).kind == DOWN);
    assert(track(&t, 0, 540, TOP+VIEW-EDGE-1, 1).kind == UP);
    assert(track(&t, 1, 540, TOP+VIEW-1, 0).kind == DOWN);
    assert(track(&t, 0, 540, TOP+VIEW-1, 0).kind == UP);
    assert(track(&t, 1, 540, TOP + EDGE, 1).kind == DOWN);
    assert(track(&t, 1, 542, TOP + 900, 1).kind == MOVE);
    assert(track(&t, 0, 542, TOP + 900, 1).kind == UP);
    assert(track(&t, 1, 540, TOP, 0).kind == DOWN);
    assert(track(&t, 0, 540, TOP, 0).kind == UP);
    assert(track(&t, 1, 540, TOP, 1).kind == NONE);
    assert(track(&t, 1, 60, TOP + 40, 1).kind == NONE);
    assert(track(&t, 0, 60, TOP + 40, 1).kind == NONE);
    assert(track(&t, 1, 540, TOP, 1).kind == NONE);
    assert(track(&t, 1, 540, TOP + VERTICAL_DISTANCE, 1).kind == DRAG);
    assert(track(&t, 0, 540, TOP + VERTICAL_DISTANCE, 0).kind == RESET);
    assert(track(&t, 1, 540, TOP, 1).kind == NONE);
    assert(track(&t, 1, 540, TOP + VERTICAL_DISTANCE, 1).kind == DRAG);
    assert(track(&t, 1, 16, TOP + VERTICAL_DISTANCE, 1).kind == DRAG);
    assert(track(&t, 0, 16, TOP + VERTICAL_DISTANCE, 1).kind == RESET);
    puts("PASS 1080x2340 mapping, four edges, cancel, clipping, taps and drags");
}
