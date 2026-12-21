/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef FAJITA_LOCK_STATE_H
#define FAJITA_LOCK_STATE_H
#include <stdbool.h>
#include <stddef.h>
#include "contacts.h"
#include "screen.h"

/* Private ARM64 display-thread ABI. The X observer supplies the sysuid
 * window and Swipe callback. The service supplies mode and timeout. */
enum lock_phase { UNLOCKED, OPENING, LOCKED, CLOSING };
struct taps {
    long down, last;
    int x, y;
};
struct lock_state {
    unsigned long window;
    long changed, unmapped;
    struct taps taps;
    enum lock_phase phase;
    int service, delay, first;
    int dim, standby, switching;
    unsigned opens, closes;
    int callback;
};
enum lock_update {
    LOCK_WAIT, LOCK_VISIBLE, LOCK_STANDBY, LOCK_DESKTOP,
    LOCK_UNMAPPED_TIMEOUT, LOCK_SURFACE_TIMEOUT, LOCK_STANDBY_TIMEOUT
};
_Static_assert(sizeof(struct lock_state) == 88 && _Alignof(struct lock_state) == 8 &&
               offsetof(struct lock_state, taps) == 24 && offsetof(struct lock_state, phase) == 48 &&
               sizeof(enum lock_phase) == 4 && sizeof(enum lock_update) == 4, "Rust lock layout");
_Static_assert(SCREEN_ON == 2 && SCREEN_OFF == 3 && SCREEN_READY == 4 && SCREEN_DIMMED == 5 &&
               SCREEN_AWAKE == 6 && SCREEN_LOW == 8 && SCREEN_BRIGHT == 9, "Rust screen events");

void lock_notify(struct lock_state *, unsigned char event, long now, int *wake);
enum lock_update lock_poll(struct lock_state *, long now, bool ready, int *wake);
bool lock_ready(const struct lock_state *);
struct action sync_desktop(struct lock_state *, struct contacts *, struct touch *, bool enabled,
                           bool can_leave);
bool lock_press(struct lock_state *, struct touch *, unsigned long child, bool edge);
bool standby_contact(struct lock_state *, struct action, const struct touch *, long now);
struct action cancel_desktop(struct lock_state *, struct touch *);

#endif
