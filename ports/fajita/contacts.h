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

/* Initialize before use. The display thread supplies evdev coordinates
 * and resync snapshots, and borrows the active IDs only until the next report. */
_Static_assert(sizeof(struct point) == 12 && sizeof(struct mt_contact) == 8 &&
               sizeof(struct contacts) == 460 && _Alignof(struct contacts) == 4,
               "Rust contact layout");
int init_contacts(struct contacts *, int count, int current);
int select_slot(struct contacts *, int slot);
void tracking_id(struct contacts *, int id);
struct action sync_contacts(struct contacts *, struct touch *, int enabled, int edges);
struct action sync_panel(struct contacts *, struct touch *, int enabled, int edges);

#endif
