/* RM-696 ABI shared by the original MCE modules and sensorfw adaptors. */
#ifndef FAJITA_APDS_SAMPLE_H
#define FAJITA_APDS_SAMPLE_H
#define APDS_NODE "/dev/apds990x0"
#define APDS_ALS 4
#define APDS_PROX 8
#define APDS_BOTH (APDS_ALS | APDS_PROX)

struct apds_sample {
    unsigned int lux, raw_lux;
    unsigned short proximity, raw_proximity, status;
} __attribute__((packed));
_Static_assert(sizeof(struct apds_sample) == 14, "PR1.3 APDS sample");

struct ssc_event {
    unsigned int channel, value;
};
/* On-change channels arrive independently. Never expose a default far or
 * zero lux while waiting for the other channel's first measurement. */
struct apds_state {
    struct apds_sample latest;
    unsigned long light_seq, prox_seq;
};

struct apds_cursor {
    unsigned long light_seq, prox_seq;
};

static inline int apds_update(struct apds_state *state, struct ssc_event event) {
    if (event.channel == APDS_ALS && event.value <= 1000000) {
        state->latest.lux = event.value;
        ++state->light_seq;
    } else if (event.channel == APDS_PROX && event.value <= 1) {
        /* SSC reports binary near/far. Use the two APDS on/off endpoints. */
        state->latest.proximity = event.value ? 1023 : 0;
        ++state->prox_seq;
    } else {
        return 0;
    }
    state->latest.status |= event.channel;
    return 1;
}

static inline unsigned apds_pending(const struct apds_state *state, const struct apds_cursor *cursor) {
    if (state->latest.status != APDS_BOTH)
        return 0;
    return (state->light_seq != cursor->light_seq ? APDS_ALS : 0) |
           (state->prox_seq != cursor->prox_seq ? APDS_PROX : 0);
}
#endif
