// SPDX-License-Identifier: GPL-2.0-only
/* Synthetic pulse-density cycles. No retail wave data. */
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#include "../vibra_wave.h"

int main(void)
{
    unsigned char wave[VIBRA_WORDS * 2];
    bool brake;
    assert(VIBRA_SLOTS == 32 && VIBRA_WORDS == 306 && VIBRA_MS == 6);
    assert(VIBRA_MAX_STEPS == 18);
    memset(wave, 0, sizeof wave);
    assert(vibra_steps(wave, &brake) == 0 && !brake);
    int last = 0;
    for (int bit = 0; bit < VIBRA_WORDS * 8; ++bit) {
        wave[bit / 8] |= 1u << (bit % 8);
        int level = vibra_steps(wave, &brake);
        assert(!brake);
        assert(level == (bit >= 1557 ? 18 : ((bit + 1) * 18 + 1557) / 1558));
        assert(level > 0 && level >= last && level <= VIBRA_MAX_STEPS);
        if (bit == 35)
            assert(level == 1);
        if (bit >= 1557)
            assert(level == VIBRA_MAX_STEPS);
        last = level;
    }
    memset(wave, 0x55, sizeof wave);
    assert(vibra_steps(wave, &brake) == 0 && !brake);
    wave[VIBRA_WORDS] = 0xff;
    assert(vibra_steps(wave, &brake) == 0 && brake);
    wave[VIBRA_WORDS] = 0;
    assert(vibra_steps(wave, &brake) == 1 && !brake);
}
