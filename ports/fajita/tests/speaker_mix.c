#include <assert.h>
#include <stdint.h>
#include <stdlib.h>

enum { SAMPLES = 6 };
#include "../speaker_mix.h"

int main(void) {
    const int16_t stereo[SAMPLES] = {INT16_MIN, INT16_MIN, 1024, 2048, -1, 1};
    int16_t samples[SAMPLES] = {0};
#ifdef MUTE_STARTUP
    struct speaker_mix startup = {.muted = 1};
    for (int volume = 1; volume <= 5; ++volume) {
        mix_speaker(&startup, samples, stereo, volume);
        assert(startup.input_peak == 2048 * volume && !startup.peak);
        for (int i = 0; i < SAMPLES; ++i)
            assert(!samples[i]);
    }
#endif
    /* A fresh stream after drain uses the normal bounded media gain. */
    struct speaker_mix media = {0};
    mix_speaker(&media, samples, stereo, 1);
    assert(samples[0] == -2048 && samples[1] == -2048 && media.peak == 2048);
    assert(samples[2] == 96 && samples[3] == 96 && !samples[4] && !samples[5]);
    return 0;
}
