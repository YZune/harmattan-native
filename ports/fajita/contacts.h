/* Linux type-B contacts. Preserve per-slot axes across reports: evdev
 * sends changed values, not necessarily two new coordinates per press. */
#ifndef FAJITA_CONTACTS_H
#define FAJITA_CONTACTS_H
#include "touch.h"

enum { SLOT_CAP = 32, MTEV_LIMIT = 6 };
struct point {
    int id, x, y;
};
struct mt_contact {
    int slot, id;
};
struct contacts {
    struct point slot[SLOT_CAP];
    /* Only the standby controller and isolated probes need to remember
     * an overlapping tap that ended before SYN_REPORT. */
    int count, current, primary, ignore, multiple;
    struct mt_contact active[MTEV_LIMIT];
    /* Slots considered for this tracking ID, including contacts that
     * began outside the viewport or could not be forwarded. */
    unsigned assigned;
    int live;
};

static inline int init_contacts(struct contacts *c, int count, int current) {
    if (count < 1 || count > SLOT_CAP || current < 0 || current >= count)
        return 0;
    *c = (struct contacts){0};
    c->count = count;
    c->current = current;
    c->primary = -1;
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
        if (p->id >= 0 || c->primary >= 0)
            c->multiple = 1;
        for (int i = 0; i < c->count; ++i) {
            if (i != c->current && c->slot[i].id >= 0) {
                c->multiple = 1;
                if (c->slot[i].id == id)
                    c->ignore = 1;
            }
        }
    }
    if (id != p->id)
        c->assigned &= ~(1u << c->current);
    p->id = id;
}

static inline struct action contact_end(struct contacts *c, struct touch *t, int edges) {
    c->live = c->multiple = 0;
    c->assigned = 0;
    c->primary = -1;
    if (!c->ignore)
        return track(t, 0, 0, 0, edges);
    c->ignore = 0;
    struct action result = cancel_touch(t);
    t->state = IDLE;
    return result;
}

/* Single contact only for standby and the isolated Xvfb hardware probes.
 * A second contact cancels even if it lifts within this same report. */
static inline struct action sync_contacts(struct contacts *c, struct touch *t, int enabled,
                                          int edges) {
    int slot = -1;
    if (c->multiple)
        c->ignore = 1;
    for (int i = 0; i < c->count; ++i) {
        if (c->slot[i].id < 0)
            continue;
        if (slot >= 0 || !enabled)
            c->ignore = 1;
        slot = i;
    }
    if (slot < 0)
        return contact_end(c, t, edges);
    if (c->ignore || (c->primary >= 0 && slot != c->primary)) {
        c->ignore = 1;
        return cancel_touch(t);
    }
    c->primary = slot;
    return track(t, 1, c->slot[slot].x, c->slot[slot].y, edges);
}

/* The six IDs understood by mtev are independent of evdev slots. Keep
 * surviving contacts in order and reserve lifted IDs through this report. */
static inline struct action sync_panel(struct contacts *c, struct touch *t, int enabled, int edges) {
    unsigned held = 0, visible = 0;
    for (int i = 0; i < c->count; ++i) {
        if (c->slot[i].id < 0)
            continue;
        held |= 1u << i;
        if (in_view(c->slot[i].x, c->slot[i].y))
            visible |= 1u << i;
    }
    if (!held)
        return contact_end(c, t, edges);
    if (!enabled || c->ignore) {
        c->ignore = 1;
        return cancel_touch(t);
    }
    /* A deferred margin press has sent nothing to X. If a different
     * finger lands in the viewport first, it must start at its actual
     * position, never at the other finger's edge. */
    if (t->state == MARGIN && c->live && (visible & ~c->assigned) &&
        !(visible & c->assigned & (1u << c->primary))) {
        t->state = IDLE;
        c->live = 0;
    }
    int old = c->live;
    unsigned used = 0;
    c->live = 0;
    for (int i = 0; i < old; ++i) {
        struct mt_contact p = c->active[i];
        used |= 1u << p.id;
        unsigned bit = 1u << p.slot;
        if ((c->assigned & bit) && ((visible & bit) || (!i && t->state == MARGIN)))
            c->active[c->live++] = p;
    }
    if (old && !c->live) {
        /* Never join two strokes across a slot replacement. */
        c->ignore = 1;
        return cancel_touch(t);
    }
    for (int i = 0; i < c->count; ++i) {
        if (!(held & ~c->assigned & (1u << i)))
            continue;
        /* Extra contacts outside the display or beyond the driver limit
         * must not appear later as new presses while still held. */
        c->assigned |= 1u << i;
        if (!(visible & (1u << i)) && (c->live || visible))
            continue;
        for (int id = 0; id < MTEV_LIMIT; ++id) {
            if (!(used & (1u << id))) {
                c->active[c->live++] = (struct mt_contact){i, id};
                used |= 1u << id;
                break;
            }
        }
    }
    c->primary = c->active[0].slot;
    const struct point *p = &c->slot[c->primary];
    struct action a = track(t, 1, p->x, p->y, edges);
    /* A stationary primary can accompany a moving or lifted contact. */
    if (t->state == FORWARD && a.kind == NONE && (old > 1 || c->live > 1))
        return (struct action){MOVE, p->x, p->y};
    return a;
}
#endif
