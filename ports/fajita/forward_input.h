// SPDX-License-Identifier: GPL-2.0-or-later
/* The display thread owns the state. Callbacks are synchronous and must
 * not re-enter forwarding or retain the contact snapshot. */
#ifndef FAJITA_FORWARD_INPUT_H
#define FAJITA_FORWARD_INPUT_H
#include <stdbool.h>
#include "contacts.h"

struct lock_state;
struct launch_metrics;
struct forward_state {
    uint64_t origin;
    int64_t released;
    int32_t pressed, failed, edge;
};

struct forward_ops {
    int (*send)(const struct contacts *, struct action);
    long (*now)(void);
    void (*flush)(void);
    int (*target)(int x, int y, uint64_t *child); /* -1 unavailable, 0 client, 1 Swipe */
    int (*activity)(int gesture, int pressed);
    int (*button)(int down);
    void (*log_down)(uint64_t origin, int dy);
};

_Static_assert(sizeof(struct forward_state) == 32 && _Alignof(struct forward_state) == 8,
               "Rust forwarding state layout");
_Static_assert(sizeof(struct forward_ops) == 7 * sizeof(void *) && sizeof(long) == 8,
               "Rust forwarding callback layout");

/* Null contacts cancel the current input. A null lock selects the XTest probe. */
int32_t forward_input(struct forward_state *, struct contacts *, struct touch *, bool enabled,
                      struct lock_state *, bool can_leave, uint64_t front,
                      struct launch_metrics *, const struct forward_ops *);
uint64_t swipe_take_origin(struct forward_state *);
bool swipe_restored(struct forward_state *, const struct lock_state *, int64_t now);
#endif
