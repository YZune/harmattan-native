/* The Wi-Fi build also starts with the modem off. The only edge out of
 * RADIO_IDLE is the dedicated confirmation in Settings. A failed startup
 * cannot trigger a second attempt in the same kernel. */
#ifndef FAJITA_RADIO_H
#define FAJITA_RADIO_H
enum radio_stage {
    RADIO_IDLE, WAIT_FOR_SOUND, LOAD_MODEM, START_MODEM, LOAD_WLAN,
    WAIT_FOR_WLAN, RADIO_RUNNING, RADIO_STOPPED
};
struct radio {
    enum radio_stage stage;
    long earliest, deadline;
};
static inline int radio_request(struct radio *r, long now, unsigned left) {
    if (r->stage != RADIO_IDLE || left < 60)
        return 0;
    r->stage = WAIT_FOR_SOUND;
    r->earliest = now + 500;
    r->deadline = now + 20000;
    return 1;
}
static inline int radio_busy(const struct radio *r) {
    return r->stage > RADIO_IDLE && r->stage < RADIO_RUNNING;
}

static inline enum radio_stage radio_next(struct radio *r, long now, int sound_idle, int available) {
    if (!radio_busy(r))
        return r->stage;
    if (now >= r->deadline)
        return r->stage = RADIO_STOPPED;
    if (now < r->earliest)
        return r->stage;
    switch (r->stage) {
    case WAIT_FOR_SOUND:
        if (sound_idle)
            r->stage = LOAD_MODEM;
        break;
    case LOAD_MODEM:
        r->stage = START_MODEM;
        r->earliest = now + 1000;
        r->deadline = now + 10000;
        break;
    case START_MODEM:
        r->stage = LOAD_WLAN;
        r->earliest = now + 4000;
        r->deadline = now + 15000;
        break;
    case LOAD_WLAN:
        r->stage = WAIT_FOR_WLAN;
        r->earliest = now + 500;
        r->deadline = now + 20000;
        break;
    case WAIT_FOR_WLAN:
        if (available)
            r->stage = RADIO_RUNNING;
        break;
    default:
        break;
    }
    return r->stage;
}
#endif
