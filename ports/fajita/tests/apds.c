#include <assert.h>
#include <stddef.h>
#include "../apds_sample.h"

static void consume(struct apds_cursor *reader, const struct apds_state *state) {
    reader->light_seq = state->light_seq;
    reader->prox_seq = state->prox_seq;
}

int main(void) {
    assert(sizeof(struct apds_sample) == 14 && offsetof(struct apds_sample, lux) == 0 &&
           offsetof(struct apds_sample, proximity) == 8 && offsetof(struct apds_sample, status) == 12);
    struct apds_state state = {0};
    struct apds_cursor mce = {0}, sensorfw = {0};
    assert(!apds_pending(&state, &mce));
    assert(apds_update(&state, (struct ssc_event){APDS_PROX, 0}));
    assert(!apds_pending(&state, &mce));
    assert(!apds_update(&state, (struct ssc_event){APDS_BOTH, 1}));
    assert(!apds_update(&state, (struct ssc_event){APDS_ALS, 1000001}));
    assert(!apds_update(&state, (struct ssc_event){APDS_PROX, 2}));
    assert(apds_update(&state, (struct ssc_event){APDS_ALS, 0}));
    assert(apds_pending(&state, &mce) == 12 && !state.latest.lux && !state.latest.proximity);
    consume(&mce, &state);
    assert(!apds_pending(&state, &mce) && apds_pending(&state, &sensorfw) == 12);
    assert(apds_update(&state, (struct ssc_event){APDS_ALS, 83}));
    assert(apds_pending(&state, &mce) == 4 && state.latest.lux == 83);
    consume(&sensorfw, &state);
    assert(apds_update(&state, (struct ssc_event){APDS_PROX, 1}));
    assert(state.latest.proximity == 1023 && state.latest.lux == 83);
    assert(apds_pending(&state, &mce) == 12 && apds_pending(&state, &sensorfw) == 8);
    consume(&mce, &state);
    assert(apds_update(&state, (struct ssc_event){APDS_PROX, 0}));
    assert(apds_pending(&state, &mce) == 8 && !state.latest.proximity && state.latest.lux == 83);
    state = (struct apds_state){0};
    sensorfw = (struct apds_cursor){0};
    assert(apds_update(&state, (struct ssc_event){APDS_ALS, 7}));
    assert(!apds_pending(&state, &sensorfw));
    return 0;
}
