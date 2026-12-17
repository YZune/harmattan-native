/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <errno.h>
#include "../contacts.h"

static struct action actions[16];
static int events, live;

static void input_report(struct contacts *slots, struct touch *t, int enabled) {
    actions[events++] = sync_panel(slots, t, enabled, WM_EDGES);
    live = slots->live;
}

#include "../companion_touch.h"

int main(void) {
    struct pointer_state state = {0};
    struct touch finger = {0};
    struct pointer_message on = {POINTER_ON, 0, {0}}, off = {0};
    struct pointer_message down = {POINTER_DOWN, 1, {200, 20}};
    struct pointer_message move = {POINTER_MOVE, 1, {200, 530}};
    struct pointer_message up = {POINTER_UP, 0, {0}}, hold = {POINTER_HOLD, 0, {0}};
    assert(pointer_apply(&state, &finger, &down, 0, 1) == EACCES);
    assert(pointer_apply(&state, &finger, &on, 0, 0) == EBUSY);
    assert(!pointer_apply(&state, &finger, &on, 0, 1));
    assert(pointer_apply(&state, &finger, &move, 1, 1) == EINVAL);
    assert(!pointer_apply(&state, &finger, &down, 1, 1));
    assert(finger.state == MARGIN && actions[0].kind == NONE);
    assert(!pointer_apply(&state, &finger, &move, 20, 1));
    assert(actions[1].kind == DOWN && actions[1].y == TOP);
    assert(!pointer_apply(&state, &finger, &hold, 420, 1));
    assert(pointer_apply(&state, &finger, &hold, 880, 1) == EBUSY);
    pointer_stop(&state, &finger);
    assert(events == 3 && actions[2].kind == UP && finger.state == IDLE);
    assert(pointer_apply(&state, &finger, &down, 900, 1) == EACCES);
    assert(!pointer_apply(&state, &finger, &on, 901, 1));
    down = (struct pointer_message){POINTER_DOWN, 2, {200, 500, 700, 1500}};
    assert(!pointer_apply(&state, &finger, &down, 910, 1));
    assert(live == 2 && actions[3].kind == DOWN && state.slots.active[1].id == 1);
    assert(pointer_apply(&state, &finger, &move, 911, 1) == EINVAL);
    move = (struct pointer_message){POINTER_MOVE, 2, {200, 500, 600, 1200}};
    assert(!pointer_apply(&state, &finger, &move, 920, 1));
    assert(live == 2 && actions[4].kind == MOVE);
    assert(!pointer_apply(&state, &finger, &up, 930, 1));
    assert(!live && actions[5].kind == UP);
    down.xy[2] = W;
    assert(pointer_apply(&state, &finger, &down, 940, 1) == EINVAL);
    down.xy[2] = 710;
    assert(!pointer_apply(&state, &finger, &down, 950, 1));
    assert(!pointer_apply(&state, &finger, &off, 960, 0));
    assert(!state.enabled && !live && actions[7].kind == UP);
    assert(pointer_apply(&state, &finger, &move, 970, 1) == EACCES);
}
