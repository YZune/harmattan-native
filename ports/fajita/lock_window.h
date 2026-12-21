/* Follow the sysuid lock surface and Nokia Swipe callback. */
#include "lock_state.h"
#include <sys/socket.h>
static long msec(void);
static struct lock_state guard = {.delay = 30, .first = 1};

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
static int lock_is_ready(void) { return lock_ready(&guard); }
