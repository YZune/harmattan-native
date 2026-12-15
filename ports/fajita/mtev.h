/* Translate one type B report for PR1.3 mtev. A type A report lists
 * every active contact, including those with unchanged coordinates. */
#include "contacts.h"

static int panel_contact(const struct contacts *c, struct action a) {
    /* Reuse the complete last report when the final finger lifts.
     * mtev requires the button release in its own SYN_REPORT. */
    static struct input_event frame[3 + MTEV_LIMIT * 5 + 1 + 2];
    static int count;
    int start = a.kind == DOWN;
    if (a.kind == UP) {
        if (!count)
            return 0;
        frame[count++] = (struct input_event){.type = EV_KEY, .code = BTN_TOUCH, .value = 0};
        frame[count++] = (struct input_event){.type = EV_SYN, .code = SYN_REPORT};
        ssize_t len = (count - 3) * sizeof *frame;
        count = 0;
        return write(PANEL_FD, frame + 3, len) == len;
    }
    if (!c || c->live < 1 || c->live > MTEV_LIMIT || start != !count || (!start && a.kind != MOVE))
        return 0;
    int x = ui_y(a.y), y = WIDTH - 1 - ui_x(a.x);
    count = 0;
    frame[count++] = (struct input_event){.type = EV_KEY, .code = BTN_TOUCH, .value = 1};
    frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_X, .value = x};
    frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_Y, .value = y};
    for (int i = 0; i < c->live; ++i) {
        const struct mt_contact *contact = &c->active[i];
        if (i) {
            const struct point *p = &c->slot[contact->slot];
            x = ui_y(p->y);
            y = WIDTH - 1 - ui_x(p->x);
        }
        frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_MT_POSITION_X, .value = x};
        frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_MT_POSITION_Y, .value = y};
        frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_MT_TOUCH_MAJOR, .value = 1};
        frame[count++] = (struct input_event){.type = EV_ABS, .code = ABS_MT_TRACKING_ID, .value = contact->id};
        frame[count++] = (struct input_event){.type = EV_SYN, .code = SYN_MT_REPORT};
    }
    frame[count++] = (struct input_event){.type = EV_SYN, .code = SYN_REPORT};
    int first = !start;
    ssize_t len = (count - first) * sizeof *frame;
    return write(PANEL_FD, frame + first, len) == len;
}
