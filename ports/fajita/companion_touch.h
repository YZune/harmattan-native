/* SPDX-License-Identifier: GPL-2.0-only */
/* The companion sends positions, never a gesture or a window target.
 * Only the regular display thread calls input_report and owns finger. */
enum pointer_phase { POINTER_OFF, POINTER_ON, POINTER_DOWN, POINTER_MOVE, POINTER_UP, POINTER_HOLD };

struct pointer_message {
    uint32_t phase, count;
    uint16_t xy[4];
};

struct pointer_state {
    struct contacts slots;
    int enabled, count;
    long deadline;
};

static void pointer_lift(struct pointer_state *state, struct touch *finger) {
    if (!state->count)
        return;
    for (int i = 0; i < state->count; ++i) {
        select_slot(&state->slots, i);
        tracking_id(&state->slots, -1);
    }
    input_report(&state->slots, finger, 1);
    state->count = 0;
}

static void pointer_stop(struct pointer_state *state, struct touch *finger) {
    pointer_lift(state, finger);
    state->enabled = 0;
}

/* Do not let a delayed move restart a cancelled stroke or join it to
 * a real contact. A stationary long press needs regular keepalives. */
static int pointer_apply(struct pointer_state *state, struct touch *finger,
                         const struct pointer_message *msg, long now, int available) {
    unsigned phase = msg->phase, n = msg->count;
    if (phase > POINTER_HOLD || n > 2 || ((phase == POINTER_DOWN || phase == POINTER_MOVE) != (n != 0)))
        return EINVAL;
    if (phase == POINTER_OFF) {
        pointer_stop(state, finger);
        return 0;
    }
    if (!available || (state->count && now >= state->deadline))
        return EBUSY;
    if (phase == POINTER_ON) {
        if (state->count || finger->state != IDLE)
            return EBUSY;
        state->enabled = 1;
        return 0;
    }
    if (!state->enabled)
        return EACCES;
    if (phase == POINTER_UP) {
        pointer_lift(state, finger);
        return 0;
    }
    if (phase == POINTER_DOWN ? state->count || finger->state != IDLE :
        !state->count || (phase == POINTER_MOVE && n != (unsigned)state->count))
        return EINVAL;
    state->deadline = now + 450;
    if (phase == POINTER_HOLD)
        return 0;
    for (unsigned i = 0; i < n; ++i)
        if (msg->xy[2*i] >= W || msg->xy[2*i+1] >= H)
            return EINVAL;
    if (phase == POINTER_DOWN)
        init_contacts(&state->slots, 2, 0);
    for (unsigned i = 0; i < n; ++i) {
        select_slot(&state->slots, i);
        if (phase == POINTER_DOWN)
            tracking_id(&state->slots, i + 1);
        state->slots.slot[i].x = msg->xy[2*i];
        state->slots.slot[i].y = msg->xy[2*i+1];
    }
    state->count = n;
    input_report(&state->slots, finger, 1);
    return 0;
}
