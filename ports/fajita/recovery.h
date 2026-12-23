/* Only the interactive bridge offers a local, bounded wake request. The
 * Samsung driver caches brightness. Reissuing it after Home is on fb0
 * requests a fresh DCS transfer, even when the old property was nonzero. */
#define BACKLIGHT "/sys/class/backlight/ae94000.dsi.0"

#ifdef WITH_HARDWARE
#include "brightness.h"
static int retire_frames(unsigned keep);
#endif

static int set_brightness(const char *level) {
#ifdef WITH_HARDWARE
    if (strcmp(level, "480") && !known_level(level))
        return ENODEV;
#else
    if (strcmp(level, "480") && strcmp(level, "512"))
        return ENODEV;
#endif
    if (!is_fajita_panel() ||
        !display_active() || !field_is(BACKLIGHT "/max_brightness", "1023") ||
        !field_is(BACKLIGHT "/bl_power", "0"))
        return ENODEV;
    int fd = open(BACKLIGHT "/brightness", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return errno;
    ssize_t n = write(fd, level, 3);
    int err = n < 0 ? errno : n == 3 ? 0 : EIO;
    close(fd);
    if (!err && (!field_is(BACKLIGHT "/brightness", level) ||
                 !field_is(BACKLIGHT "/actual_brightness", level)))
        err = EIO;
    return err;
}

struct recovery {
    int fd, stage, pressed, dropped, requests;
    long cooldown, followup;
#ifdef WITH_MCOMPOSITOR
    const char *deferred;
    long deadline;
#endif
};

#ifdef WITH_MCOMPOSITOR
/* Between a redirect and the first overlay paint the root is unsafe to
 * present. Keep the forced copy for another frame without writing the
 * backlight twice. A skipped frame cannot complete the DCS observation. */
static int recovery_frame(struct recovery *r, const char *phase, int submitted, long now) {
    if (r->deferred && now >= r->deadline)
        return 0;
    if (submitted)
        r->deferred = NULL;
    else if (!r->deferred) {
        r->deferred = phase;
        r->deadline = now + 500;
    }
    return 1;
}
#endif

/* The original desktop reserves both keys for qmkeyd2. Only the
 * standalone panel diagnostic can request manual display recovery. */
#ifndef WITH_RETAIL_UI
/* Request a fresh atomic commit with the existing scanout origin. Do not
 * blank, move the viewport, change resolution or fall back to power-down
 * on failure. A real 6T could stay dark after blank in graphics mode. */
static int recommit_display(int fd) {
    struct fb_var_screeninfo v = {0};
    if (!is_fajita_panel() || !display_active())
        return ENODEV;
    if (ioctl(fd, FBIOGET_VSCREENINFO, &v))
        return errno;
    if (v.xres != 1080 || v.yres != 2340 || v.xres_virtual != v.xres ||
        v.yres_virtual != v.yres || v.bits_per_pixel != 32 || v.xoffset || v.yoffset ||
        (v.vmode & FB_VMODE_YWRAP))
        return EINVAL;
    if (ioctl(fd, FBIOPAN_DISPLAY, &v))
        return errno;
    return !v.xoffset && !v.yoffset && display_active() ? 0 : EIO;
}

/* Discard an orphan release, key repeat or partial report. Drain held and
 * suppressed input too, so it cannot become a future wake request. */
static int volume_event(struct recovery *r, unsigned type, unsigned code, int value, int accept) {
    if (type == EV_SYN && code == SYN_DROPPED) {
        r->pressed = 0;
        r->dropped = 1;
    }
    if (r->dropped) {
        if (type == EV_SYN && code == SYN_REPORT)
            r->dropped = 0;
        return 0;
    }
    if (type != EV_KEY || code != KEY_VOLUMEUP)
        return 0;
    if (value == 1)
        r->pressed = accept;
    if (value != 0)
        return 0;
    int request = accept && r->pressed;
    r->pressed = 0;
    return request;
}

static int volume_request(struct recovery *r, int accept) {
    if (r->fd < 0)
        return 0;
    struct input_event events[32];
    ssize_t n = read(r->fd, events, sizeof events);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return 0;
    if (n < 1 || n % sizeof events[0]) {
        close(r->fd);
        r->fd = -1;
        printf("WAKE_KEY lost\n");
        return 0;
    }
    int fire = 0;
    for (unsigned i = 0; i < n / sizeof events[0]; i++) {
        struct input_event e = events[i];
        fire |= volume_event(r, e.type, e.code, e.value, accept && !fire);
    }
    return fire;
}

#endif

/* A repaint is mandatory even if the X surface has not changed. Never use
 * lack of touch as a reason to power-cycle a working display. */
static const char *refresh_display(struct recovery *r, int display, long now, long first,
                                   int idle, long left) {
#ifdef WITH_MCOMPOSITOR
    if (r->deferred)
        return r->deferred;
#endif
    long age = now - first;
    const char *phase, *level;
#ifndef WITH_RETAIL_UI
    int allow = first && r->stage == 2 && idle && !r->followup && left > 4000 && now >= r->cooldown &&
                r->requests < 3;
    int manual = volume_request(r, allow);
    if (manual) {
#ifdef WITH_HARDWARE
        /* A manual pan must not race the worker writing this same fb. */
        if (!retire_frames(0)) {
            ++errors;
            return NULL;
        }
#endif
        printf("WAKE_REQUEST n=%d age=%ld\n", ++r->requests, age);
        int rc = recommit_display(display);
        printf("DISPLAY_COMMIT status=%d age=%ld\n", rc, msec() - first);
        phase = "manual";
        level = "480";
    } else if (r->followup && now >= r->followup) {
        phase = "restored";
        level = "512";
        r->followup = 0;
    } else
#else
    (void)display;
    (void)idle;
    (void)left;
#endif
    if (first && !r->stage && age >= 350) {
        r->stage++;
        phase = "first";
        level = "480";
    } else if (first && r->stage == 1 && age >= 1900) {
        r->stage++;
        phase = "settled";
        level = "512";
    } else
        return NULL;
    int err = set_brightness(level);
    printf("BRIGHTNESS phase=%s target=%s status=%d age=%ld\n", phase, level, err, msec() - first);
#ifndef WITH_RETAIL_UI
    if (manual) {
        r->followup = msec() + 450;
        r->cooldown = msec() + 3500;
    }
#endif
    return phase;
}
