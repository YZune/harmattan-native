/* Check the provider and the independent panel reply before advancing.
 * The host also matches both clocks to the captured KMS page events. */
static int trial_transfer(const char *sample, unsigned step, const char *reply) {
    unsigned seq, calls, level;
    unsigned long us, at;
    int status, mode, control, panel;
    char end;
    if (sscanf(sample, "%*s seq=%u us=%lu calls=%u at=%lu level=%u status=%d%c",
               &seq, &us, &calls, &at, &level, &status, &end) != 6 || !us || status)
        return 0;
    if (!step)
        return seq == 1 && !calls && !at && !level;
    if (seq != 2 || calls != 1 || !at || at >= us || level != (step == 1 ? 480u : 512u))
        return 0;
    return reply && sscanf(reply, "seq=%u mode=%d control=%d level=%d%c",
                           &seq, &mode, &control, &panel, &end) == 5 && end == '\n' &&
        seq && seq <= 32 && mode >= 0 && mode <= 255 && (mode & 0x7c) == 0x1c &&
        control >= 0 && control <= 255 && (control & 0x20) && panel == (int)level;
}

static int trial_restored(const char *route) {
    unsigned long us;
    int level;
    char end;
    return sscanf(route, "trials=2 failed=0 normal_us=%lu level=%d%c", &us, &level, &end) == 2 &&
        us && level == 384;
}
