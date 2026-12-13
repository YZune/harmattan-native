#include <assert.h>
#define WITH_HARDWARE 1
#include "../presentation.h"

static unsigned char shadow[HEIGHT * WIDTH * 4], source[HEIGHT * (WIDTH * 4 + 16)];

static void compare_rows(int pitch) {
    struct rows dirty = update_rows(shadow, source, pitch, 1);
    assert(dirty.begin == 0 && dirty.end == H);
    struct rows groups = row_groups(dirty);
    assert(groups.begin == 0 && groups.end == 293);
    for (int row = 0; row < HEIGHT; ++row) {
        source[row * pitch + (row % 2 ? WIDTH * 4 - 1 : 0)] ^= 0x77;
        dirty = update_rows(shadow, source, pitch, 0);
        assert(dirty.begin >= TOP && dirty.end <= TOP + VIEW);
        assert(ui_y(dirty.begin) == row && ui_y(dirty.end - 1) == row);
        groups = row_groups(dirty);
        assert(groups.begin * 8 <= dirty.begin && (groups.begin + 1) * 8 > dirty.begin);
        assert(groups.end * 8 >= dirty.end && (groups.end - 1) * 8 < dirty.end);
        for (int y = TOP; y < TOP + VIEW; ++y) {
            int shader_y = ((2 * (y - 209) + 1) * 854) / 3844;
            assert((shader_y == row) == (dirty.begin <= y && y < dirty.end));
            if (shader_y == row)
                assert(groups.begin <= y / 8 && y / 8 < groups.end);
        }
        if (pitch > WIDTH * 4)
            source[row * pitch + WIDTH * 4] ^= 0xff;
        dirty = update_rows(shadow, source, pitch, 0);
        assert(!dirty.begin && !dirty.end);
    }
    source[0] ^= 1;
    source[(HEIGHT - 1) * pitch] ^= 2;
    dirty = update_rows(shadow, source, pitch, 0);
    assert(dirty.begin == TOP && dirty.end == H - TOP);
    for (int i = 0; i < HEIGHT; ++i)
        assert(!memcmp(shadow + i * WIDTH * 4, source + i * pitch, WIDTH * 4));
}

int main(void) {
    for (int y = 0; y <= H; ++y)
        assert(row_groups((struct rows){y, y}).end == 0);
    compare_rows(WIDTH * 4);
    compare_rows(WIDTH * 4 + 1);
    compare_rows(WIDTH * 4 + 16);
    long phase = 0, now = 100;
    for (int i = 0; i < 60 * 1800; ++i) {
        long due = frame_deadline(&phase, now);
        assert(due - now == 16 || due - now == 17);
        now = due;
    }
    assert(now == 1800100);
    now += 85;
    assert(frame_deadline(&phase, now) == now + 17);
    return 0;
}
