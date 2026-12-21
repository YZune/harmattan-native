/* Verify the complete type A stream, independent of /dev/uinput or host ABI. */
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

enum { PANEL_FD = 90, EV_KEY, EV_ABS, EV_SYN, BTN_TOUCH, ABS_X, ABS_Y, ABS_MT_POSITION_X,
       ABS_MT_POSITION_Y, ABS_MT_TOUCH_MAJOR, ABS_MT_TRACKING_ID, SYN_MT_REPORT, SYN_REPORT };
struct input_event { unsigned type, code; int value; };
static int truncated;
static struct input_event sent[36];
static int count, cursor;

static ssize_t send_report(int fd, const void *data, size_t len) {
    assert(fd == PANEL_FD && cursor == count && len <= sizeof sent && len % sizeof *sent == 0);
    count = len / sizeof *sent;
    cursor = 0;
    for (int i = 0; i < count; ++i)
        sent[i] = ((const struct input_event *)data)[i];
    return len - truncated;
}
#define write send_report
#include "../mtev.h"
#undef write

static void event(unsigned type, unsigned code, int value) {
    assert(cursor < count);
    struct input_event e = sent[cursor++];
    assert(e.type == type && e.code == code && e.value == value);
}

static void point(int x, int y, int id) {
    event(EV_ABS, ABS_MT_POSITION_X, x);
    event(EV_ABS, ABS_MT_POSITION_Y, y);
    event(EV_ABS, ABS_MT_TOUCH_MAJOR, 1);
    event(EV_ABS, ABS_MT_TRACKING_ID, id);
    event(EV_SYN, SYN_MT_REPORT, 0);
}

static void primary(int x, int y, int id) {
    event(EV_ABS, ABS_X, x);
    event(EV_ABS, ABS_Y, y);
    point(x, y, id);
}

static void end(int release) {
    event(EV_SYN, SYN_REPORT, 0);
    if (release) {
        event(EV_KEY, BTN_TOUCH, 0);
        event(EV_SYN, SYN_REPORT, 0);
    }
    assert(cursor == count);
}

static struct contacts input;
static struct touch t;
static void finger(int slot, int id, int x, int y) {
    assert(select_slot(&input, slot));
    tracking_id(&input, id);
    input.slot[slot].x = panel_x(x);
    input.slot[slot].y = panel_y(y);
}
static void lift(int slot) {
    assert(select_slot(&input, slot));
    tracking_id(&input, -1);
}
static void report(enum event_kind kind) {
    struct action a = sync_panel(&input, &t, 1, WM_EDGES);
    assert(a.kind == kind);
    if (kind != NONE)
        assert(panel_contact(&input, a) == !truncated);
}

static void check_mapping(void) {
    /* Compare Rust's rotated mtev coordinates with the exact C display
     * scaler at every physical X and Y, including both viewport edges. */
    assert(init_contacts(&input, 1, 0));
    tracking_id(&input, 9);
    for (int i = 0; i < VIEW; ++i) {
        int x = i % W, y = TOP + i;
        input.slot[0].x = x;
        input.slot[0].y = y;
        report(i ? MOVE : DOWN);
        if (!i)
            event(EV_KEY, BTN_TOUCH, 1);
        primary(ui_y(y), WIDTH - 1 - ui_x(x), 0);
        end(0);
    }
    lift(0);
    report(UP);
    point(HEIGHT - 1, WIDTH - 1 - ui_x((VIEW - 1) % W), 0);
    end(1);
}

/* The two Motion strokes update slot 8 before slot 3. mtev must see
 * slot 3 first, including the final report after both axes are cleared. */
static void check_pinch(int x, int y, int dx, int dy) {
    for (int i = 0; i <= 20; ++i) {
        int u = x + dx * i / 20, v = y + dy * i / 20;
        finger(8, 4097, u, v);
        finger(3, 4098, WIDTH - u, HEIGHT - v);
        report(i ? MOVE : DOWN);
        if (!i)
            event(EV_KEY, BTN_TOUCH, 1);
        primary(HEIGHT - v, u - 1, 0);
        point(v, WIDTH - 1 - u, 1);
        end(0);
    }
    lift(3);
    lift(8);
    input.slot[3].x = input.slot[3].y = 0;
    input.slot[8].x = input.slot[8].y = 0;
    report(UP);
    point(HEIGHT - (y + dy), x + dx - 1, 0);
    point(y + dy, WIDTH - 1 - (x + dx), 1);
    end(1);
    assert(!input.live && t.state == IDLE);
}

