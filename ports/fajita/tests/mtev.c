/* Inspect complete reports without /dev/uinput or a particular host ABI. */
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

enum { PANEL_FD = 90, EV_KEY, EV_ABS, EV_SYN, BTN_TOUCH, ABS_X, ABS_Y, ABS_MT_POSITION_X,
       ABS_MT_POSITION_Y, ABS_MT_TOUCH_MAJOR, ABS_MT_TRACKING_ID, SYN_MT_REPORT, SYN_REPORT };
struct input_event { unsigned type, code; int value; };
static int truncated;
static struct input_event sent[16];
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

static void point(int x, int y, int active) {
    if (active) {
        event(EV_ABS, ABS_X, x);
        event(EV_ABS, ABS_Y, y);
    }
    event(EV_ABS, ABS_MT_POSITION_X, x);
    event(EV_ABS, ABS_MT_POSITION_Y, y);
    event(EV_ABS, ABS_MT_TOUCH_MAJOR, 1);
    event(EV_ABS, ABS_MT_TRACKING_ID, 0);
    event(EV_SYN, SYN_MT_REPORT, 0);
    event(EV_SYN, SYN_REPORT, 0);
}

int main(void) {
    assert(panel_contact(0, 479, 1, 1));
    event(EV_KEY, BTN_TOUCH, 1);
    point(0, 479, 1);
    assert(panel_contact(480, 291, 0, 1));
    point(480, 291, 1);
    /* An evdev lift has no reliable new position. */
    assert(panel_contact(-1, -1, 0, 0));
    point(480, 291, 0);
    event(EV_KEY, BTN_TOUCH, 0);
    event(EV_SYN, SYN_REPORT, 0);
    assert(cursor == count);
    truncated = 1;
    assert(!panel_contact(853, 0, 1, 1));
    puts("PASS Nokia mtev contact reports");
}
