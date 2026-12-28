/* Single authorized attempt. The hardware service performs the corresponding
 * action only on entry to a stage. A lost prerequisite is terminal. */
#ifndef FAJITA_RADIO_H
#define FAJITA_RADIO_H
#include <stdint.h>

enum radio_stage {
    RADIO_IDLE, WAIT_FOR_SOUND, LOAD_MODEM, START_RMTFS, START_MODEM, LOAD_WLAN,
    RADIO_RUNNING, RADIO_STOPPED
};
struct radio {
    enum radio_stage stage;
    long earliest, deadline, stop_by;
    long first_ready, last_ready, max_gap;
    unsigned samples;
    const char *fault;
};

/* QRTR encodes the QMI version in the low byte, then the instance.
 * The services published by the AP and the modem are distinct even
 * when their service numbers match. Only retain presence, never data. */
enum {
    PD_MAPPER = 1, TQFTP = 2, RMTFS = 4, IPA_HOST = 8, IPA_MODEM = 16, WLFW = 32,
    HOST_PREREQS = PD_MAPPER | TQFTP | IPA_HOST,
    AP_SERVICES = HOST_PREREQS | RMTFS,
    MODEM_SERVICES = IPA_MODEM | WLFW
};
struct radio_services {
    unsigned present, listings;
};

static const struct radio_lookup {
    unsigned bit;
    uint32_t service, instance;
} radio_lookups[] = {
    {PD_MAPPER, 0x40, 0x101}, {TQFTP, 0x1000, 1}, {RMTFS, 0x0e, 1},
    {IPA_HOST, 0x31, 0x101}, {IPA_MODEM, 0x31, 0x201}, {WLFW, 0x45, 1}
};
enum { RADIO_LOOKUPS = sizeof radio_lookups / sizeof radio_lookups[0] };

static inline unsigned radio_service(int local, uint32_t service, uint32_t instance) {
    for (unsigned i = 0; i < RADIO_LOOKUPS; ++i) {
        const struct radio_lookup *entry = &radio_lookups[i];
        if (entry->service == service && entry->instance == instance &&
            !!(entry->bit & AP_SERVICES) == local)
            return entry->bit;
    }
    return 0;
}

static inline int radio_notice(struct radio_services *s, int added, uint32_t local_node,
                               uint32_t service, uint32_t instance, uint32_t node, uint32_t port) {
    /* One all-zero NEW_SERVER terminates each initial lookup. */
    if (!(service | instance | node | port)) {
        if (!added || s->listings >= RADIO_LOOKUPS)
            return 0;
        ++s->listings;
        return 1;
    }
    unsigned bit = radio_service(node == local_node, service, instance);
    if (!bit)
        return 1;
    /* The pinned rmtfs binds its service number as its local QRTR port.
     * Do not let a rapid removal + re-publication hide a restart. */
    if (!added || !port || (bit == RMTFS && port != service) || (s->present & bit)) {
        s->present &= ~bit;
        return 0;
    }
    s->present |= bit;
    return 1;
}

static inline int radio_request(struct radio *r, long now, unsigned left) {
    if (r->stage != RADIO_IDLE || left < 60)
        return 0;
    r->stage = WAIT_FOR_SOUND;
    r->earliest = now + 500;
    r->deadline = now + 20000;
    r->stop_by = now + (left - 5) * 1000L;
    return 1;
}

static inline int radio_active(const struct radio *r) {
    return r->stage > RADIO_IDLE && r->stage < RADIO_STOPPED;
}

static inline int radio_expired(const struct radio *r, long now) {
    return now >= r->deadline || now >= r->stop_by ||
           (r->stage < START_MODEM && r->stop_by - now < 30000);
}

static inline enum radio_stage radio_next(struct radio *r, long now, int quiet,
                                          struct radio_services s, int ipa, int wlan) {
    if (!radio_active(r))
        return r->stage;
    int base = s.listings == RADIO_LOOKUPS && (s.present & HOST_PREREQS) == HOST_PREREQS;
    int host = base && (s.present & RMTFS);
    /* A remote IPA announcement is not proof of a completed handshake. */
    int ready = host && ipa == 1 && (s.present & IPA_MODEM);
#if !defined(WITH_MODEM_POWER) || defined(WITH_WLFW_CHECK) || defined(WCN739_MOBILE)
    ready = ready && (s.present & WLFW);
#endif
#if defined(WITH_MODEM_POWER) && !defined(WCN739_MOBILE)
    int unexpected_wlan = wlan || r->stage == LOAD_WLAN;
#else
    int unexpected_wlan = (r->stage < LOAD_WLAN && wlan) || (r->stage == RADIO_RUNNING && !wlan);
#endif
    if (r->stage != RADIO_RUNNING && radio_expired(r, now))
        r->fault = "deadline";
    else if (unexpected_wlan)
        r->fault = "interface";
    else if ((r->stage < START_MODEM && ipa) || (r->stage >= LOAD_WLAN && ipa != 1))
        r->fault = "ipa";
    else if ((r->stage < START_RMTFS && (s.present & RMTFS)) ||
             (r->stage >= START_RMTFS && !base) ||
             (r->stage < START_MODEM && (s.present & MODEM_SERVICES)) ||
             (r->stage >= START_MODEM && !host) || (r->stage >= LOAD_WLAN && !ready))
        r->fault = "services";
    /* Measure from the first complete handshake. Waiting four seconds
     * after the start write alone used to allow just one good observation
     * when the remote services appeared late. No retry after a drop. */
    if (!r->fault && r->stage == START_MODEM) {
        long gap = now - r->last_ready;
        if (r->samples && !ready)
            r->fault = ipa == 1 ? "services" : "ipa";
        else if (r->samples && (gap < 0 || gap > 1000))
            r->fault = "sampling";
        else if (ready && (!r->samples || gap)) {
            if (!r->samples)
                r->first_ready = now;
            else if (gap > r->max_gap)
                r->max_gap = gap;
            r->last_ready = now;
            ++r->samples;
        }
        ready = ready && r->last_ready - r->first_ready >= 4000;
    }
    if (r->fault)
        return r->stage = RADIO_STOPPED;
    if (now < r->earliest)
        return r->stage;
    switch (r->stage) {
    case WAIT_FOR_SOUND:
        if (quiet) {
            r->stage = LOAD_MODEM;
            r->deadline = now + 10000;
        }
        break;
    /* The hardware loop accounts for time spent in synchronous actions
     * separately. A slow start cannot extend the deadline. */
    case LOAD_MODEM:
        if (quiet && base) {
            r->stage = START_RMTFS;
            r->earliest = now + 400;
        }
        break;
    case START_RMTFS:
        if (quiet && host) {
            r->stage = START_MODEM;
            r->earliest = now + 4000;
            r->deadline = now + 20000;
        }
        break;
    case START_MODEM:
#if defined(WITH_MODEM_POWER) && !defined(WCN739_MOBILE)
        if (ready && quiet)
            r->stage = RADIO_RUNNING;
#else
        if (ready && quiet) {
            r->stage = LOAD_WLAN;
#ifdef WCN739_DAILY
            r->earliest = now;
#else
            r->earliest = now + 4500; /* old 4 s driver wait plus 500 ms for wlan0 */
#endif
            r->deadline = now + 20000;
        }
        break;
    case LOAD_WLAN:
        if (wlan)
            r->stage = RADIO_RUNNING;
#endif
        break;
    default:
        break;
    }
    return r->stage;
}
#endif
