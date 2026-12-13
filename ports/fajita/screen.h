/* Local single-byte messages on a private socketpair. Only the WM receives
 * power key events. The screen service has no evdev or framebuffer access. */
#ifndef FAJITA_SCREEN_H
#define FAJITA_SCREEN_H
#define VOLUME_ID "/home/user/.cache/fajita-volume.id"
#define VOLUME_ADDRESS "unix:path=/home/user/.cache/fajita-volume"

#define DISPLAY_DIR "/system/osso/dsm/display"
#define BRIGHTNESS DISPLAY_DIR "/display_brightness"

enum screen_event {
    SCREEN_OPEN = 1, SCREEN_CLOSE, SCREEN_ON, SCREEN_OFF, SCREEN_KEY, SCREEN_ERROR,
    SCREEN_READY, SCREEN_CALLBACK, SCREEN_STANDBY, SCREEN_WAKE, SCREEN_DIMMED, SCREEN_AWAKE
};
/* Delay values are sent as seconds. Keep preferences disjoint from them. */
enum screen_option { SHOW_CLOCK = 1, DOUBLE_TAP = 2, SCREEN_OPTIONS = 128 };
enum { STANDBY_MS = 15000, SCREEN_MENU = 64 };
static inline int screen_delay(int value) {
    return value == 15 || value == 30 || value == 60 || value == 120 || value == 180;
}
static inline int valid_brightness(int level) { return level >= 1 && level <= 5; }
/* Keep the original bounded display recovery and final brightness restore.
 * Idle locks may spend most of a long session on the same AMOLED pixels. */
static inline int lock_light(int level, int locked, long inactive, long left) {
    return locked && inactive >= STANDBY_MS && left >= 4000 ? 1 : level;
}
struct screen_button {
    long start;
    int pressed;
};

/* Ignore repeat events, incomplete presses and an initial release left
 * over from boot. A discontinuity of the input clock takes the exit path. */
static inline int screen_key(struct screen_button *button, int value, long now) {
    if (value == 1 && !button->pressed) {
        button->pressed = 1;
        button->start = now;
    } else if (!value && button->pressed) {
        button->pressed = 0;
#ifdef WITH_RESIDENT
        if (now < button->start || now - button->start >= 4000)
            return 1;
        return now - button->start >= 1500 ? SCREEN_MENU : SCREEN_KEY;
#else
        return now < button->start || now - button->start >= 1500 ? 1 : SCREEN_KEY;
#endif
    }
    return 0;
}
#endif