int main(void) {
    check_mapping();
    assert(init_contacts(&input, 10, 8));
    check_pinch(115, 128, 105, 249);
    check_pinch(220, 377, -105, -249);
    finger(8, 42000, 0, 0);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(0, 479, 0);
    end(0);
    finger(8, 42000, 188, 480);
    report(MOVE);
    primary(480, 291, 0);
    end(0);
    report(NONE);
    finger(3, 8100, 333, 712);
    report(MOVE);
    primary(480, 291, 0);
    point(712, 146, 1);
    end(0);
    finger(3, 8100, 334, 750);
    report(MOVE);
    primary(480, 291, 0);
    point(750, 145, 1);
    end(0);
    /* Primary lift and new contact in one batch. Keep the surviving
     * finger's ID. The newborn must not inherit the lifted ID. */
    lift(8);
    finger(1, 63009, 479, 853);
    report(MOVE);
    primary(750, 145, 1);
    point(853, 0, 2);
    end(0);
    lift(1);
    report(MOVE);
    primary(750, 145, 1);
    end(0);
    /* Last lift has no usable new coordinates. */
    lift(3);
    report(UP);
    point(750, 145, 1);
    end(1);
    assert(input.primary == -1 && !input.ignore && t.state == IDLE);

    /* mtev reads six five-valuator groups. Ignore further fingers until
     * they lift, even after an earlier group becomes available. */
    for (int i = 0; i < 8; ++i)
        finger(i, 30000 + i, 150 + i, 360 + i);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(360, 329, 0);
    for (int i = 1; i < 6; ++i)
        point(360 + i, 329 - i, i);
    end(0);
    lift(4);
    report(MOVE);
    primary(360, 329, 0);
    for (int i = 1; i < 6; ++i)
        if (i != 4)
            point(360 + i, 329 - i, i);
    end(0);
    for (int i = 0; i < 6; ++i)
        lift(i);
    report(UP);
    for (int i = 0; i < 6; ++i)
        if (i != 4)
            point(360 + i, 329 - i, i);
    end(1);
    assert(input.ignore);
    report(NONE);
    lift(6);
    lift(7);
    report(NONE);
    assert(!input.ignore && t.state == IDLE);

    /* A held slot on resume and a replacement cannot start a stroke. */
    finger(9, 101, 133, 491);
    assert(sync_panel(&input, &t, 0, WM_EDGES).kind == NONE);
    report(NONE);
    lift(9);
    report(NONE);
    finger(9, 102, 133, 491);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(491, 346, 0);
    end(0);
    lift(9);
    finger(9, 103, 200, 419);
    report(UP);
    point(491, 346, 0);
    end(1);
    lift(9);
    report(NONE);

    /* Replace a tracking ID without an intervening -1, then lose the
     * original primary to the letterbox. Neither may disturb the survivor. */
    assert(init_contacts(&input, SLOT_CAP, 31));
    finger(31, 1200, 41, 82);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(82, 438, 0);
    end(0);
    finger(2, 1201, 210, 30);
    report(MOVE);
    primary(82, 438, 0);
    point(30, 269, 1);
    end(0);
    finger(2, 1202, 250, 42);
    report(MOVE);
    primary(82, 438, 0);
    point(42, 229, 2);
    end(0);
    input.slot[31].y = TOP-1;
    report(MOVE);
    primary(42, 229, 2);
    end(0);
    input.slot[31].y = TOP+200;
    finger(3, 4121, 64, 433);
    input.slot[3].y = H-1;
    report(NONE);
    input.slot[3].y = TOP+30;
    report(NONE);
    lift(3);
    lift(31);
    report(NONE);
    /* Two slots with the same tracking ID cannot form a valid report. */
    finger(3, 1202, 365, 315);
    report(UP);
    point(42, 229, 2);
    end(1);
    lift(3);
    report(NONE);
    lift(2);
    report(NONE);
    assert(t.state == IDLE && !input.live && !input.ignore);

    /* A second finger at the centre is not the continuation of an
     * unreported contact that started in the black margin. */
    finger(9, 1301, 50, 0);
    input.slot[9].y = TOP-10;
    report(NONE);
    assert(t.state == MARGIN);
    finger(4, 1302, 235, 418);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(418, 244, 0);
    end(0);
    lift(9);
    report(NONE);
    lift(4);
    report(UP);
    point(418, 244, 0);
    end(1);

    /* SYN_DROPPED ends the complete previous report before read_slots()
     * rebuilds the slot state. Fingers still held at resync must lift. */
    finger(0, 1490, 132, 380);
    finger(8, 1491, 384, 471);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(380, 347, 0);
    point(471, 95, 1);
    end(0);
    assert(panel_contact(NULL, cancel_touch(&t)));
    point(380, 347, 0);
    point(471, 95, 1);
    end(1);
    assert(init_contacts(&input, 10, 8));
    input.slot[8] = (struct point){1491, panel_x(384), panel_y(471)};
    input.ignore = 1;
    report(NONE);
    lift(8);
    report(NONE);
    assert(t.state == IDLE && !input.ignore);

    /* The largest frame must survive rejected calls unmodified. On sync
     * loss there are no current slots to read. Repeat all six positions. */
    assert(!panel_contact(NULL, (struct action){UP, 0, 0}));
    assert(!panel_contact(NULL, (struct action){DOWN, 0, TOP}));
    assert(!panel_contact(&input, (struct action){MOVE, 0, TOP}));
    for (int i = 0; i < MTEV_LIMIT; ++i)
        finger(i, 100 + i, i, 200 + i);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(200, 479, 0);
    for (int i = 1; i < MTEV_LIMIT; ++i)
        point(200 + i, 479 - i, i);
    end(0);
    assert(!panel_contact(&input, (struct action){DOWN, 0, TOP}));
    assert(!panel_contact(&input, (struct action){NONE, 0, TOP}));
    input.live = MTEV_LIMIT + 1;
    assert(!panel_contact(&input, (struct action){MOVE, 0, TOP}));
    assert(panel_contact(NULL, cancel_touch(&t)));
    for (int i = 0; i < MTEV_LIMIT; ++i)
        point(200 + i, 479 - i, i);
    end(1);
    assert(init_contacts(&input, 10, 0));
    report(NONE);

    truncated = 1;
    finger(0, 0, 42, 50);
    report(DOWN);
    event(EV_KEY, BTN_TOUCH, 1);
    primary(50, 437, 0);
    end(0);
    lift(0);
    report(UP);
    point(50, 437, 0);
    end(1);
    assert(!panel_contact(NULL, (struct action){UP, 0, 0}));
    puts("PASS Nokia mtev complete reports, stable IDs, partial lift, slot reuse and cancellation");
}
