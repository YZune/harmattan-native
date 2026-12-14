/* Keep the AMOLED active throughout the session. Dim only after the initial
 * panel handshake and restore the user's choice on input. Never blank fb0. */
static const char *const levels[] = {"128", "256", "384", "512", "640"};

static int known_level(const char *level) {
    for (unsigned i = 0; i < sizeof levels / sizeof levels[0]; i++)
        if (!strcmp(level, levels[i]))
            return 1;
    return 0;
}

struct light {
    long activity, poll;
    int selected, applied, seen;
};

static int target_light(struct light *l, long now, long left, int active, int refreshed, int pref) {
    if (active || refreshed || !l->activity)
        l->activity = now;
    if (refreshed)
        l->applied = 4;
    if (pref >= 1 && pref <= 5 && pref != l->selected) {
        l->selected = pref;
        l->activity = now;
    }
    if (left < 4000)
        return 4;
#ifdef WITH_RETAIL_UI
    /* Only PR1.3 MCE decides when to dim the desktop. */
    return l->selected;
#else
    return now - l->activity >= 60000 ? 1 : l->selected;
#endif
}
