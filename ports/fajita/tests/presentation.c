#include <assert.h>
#define WITH_HARDWARE 1
#include "../presentation.h"
#include "../source_cache.h"
#include "../pan_watch.h"
#include "../edge_watch.h"
#include "../sound_probe.h"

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
    static const unsigned char dark[WIDTH * 4];
    memset(shadow, 0x55, sizeof shadow);
    dirty = update_rows(shadow, dark, 0, 0);
    assert(dirty.begin == TOP && dirty.end == H - TOP);
    for (int i = 0; i < HEIGHT; ++i)
        assert(!memcmp(shadow + i * WIDTH * 4, dark, WIDTH * 4));
    dirty = update_rows(shadow, dark, 0, 0);
    assert(!dirty.begin && !dirty.end);
    update_rows(shadow, source, pitch, 0);
    for (int i = 0; i < HEIGHT; ++i)
        assert(!memcmp(shadow + i * WIDTH * 4, source + i * pitch, WIDTH * 4));
}

static void mapped_sources(void) {
    static unsigned char inputs[3][SURFACE_BYTES], expected[SURFACE_BYTES], dark[WIDTH * 4];
    unsigned next = 0;
    for (int i = 0; i < 40; ++i) {
        unsigned char *target = inputs[next];
        assert(target != previous);
        memcpy(target, expected, SURFACE_BYTES);
        if (i % 4)
            target[(i * 127093) % SURFACE_BYTES] ^= 1;
        int forced = i == 8;
        struct rows want = update_rows(expected, target, WIDTH * 4, forced);
        struct rows got = remember_source(target, WIDTH * 4, forced, target);
        assert(got.begin == want.begin && got.end == want.end);
        if (got.end) {
            assert(previous == target);
            next = (next + 1) % 3;
        } else {
            /* An overlay can invalidate a read before it is accepted. */
            memset(target, 0xf0, SURFACE_BYTES);
        }
        if (i % 7 == 1) {
            preserve_source();
            memset(target, 0x22, SURFACE_BYTES);
        }
        assert(!memcmp(previous, expected, SURFACE_BYTES));
        if (i == 15) {
            struct rows blank = remember_source(dark, 0, 0, inputs[next]);
            assert(blank.end && previous == saved_source);
            memset(expected, 0, SURFACE_BYTES);
            assert(!memcmp(previous, expected, SURFACE_BYTES));
        }
    }
    /* Recovery on a conventional packed image after the GPU stops. */
    source[33] = 42;
    remember_source(source, WIDTH * 4, 0, NULL);
    assert(previous == saved_source && !memcmp(previous, source, SURFACE_BYTES));
}

static void alternating_pages(void) {
    struct rows prior = {0, H};
    struct rows all = page_rows(&prior, (struct rows){500, 530});
    assert(!all.begin && all.end == H);
    struct rows idle = page_rows(&prior, (struct rows){0, 0});
    assert(!idle.begin && !idle.end && prior.begin == 500 && prior.end == 530);
    struct rows pair = page_rows(&prior, (struct rows){30, 80});
    assert(pair.begin == 30 && pair.end == 530);
    pair = page_rows(&prior, (struct rows){77, 98});
    assert(pair.begin == 30 && pair.end == 98);
    pair = page_rows(&prior, (struct rows){0, H});
    assert(pair.begin == 0 && pair.end == H);
    pair = page_rows(&prior, (struct rows){H-1, H});
    assert(pair.begin == 0 && pair.end == H);
    pair = page_rows(&prior, (struct rows){H-2, H-1});
    assert(pair.begin == H-2 && pair.end == H);
    prior = (struct rows){0, 0};
    pair = page_rows(&prior, (struct rows){320, 321});
    assert(pair.begin == 320 && pair.end == 321);
}

static void moving_ink(void) {
    // A tiny 1x change may coincide with a larger change in refinement.
    // Cover both positions, including when a page reverts to stock.
    struct rows previous = {row_boundary(60), row_boundary(132)};
    struct rows next = {row_boundary(500), row_boundary(591)};
    struct rows delta = {row_boundary(230), row_boundary(236)};
    struct rows change = include_ink(include_ink(delta, previous), next);
    assert(change.begin == previous.begin && change.end == next.end);
    struct rows missed = {0, 0};
    struct rows painted = page_rows(&missed, change);
    assert(painted.begin == previous.begin && painted.end == next.end);
    painted = page_rows(&missed, include_ink(delta, next));
    assert(painted.begin == previous.begin && painted.end == next.end);
    painted = page_rows(&missed, delta);
    assert(painted.begin == delta.begin && painted.end == next.end);
    painted = page_rows(&missed, delta);
    assert(painted.begin == delta.begin && painted.end == delta.end);
    struct rows full = include_ink((struct rows){0, H}, next);
    assert(!full.begin && full.end == H);
}

