/* Fixed local acoustic test. Keep only the index of the dominant test
 * frequency for each 21 ms block. Never retain a recording. */
#ifndef FAJITA_TONE_CHECK_H
#define FAJITA_TONE_CHECK_H
#include <math.h>
#include <stdint.h>

enum { BLOCK = 1024, BLOCKS = 116, BASELINE = 9, STEPS = 10, HOLD = 7, NOTES = 4 };
static const int pattern[STEPS] = {1, 3, 0, 2, 3, 1, 2, 0, 3, 2};

struct detector {
    double background[NOTES];
    int8_t index[BLOCKS];
    int signal;
};

static double angle(int note) {
    /* Whole cycles at 48 kHz, between 750 Hz and 1875 Hz. */
    return 6.283185307179586 * (note + 2) / 128;
}

static inline void reference(int16_t *stereo, int block) {
    int note = pattern[block / HOLD];
    for (int i = 0; i < BLOCK; ++i) {
        int gain = 128;
        if (!(block % HOLD) && i < 128)
            gain = i;
        if (block % HOLD == HOLD - 1 && i >= BLOCK - 128)
            gain = BLOCK - 1 - i;
        /* period() further attenuates this at the initial playback level. */
        int16_t value = (int16_t)(sin(angle(note) * i) * gain * 144);
        stereo[2*i] = stereo[2*i+1] = value;
    }
}

static inline void observe(struct detector *test, int block, const int16_t *input) {
    double total = 0, strongest = 0;
    for (int i = 0; i < BLOCK; ++i)
        total += (double)input[i] * input[i];
    test->signal |= total > BLOCK;
    test->index[block] = -1;
    for (int note = 0; note < NOTES; ++note) {
        double k = 2 * cos(angle(note)), a = 0, b = 0;
        for (int i = 0; i < BLOCK; ++i) {
            double sample = input[i] + k * a - b;
            b = a;
            a = sample;
        }
        double power = 2 * (a*a + b*b - k*a*b) / BLOCK;
        if (block < BASELINE)
            test->background[note] += power / BASELINE;
        else if (power > total * 0.10 && power > 4 * test->background[note] &&
                 power > BLOCK * 4 && power > strongest) {
            test->index[block] = note;
            strongest = power;
        }
    }
}

static inline int heard(const struct detector *test) {
    /* Allow for codec and DSP latency, but require the right notes in
     * the right order and at the expected rate, not just loud input. */
    for (int start = BASELINE; start <= BLOCKS - STEPS * HOLD; ++start) {
        int matched = 0;
        for (int n = 0; n < STEPS; ++n) {
            int votes = 0;
            for (int i = 0; i < HOLD; ++i)
                votes += test->index[start + n * HOLD + i] == pattern[n];
            matched += votes >= 4;
        }
        if (matched >= 8)
            return 1;
    }
    return 0;
}
#endif
