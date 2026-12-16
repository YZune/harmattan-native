/* The PR1.3 BME status reply consists of 32 signed 32-bit fields.
 * The original battery-1 and QmBattery readers share this record. */
#include <stdint.h>
#include <string.h>

enum bme_field {
    BME_ONLINE = 1, BME_CHARGING = 3, BME_STATE = 6,
    BME_MAX_BARS = 8, BME_BARS = 9, BME_VOLTAGE_MV = 15, BME_PERCENT = 16
};
enum bme_state { BME_EMPTY, BME_LOW, BME_OK, BME_FULL };

struct bme_status {
    int32_t value[32];
};

static int bme_status_read(struct bme_status *out, int level, int charging, int online,
                           const char *capacity_level) {
    if (level < 0 || level > 100 || (charging != 0 && charging != 1) ||
        (online < -1 || online > 1))
        return 0;
    /* Let bq27411 report its own low and full flags. No percentage
     * threshold, charger type, wear classification or time estimate. */
    int state;
    if (!strcmp(capacity_level, "Full"))
        state = BME_FULL;
    else if (!strcmp(capacity_level, "Low") || !strcmp(capacity_level, "Critical"))
        state = BME_LOW;
    else if (!strcmp(capacity_level, "Normal") || !strcmp(capacity_level, "High"))
        state = BME_OK;
    else
        return 0;
    for (int i = 0; i < 32; ++i)
        out->value[i] = -1;
    out->value[BME_ONLINE] = online;
    out->value[BME_CHARGING] = charging;
    out->value[BME_STATE] = level ? state : BME_EMPTY;
    out->value[BME_MAX_BARS] = 100;
    out->value[BME_BARS] = level;
    out->value[BME_PERCENT] = level;
    return 1;
}

/* bq27411 derives Charging from the sign of an instantaneous current
 * sample. At startup on USB we measured six consecutive non-positive
 * samples 1.5 s apart before the current recovered. Allow for one more
 * interval at the sampling boundary. Confirm charging sooner. Supply changes
 * and full/low/empty states are delivered on their first observation.
 * This is only the PR1.3 desktop event stream, never PID 1's power guard. */
enum { BME_STOP_READS = 8, BME_START_READS = 3 };
struct bme_filter {
    struct bme_status status;
    unsigned pending;
};

static void bme_sample(struct bme_filter *filter, struct bme_status *sample) {
    const int32_t *last = filter->status.value;
    int32_t *now = sample->value;
    if (now[BME_CHARGING] != last[BME_CHARGING] && now[BME_ONLINE] == last[BME_ONLINE] &&
        now[BME_ONLINE] != 0 && now[BME_STATE] == BME_OK && last[BME_STATE] == BME_OK) {
        unsigned required = now[BME_CHARGING] ? BME_START_READS : BME_STOP_READS;
        if (++filter->pending < required) {
            now[BME_CHARGING] = last[BME_CHARGING];
            return;
        }
    }
    filter->pending = 0;
}

/* bmeipc_eread compares four sequence counters after IN_CLOSE_WRITE.
 * Their event bits are 32, 64, 128 and 16. Only the first three apply. */
struct bme_events {
    uint32_t charging, charger, battery, reserved;
};

static int bme_changed(struct bme_events *events, const struct bme_status *before,
                       const struct bme_status *now) {
    int charging = before->value[BME_CHARGING] != now->value[BME_CHARGING];
    int online = before->value[BME_ONLINE] != now->value[BME_ONLINE];
    int level = before->value[BME_PERCENT] != now->value[BME_PERCENT] ||
                before->value[BME_STATE] != now->value[BME_STATE];
    events->charging += charging;
    events->charger += online;
    events->battery += level;
    return charging || online || level;
}