static void rigid_pan(void) {
    static struct pan_watch pan;
    for (unsigned i = 0; i < SURFACE_BYTES; ++i)
        pan.home[i] = (i*123u + i/7) % 251;
    for (int dx = -350; dx <= 350; dx += 50) {
        memset(shadow, 0, sizeof shadow);
        for (int y = 36; y < HEIGHT; ++y) {
            unsigned n = y*WIDTH;
            memcpy(shadow + 4*(n + (dx > 0 ? dx : 0)),
                   pan.home + 4*(n + (dx < 0 ? -dx : 0)), 4*(WIDTH-abs(dx)));
        }
        pan_observe(&pan, shadow);
        assert(pan.last == dx);
        shadow[4*((HEIGHT-1)*WIDTH + (dx > 0 ? dx : 0))] ^= 1;
        pan_observe(&pan, shadow);
    }
    assert(pan.frames == 30 && pan.positions == 15 && pan.splits == 15);
    assert(pan.left == -350 && pan.right == 350 && pan.jump == 350);
}

static void scrollbar_mask(void) {
    static unsigned char home[WIDTH * 4], moving[WIDTH * 4];
    for (unsigned i = 0; i < sizeof home; ++i) {
        home[i] = (unsigned char)(i*31u + 7u);
        moving[i] = home[i];
    }
    /* All non-mask content matches for each translation direction. */
    assert(pan_row(home, moving, 380, 100, 0));
    assert(pan_row(home, moving, 430, 0, 50));
    /* Appearing, disappearing and semi-transparent scrollbar pixels are
     * ignored only inside the verified ten-column range. */
    for (int offset = 0; offset < 10; ++offset) {
        int start = 470 - 100 + offset;
        unsigned char old = moving[start*4];
        moving[start*4] = 0;
        moving[start*4+3] = 0x80;
        assert(pan_row(home, moving, 380, 100, 0));
        moving[start*4] = (unsigned char)(old ^ 0xff);
        assert(pan_row(home, moving, 380, 100, 0));
        moving[start*4] = old;
        moving[start*4+3] = home[start*4+3];
        assert(pan_row(home, moving, 380, 100, 0));
    }
    /* Adjacent static columns on both sides remain strict. */
    int start = 470 - 100;
    moving[(start - 1)*4] ^= 1;
    assert(!pan_row(home, moving, 380, 100, 0));
    moving[(start - 1)*4] ^= 1;
    /* Right-shift mask uses the moving-page columns. */
    int rstart = 470 - 50;
    moving[rstart*4] ^= 1;
    assert(pan_row(home, moving, 430, 0, 50));
    moving[rstart*4] ^= 1;
    moving[(rstart - 1)*4] ^= 1;
    assert(!pan_row(home, moving, 430, 0, 50));
    moving[(rstart - 1)*4] ^= 1;
    /* Clamping when the compared region ends before the mask. */
    assert(pan_row(home, moving, 200, 0, 0));
    moving[199*4] ^= 1;
    assert(!pan_row(home, moving, 200, 0, 0));
    moving[199*4] ^= 1;
}

static void edge_content(void) {
    const int axes[][2] = {{-1, 0}, {1, 0}, {0, -1}, {0, 1}};
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x)
            memset(source + (y*WIDTH+x)*4, 1 + (x/11 + (y/13)*31)%251, 4);
    for (unsigned i = 0; i < 4; ++i) {
        struct edge_watch edge;
        int dx = axes[i][0], dy = axes[i][1];
        edge_begin(&edge, source, dx, dy, 1);
        assert(edge.count > 300 && edge_coverage(&edge, source) == 1000);
        memset(shadow, 0, sizeof shadow);
        assert(!edge_coverage(&edge, shadow));
        for (int n = 1; n <= EDGE_RANGE; n += 43) {
            int x = n*dx, y = n*dy;
            memset(shadow, 0, sizeof shadow);
            for (int j = 36; j < HEIGHT; ++j)
                if (j+y >= 36 && j+y < HEIGHT)
                    memcpy(shadow + ((j+y)*WIDTH + (x > 0 ? x : 0))*4,
                           source + (j*WIDTH + (x < 0 ? -x : 0))*4, (WIDTH-abs(x))*4);
            assert(edge_coverage(&edge, shadow) == 1000);
            memset(shadow + 330*WIDTH*4, 0, 180*WIDTH*4);
            assert(edge_coverage(&edge, shadow) < 900);
        }
    }
    memset(source, 0, sizeof source);
    memset(shadow, 0, sizeof shadow);
}

static void sound_slider(void) {
    enum { pitch = 4352 };
    static unsigned char image[pitch*H];
    for (int x = 0; x <= 16; x += 16) {
        struct sound_probe probe = {0};
        memset(image, 0, sizeof image);
        assert(!sound_target(&probe, 4000, image, pitch));
        for (int row = 208; row < 232; ++row) {
            for (int col = 0; col < 448; ++col) {
                uint32_t color = col < 90 ? 0xffcc09ba : 0xff323232;
                memcpy(image+pitch*panel_y(row)+4*panel_x(x+col), &color, 4);
            }
        }
        assert(!sound_target(&probe, 4100, image, pitch));
        assert(probe.inset == x);
        assert(!sound_target(&probe, 4300, image, pitch));
        /* Transient page, moved by one pixel, or a stale level. */
        unsigned char *edge = image+pitch*panel_y(216)+4*panel_x(x+90);
        *edge ^= 0x80;
        assert(!sound_target(&probe, 4360, image, pitch) && !probe.stable);
        *edge ^= 0x80;
        assert(!sound_target(&probe, 4430, image, pitch));
        assert(sound_target(&probe, 4700, image, pitch) == 1);
        assert(sound_target(&probe, 6001, image, pitch) == -1);
        assert(sound_target(&probe, 6001, NULL, pitch) == -1);
        memset(&probe, 0, sizeof probe);
        assert(!sound_target(&probe, 900, image, pitch));
        assert(!sound_target(&probe, 1200, image, pitch));
        assert(sound_target(&probe, 4000, image, pitch) == 1);
    }
}

