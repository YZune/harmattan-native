#include <assert.h>
#include "../tone_check.h"

/* Entirely synthetic. No access to audio devices, microphones or recordings. */
static int detect(int delay, int wrong, int alone, int attenuation) {
    struct detector t = {0};
    uint32_t random = 8;
    for (int n = 0; n < BLOCKS; ++n) {
        int16_t input[BLOCK], stereo[BLOCK*2] = {0};
        if (alone)
            reference(stereo, 1);
        else if (n >= delay && n < delay+STEPS*HOLD)
            reference(stereo, wrong ? STEPS*HOLD-1-(n-delay) : n-delay);
        for (int i = 0; i < BLOCK; ++i) {
            random = random * 1664525 + 1013904223;
            input[i] = (int)(random >> 26) - 32 + stereo[2*i] / attenuation;
        }
        observe(&t, n, input);
    }
    return heard(&t);
}

int main(void) {
    for (int i = BASELINE; i <= BLOCKS - STEPS*HOLD; ++i)
        assert(detect(i, 0, 0, 512));
    assert(!detect(BASELINE, 0, 0, 32767));
    assert(!detect(BASELINE, 1, 0, 4));
    assert(!detect(BASELINE, 0, 1, 32));
    assert(!detect(BLOCKS, 0, 0, 4));
    struct detector test = {0};
    int16_t muted[BLOCK] = {0};
    for (int i = 0; i < BLOCKS; ++i)
        observe(&test, i, muted);
    assert(!test.signal && !heard(&test));
}
