/* The 6T has one loudspeaker. Send the same downmix in both slots. */
struct speaker_mix {
    int peak;
#ifdef MUTE_STARTUP
    int muted, input_peak;
#endif
};

static void mix_speaker(struct speaker_mix *mix, int16_t *samples, const int16_t *src, int volume) {
    if (!src || volume < 1 || volume > 5)
        return;
    for (int i = 0; i < SAMPLES; i += 2) {
        int mono = (src[i] + src[i+1]) * volume / 32;
#ifdef MUTE_STARTUP
        if (mix->muted) {
            if (abs(mono) > mix->input_peak)
                mix->input_peak = abs(mono);
            mono = 0;
        }
#endif
        samples[i] = samples[i+1] = mono;
        if (abs(mono) > mix->peak)
            mix->peak = abs(mono);
    }
}