static void drag_after_late_flip(void) {
    /* The next read would be 14.67 ms ahead of the next available
     * page. Recover in small steps, then hold an exact 60 Hz phase. */
    long now = 5000, phase = 0;
    long late = 4998000;
    for (int i = 0; i < 63; ++i) {
        long last = late + i * 1000000L / 60;
        long due = frame_deadline(&phase, now, last, 2, 0);
        assert(due - now >= 16 && due - now <= 21);
        if (i == 0)
            assert(due == 5021);
        else {
            long ahead = last + 33333 - due * 1000;
            assert(ahead >= 7000 && ahead <= 8000);
        }
        now = due;
    }
    assert(now == 6057);
    /* A drained queue, stale flip or long stall cannot create a burst. */
    assert(frame_deadline(&phase, now, 0, 0, 0) == 6074);
    assert(frame_deadline(&phase, 6074, late, 2, 0) == 6090);
    assert(frame_deadline(&phase, 6500, late, 2, 0) == 6517);
}

static void home_drag_budget(void) {
    const long now = 5000, base = now * 60;
    long phase = 0;
    /* One pending page, late start. Keep the 15 ms lower bound even
     * when the previous flip would suggest a much earlier deadline. */
    assert(frame_deadline(&phase, now, 4992000, 1, 1) == 5015);
    assert(phase == base + 15 * 60);
    phase = base + 45;
    assert(frame_deadline(&phase, now, 4992000, 1, 1) == 5016);
    assert(phase == base + 45 + 1000 - 2 * 60);
    phase = base - 3 * 60;
    assert(frame_deadline(&phase, now, 4992000, 1, 1) == 5014);
    assert(phase == base - 3 * 60 + 1000);
    phase = 0;
    assert(frame_deadline(&phase, now, 4998500, 1, 1) == 5016);
    assert(phase == 4998500L * 60 / 1000 + 2000 - 16 * 60);

    /* A full Home queue can wait closer to the next completion. */
    phase = 0;
    assert(frame_deadline(&phase, now, 4989000, 2, 1) == 5019);
    phase = 0;
    assert(frame_deadline(&phase, now, 4989000, 2, 0) == 5017);
    phase = 0;
    assert(frame_deadline(&phase, now, 4999000, 2, 1) == 5021);

    /* Early, stale, missing or future timestamps do not advance a read.
     * Neither do an empty queue and an ordinary application drag. */
    const long inactive[] = {5000000, 4983333, 0, 5000001};
    for (unsigned i = 0; i < sizeof inactive / sizeof inactive[0]; ++i) {
        phase = 0;
        assert(frame_deadline(&phase, now, inactive[i], 1, 1) == 5017 && phase == base + 1000);
    }
    phase = 0;
    assert(frame_deadline(&phase, now, 4992000, 0, 1) == 5017);
    phase = 0;
    assert(frame_deadline(&phase, now, 4992000, 1, 0) == 5017);
}

int main(void) {
    drag_after_late_flip();
    home_drag_budget();
    sound_slider();
    edge_content();
    scrollbar_mask();
    rigid_pan();
    mapped_sources();
    alternating_pages();
    moving_ink();
    for (int y = 0; y <= H; ++y)
        assert(row_groups((struct rows){y, y}).end == 0);
    compare_rows(WIDTH * 4);
    compare_rows(WIDTH * 4 + 1);
    compare_rows(WIDTH * 4 + 16);
    long phase = 0, now = 100;
    for (int i = 0; i < 60 * 1800; ++i) {
        long due = frame_deadline(&phase, now, 0, 0, 0);
        assert(due - now == 16 || due - now == 17);
        now = due;
    }
    assert(now == 1800100);
    now += 85;
    assert(frame_deadline(&phase, now, 0, 0, 0) == now + 17);
    /* A full and a partially retired queue describe the same next
     * display opportunity. There must be no phase drift at either depth. */
    for (int depth = 1; depth <= 2; ++depth) {
        phase = 0;
        now = 5000;
        for (int i = 0; i < 60 * 1800; ++i) {
            long flip = 4999000 + (i+1-depth)*1000000L/60;
            long due = direct_deadline(&phase, now, now*1000 + 2000, flip, depth);
            long ahead = flip + (depth+1)*1000000L/60 - due*1000;
            assert(due-now >= 15 && due-now <= 19);
            if (i > 3)
                assert(ahead >= 12999 && ahead <= 14000);
            now = due;
        }
        assert(now == 1805002);
    }
    return 0;
}
