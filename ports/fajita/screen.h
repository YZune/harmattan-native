/* Private mode notifications. Only PID 1 reads the physical power key.
 * PR1.3 MCE sees both edges and selects the action, including holds. */
#ifndef FAJITA_SCREEN_H
#define FAJITA_SCREEN_H
#if defined(PR13_OVERLAY) && defined(PR13_OFFLINE_DESKTOP) && defined(UI_CHECK)
#define SCREEN_REPLAY_DRAIN 1
#endif
/* Only the observer holds the write end. Its children do not inherit it. */
#define MODE_STATUS_FD 3
#define VOLUME_ID "/home/user/.cache/fajita-volume.id"
#define VOLUME_ADDRESS "unix:path=/var/run/pulse/dbus-socket"

#define DISPLAY_DIR "/system/osso/dsm/display"
#define BRIGHTNESS DISPLAY_DIR "/display_brightness"

enum screen_event {
    SCREEN_DESKTOP = 1, SCREEN_ON, SCREEN_OFF, SCREEN_READY, SCREEN_DIMMED, SCREEN_AWAKE,
    SCREEN_CONTROLS, SCREEN_LOW, SCREEN_BRIGHT
};
/* Delay values are reported for diagnostics, never used as a timer. */
static inline int screen_delay(int value) {
    return value == 15 || value == 30 || value == 60 || value == 120 || value == 180;
}
static inline int valid_brightness(int level) { return level >= 1 && level <= 5; }
/* PR1.3 requests the low level. Keep the final hardware restore. */
static inline int lock_light(int level, int dim, long left) {
    return dim && left >= 4000 ? 1 : level;
}
struct screen_button {
    long start;
    int pressed;
};

/* A DSME indication can arrive just after release. Accept it only for a
 * real continuous press observed on this boot. This second check protects
 * the board operation. MCE alone starts the timer and chooses the action. */
struct power_hold {
    long down, up;
};
static inline int matching_hold(struct power_hold hold, long now) {
    long end = hold.up ? hold.up : now;
    return hold.down > 0 && now >= end && end >= hold.down && end - hold.down >= 1500 &&
           now - end <= 1500;
}

enum key_edge { KEY_PRESSED = 1, KEY_RELEASED };

/* No gesture policy here. Suppress repeats, a partial press from boot,
 * and a duplicated edge. A broken clock must not leave MCE holding a key. */
static inline int screen_key(struct screen_button *button, int value, long now) {
    if (value == 1 && !button->pressed) {
        button->pressed = 1;
        button->start = now;
        return KEY_PRESSED;
    }
    if (!value && button->pressed) {
        button->pressed = 0;
        return now < button->start ? -1 : KEY_RELEASED;
    }
    return 0;
}
#endif
