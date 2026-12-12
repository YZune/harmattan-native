/* The key reader and the bridge have independent evdev subscriptions.
 * A complete press/release is one step. Volume Up alone while idle still
 * belongs to the display recovery path. */
#ifndef FAJITA_VOLUME_H
#define FAJITA_VOLUME_H
#define VOLUME_STATUS "/run/volume"
enum { VOLUME_HOLD_MS = 3200 };

struct volume_keys {
    int down, dropped;
    long until;
};

static inline int key_step(struct volume_keys *k, int type, int code, int value,
                           long now, int ready, int playing) {
    if (type == EV_SYN && code == SYN_DROPPED) {
        k->down = 0;
        k->dropped = 1;
    }
    if (k->dropped) {
        if (type == EV_SYN && code == SYN_REPORT)
            k->dropped = 0;
        return 0;
    }
    if (type != EV_KEY || (code != KEY_VOLUMEUP && code != KEY_VOLUMEDOWN))
        return 0;
    int dir = code == KEY_VOLUMEUP ? 1 : -1;
    if (value == 1) {
        k->down = !k->down && ready && (dir < 0 || playing || now < k->until) ? dir : 0;
        return 0;
    }
    if (value != 0)
        return 0;
    int step = k->down == dir && ready ? dir : 0;
    k->down = 0;
    if (step)
        k->until = now + VOLUME_HOLD_MS;
    return step;
}

static inline int bounded_volume(int level, int step) {
    level += step;
    return level < 0 ? 0 : level > 5 ? 5 : level;
}
#endif
