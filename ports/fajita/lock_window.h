/* sysuid owns the lock pixels. Emulate only the compositor's edge gesture,
 * never publish this transient surface to Home as an application. */
#include "screen.h"
#include <sys/socket.h>
static long msec(void);
struct taps {
    long down, last;
    int x, y;
};
enum lock_phase { UNLOCKED, OPENING, LOCKED, CLOSING };
static struct lock_state {
    enum lock_phase phase;
    Window window;
    int service, confirmed, bottom, delay, first;
    int pending_key, vertical, easing, from, to;
    int options, standby, switching, tapped;
    struct taps taps;
    long changed, activity, released;
    unsigned opens, closes;
} guard = {.delay = 60, .first = 1};

static int lock_request(int enable, long now) {
    if (!guard.service || (enable ? guard.phase != UNLOCKED : guard.phase != LOCKED))
        return 0;
    unsigned char event = enable ? SCREEN_OPEN : SCREEN_CLOSE;
    if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
        return 0;
    guard.phase = enable ? OPENING : CLOSING;
    guard.confirmed = 0;
    guard.taps = (struct taps){0};
    guard.tapped = 0;
    guard.changed = guard.activity = now;
    guard.first = 0;
    printf("LOCK request=%d\n", enable);
    return 1;
}

static int system_surface(const XClassHint *h, Window w) {
    if (!((h->res_name && !strcasecmp(h->res_name, "sysuid")) ||
          (h->res_class && !strcasecmp(h->res_class, "sysuid"))))
        return 0;
    char *title = NULL;
    int match = XFetchName(d, w, &title) && title && !strcmp(title, "Screen Lock");
    if (title)
        XFree(title);
    return match;
}

static int locking(void) { return guard.phase != UNLOCKED; }

/* Keep an incomplete or disappearing layer from passing taps to the desktop. */
static int lock_is_ready(void) {
    return guard.phase == LOCKED && guard.window && !guard.easing && !guard.switching;
}

/* Accept two short, nearby, single contacts. A swipe, overrun or another
 * finger breaks the pair. Neither tap is forwarded to a client. */
static void standby_contact(struct action a, const struct touch *t, long now) {
    struct taps *pair = &guard.taps;
    if (!(guard.options & DOUBLE_TAP) || t->state == IGNORED) {
        *pair = (struct taps){0};
        return;
    }
    if (a.kind == DOWN) {
        if (now - pair->last < 30 || now - pair->last > 400 ||
            abs(a.x - pair->x) > 108 || abs(a.y - pair->y) > 108)
            pair->last = 0;
        pair->x = a.x;
        pair->y = a.y;
        pair->down = now;
    } else if (!pair->down || now < pair->down || now - pair->down > 300 ||
               abs(a.x - pair->x) > 36 || abs(a.y - pair->y) > 36) {
        *pair = (struct taps){0};
    } else if (a.kind == UP) {
        guard.tapped = pair->last != 0;
        pair->last = guard.tapped ? 0 : now;
        pair->down = 0;
    }
}

static void lock_position(int position) {
    XMoveWindow(d, guard.window, guard.vertical ? 0 : position, guard.vertical ? position : 0);
    XFlush(d);
}

static void lock_motion(struct action a, struct touch *t) {
    if (!lock_is_ready())
        return;
    if (a.kind == DRAG) {
        sliding = guard.window;
        guard.vertical = !t->dir;
        shifted = guard.vertical ? (a.y - t->y0) * HEIGHT / VIEW : (a.x - t->x0) * WIDTH / W;
        if (guard.vertical && guard.bottom)
            shifted = -shifted;
        lock_position(shifted);
    } else if (sliding) {
        int commit = a.kind == HOME || a.kind == DISMISS;
        guard.from = shifted;
        guard.to = commit ? (shifted < 0 ? -1 : 1) * (guard.vertical ? HEIGHT : WIDTH) : 0;
        guard.released = 0;
        guard.easing = 1;
    }
}

/* Finish or cancel in the compositor loop. Keep polling evdev throughout
 * and do not let a new contact land on the application underneath. */
static int lock_settle(long now) {
    if (!guard.released)
        guard.released = now;
    long remaining = 150 - (now - guard.released);
    if (remaining > 0) {
        lock_position(guard.to + (guard.from - guard.to) * remaining * remaining / (150 * 150));
        return 1;
    }
    lock_position(guard.to);
    guard.easing = 0;
    sliding = None;
    shifted = 0;
    if (guard.to)
        return lock_request(0, now);
    restored++;
    return 1;
}

static struct action lock_contacts(struct contacts *input, struct touch *t, int enabled) {
    if (t->state == IDLE && input->primary < 0) {
        guard.bottom = 0;
        for (int i = 0; i < input->count; i++) {
            struct point p = input->slot[i];
            if (p.id >= 0 && p.y >= TOP + VIEW - EDGE && p.y < H &&
                p.x >= EDGE && p.x < W - EDGE)
                guard.bottom = 1;
        }
    }
    if (!guard.bottom)
        return sync_contacts(input, t, enabled && lock_is_ready(), 1);
    /* Mirror only the bottom edge for the existing vertical swipe recognizer. */
    struct contacts mirror = *input;
    for (int i = 0; i < input->count; i++)
        if (mirror.slot[i].id >= 0 && mirror.slot[i].y >= 0 && mirror.slot[i].y < H)
            mirror.slot[i].y = H - 1 - mirror.slot[i].y;
    struct action a = sync_contacts(&mirror, t, enabled && lock_is_ready(), 1);
    input->primary = mirror.primary;
    input->ignore = mirror.ignore;
    if (a.kind == TAP)
        a.y = H - 1 - a.y;
    return a;
}
