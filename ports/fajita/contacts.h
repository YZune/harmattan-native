/* Linux type-B contacts. Preserve per-slot axes across reports: evdev
 * sends changed values, not necessarily two new coordinates per press. */
#ifndef FAJITA_CONTACTS_H
#define FAJITA_CONTACTS_H
#include "touch.h"

enum { SLOT_CAP = 32 };
struct point {
    int id, x, y;
};
struct contacts {
    struct point slot[SLOT_CAP];
    int count, current, primary, ignore;
};

static inline int init_contacts(struct contacts *c, int count, int current) {
    if (count < 1 || count > SLOT_CAP || current < 0 || current >= count)
        return 0;
    c->count = count;
    c->current = current;
    c->primary = -1;
    c->ignore = 0;
    for (int i = 0; i < count; ++i)
        c->slot[i] = (struct point){-1, -1, -1};
    return 1;
}

static inline int select_slot(struct contacts *c, int slot) {
    if (slot < 0 || slot >= c->count)
        return 0;
    c->current = slot;
    return 1;
}

static inline void tracking_id(struct contacts *c, int id) {
    struct point *p = &c->slot[c->current];
    if (id >= 0 && id != p->id) {
        /* ID replacement and a second finger invalidate the ongoing drag,
         * including when both transitions occur within a single report. */
        if (p->id >= 0 || c->primary >= 0)
            c->ignore = 1;
        for (int i = 0; i < c->count; ++i)
            if (i != c->current && c->slot[i].id >= 0)
                c->ignore = 1;
    }
    p->id = id;
}

static inline struct action sync_contacts(struct contacts *c, struct touch *t, int enabled,
                                          int can_leave) {
    int slot = -1;
    for (int i = 0; i < c->count; ++i) {
        if (c->slot[i].id < 0)
            continue;
        if (slot >= 0 || !enabled)
            c->ignore = 1;
        slot = i;
    }
    if (slot < 0) {
        c->primary = -1;
        if (c->ignore) {
            c->ignore = 0;
            struct action result = cancel_touch(t);
            t->state = IDLE;
            return result;
        }
        return track(t, 0, 0, 0, can_leave);
    }
    if (c->ignore || (c->primary >= 0 && slot != c->primary)) {
        c->ignore = 1;
        return cancel_touch(t);
    }
    c->primary = slot;
    return track(t, 1, c->slot[slot].x, c->slot[slot].y, can_leave);
}
#endif
