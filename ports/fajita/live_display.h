/* SPDX-License-Identifier: GPL-2.0-only */
/* Repeat the current level only. The normal owner must already have restored
 * it and the panel must remain bound, prepared, enabled and active. */
#define LIVE_BL "/sys/class/backlight/ae94000.dsi.0/"
#define LIVE_PANEL "/sys/module/fajita_ams641rw/parameters/"

static int live_lit(void) {
    return is_fajita_panel() && display_active() && field_is(LIVE_PANEL "prepared", "1") &&
        field_is(LIVE_PANEL "enabled", "1") && field_is(LIVE_BL "bl_power", "0") &&
        field_is(LIVE_BL "max_brightness", "1023") && field_is(LIVE_BL "brightness", "384") &&
        field_is(LIVE_BL "actual_brightness", "384");
}

static int live_light_sample(const char *buf, unsigned index) {
    unsigned seq, calls, level;
    unsigned long us, at;
    int status;
    char end;
    return sscanf(buf, "backlight seq=%u us=%lu calls=%u at=%lu level=%u status=%d%c",
                  &seq, &us, &calls, &at, &level, &status, &end) == 6 &&
        seq == index && us && !status && ((index == 1 && !calls && !at && !level) ||
        (index == 2 && calls == 1 && at && at < us && level == 384));
}

static int live_write_level(unsigned seq, int baseline) {
    static unsigned transfers;
    if (!live_lit() || transfers >= 8)
        return 0;
    unsigned long start = live_us();
    int fd = open(LIVE_BL "brightness", O_WRONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    int ok = write(fd, "384", 3) == 3;
    close(fd);
    char dcs[128], route[128], end;
    int mode, control, level;
    unsigned count, id;
    unsigned long normal;
    if (!ok || !live_lit() || get(PANEL_STATUS, dcs, sizeof dcs) ||
        get(LIVE_PANEL "route", route, sizeof route))
        return 0;
    say("DCS phase=%s %s\n", baseline ? "baseline" : "revision", dcs);
    say("BACKLIGHT %s=%u start=%lu read=%ld %s\n",
        baseline ? "restored" : "trial", seq, start, live_us(), route);
    if (sscanf(dcs, "seq=%u mode=%d control=%d level=%d%c", &id, &mode, &control, &level, &end) != 4 ||
        id != 5+2*transfers+baseline || mode < 0 || mode > 255 || (mode & 0x7c) != 0x1c ||
        control < 0 || control > 255 || !(control & 0x20) || level != 384 ||
        sscanf(route, "trials=%u failed=0 normal_us=%lu level=%d%c", &count, &normal, &level, &end) != 3 ||
        count != transfers+1 || !normal || level != 384 || (baseline ? normal < start : normal >= start))
        return 0;
    transfers += baseline;
    return 1;
}
