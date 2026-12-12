/* Hard-coded fajita UCM paths. Remember and restore only the mixer controls
 * a route actually touched, including on partial activation. */
struct setting {
    const char *name, *choice;
    int value;
};
struct route {
    struct mixer *mixer;
    struct mixer_ctl *control[8];
    int saved[8], used;
};

static int release_route(struct route *r) {
    int ok = 1;
    while (r->used) {
        int i = --r->used;
        if (mixer_ctl_set_value(r->control[i], 0, r->saved[i]))
            ok = 0;
    }
    if (r->mixer)
        mixer_close(r->mixer);
    r->mixer = NULL;
    return ok;
}

static int apply_route(struct route *r, const struct setting *p, int count) {
    r->mixer = mixer_open(0);
    if (!r->mixer)
        return -1;
    const char *name = mixer_get_name(r->mixer);
    if (!name || (!strstr(name, "OnePlus 6T") && !strstr(name, "OnePlus6T")) ||
        count < 1 || count > 8)
        return -2;
    for (int i = 0; i < count; ++i) {
        struct mixer_ctl *ctl = mixer_get_ctl_by_name(r->mixer, p[i].name);
        if (!ctl || mixer_ctl_get_num_values(ctl) != 1)
            return i + 1;
        int value = p[i].value;
        if (p[i].choice) {
            if (mixer_ctl_get_type(ctl) != MIXER_CTL_TYPE_ENUM)
                return i + 1;
            value = -1;
            for (unsigned id = 0; id < mixer_ctl_get_num_enums(ctl); ++id) {
                const char *label = mixer_ctl_get_enum_string(ctl, id);
                if (label && !strcmp(label, p[i].choice))
                    value = (int)id;
            }
        }
        int old = mixer_ctl_get_value(ctl, 0);
        if (old < 0 || value < 0)
            return i + 1;
        if (old == value)
            continue;
        r->control[r->used] = ctl;
        r->saved[r->used++] = old;
        if (mixer_ctl_set_value(ctl, 0, value) || mixer_ctl_get_value(ctl, 0) != value)
            return i + 1;
    }
    return 0;
}
