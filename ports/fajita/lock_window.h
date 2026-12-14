/* Follow the sysuid lock surface and Nokia Swipe callback. */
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
    int service, confirmed, delay, first;
    int pending_key;
    int options, standby, switching, tapped;
    struct taps taps;
    long changed, activity;
    unsigned opens, closes;
    int callback;
    long unmapped;
} guard = {.delay = 60, .first = 1};

static int lock_request(int enable, long now) {
    if (!guard.service || (enable ? guard.phase != UNLOCKED : guard.phase != LOCKED))
        return 0;
    unsigned char event = enable ? SCREEN_OPEN : SCREEN_CLOSE;
    if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
        return 0;
    guard.phase = enable ? OPENING : CLOSING;
    guard.callback = 0;
    guard.unmapped = 0;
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
    return guard.phase == LOCKED && guard.window && !guard.switching;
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
