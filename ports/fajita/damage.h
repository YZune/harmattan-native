/* Keep damage traffic off the window manager's X11 event queue. The
 * compositor must still process key, focus and shape changes independently
 * of whether the next desktop image will be needed. */
#include <X11/extensions/Xdamage.h>
#include <poll.h>
static Display *watch;
static Damage damage;
static int damage_type, idle_skips, display_reads;
static long resync;
#ifdef WITH_MCOMPOSITOR
static Window swap_listener;
static Atom swap_message;
#ifdef MOTION_CHECK
#include "motion_tag.h"
static int swap_x;
static unsigned swap_serial, swap_tag, motion_points, unlock_origin;
static const char *motion_path, *stream_app;

static void observe_swap(const XClientMessageEvent *event) {
    swap_serial = (unsigned)event->data.l[0];
    int milli = (int)event->data.l[1];
    swap_x = milli / 1000;
    swap_tag = (unsigned)event->data.l[3];
    if (unlock_origin && milli)
        printf("WM drag=%u us=%u milli=%d\n", swap_serial,
               (unsigned)event->data.l[2] - unlock_origin, milli);
    if (!motion_path || (!motion_points && !milli))
        return;
    if (stream_app)
        printf("WM flow=%s swap=%u us=%u milli=%d tag=%u\n", stream_app, swap_serial,
               (unsigned)event->data.l[2], milli, swap_tag);
    else
        printf("WM path=%s swap=%u us=%u milli=%d\n", motion_path, swap_serial,
               (unsigned)event->data.l[2], milli);
    if (++motion_points >= 32 || !milli)
        motion_path = NULL;
}
#endif
#endif

static void stop_damage(void) {
    if (damage)
        XDamageDestroy(watch, damage);
    damage = None;
    if (watch)
        XCloseDisplay(watch);
    watch = NULL;
}

static int start_damage(void) {
    int base, error, major, minor;
    watch = XOpenDisplay(DisplayString(d));
    if (!watch || !XDamageQueryExtension(watch, &base, &error) ||
        !XDamageQueryVersion(watch, &major, &minor) || major < 1) {
        stop_damage();
        return 0;
    }
#ifdef WITH_MCOMPOSITOR
    swap_message = XInternAtom(watch, "_FAJITA_SWAP", False);
    swap_listener = XCreateWindow(watch, root, 0, 0, 1, 1, 0, 0, InputOnly, CopyFromParent, 0, NULL);
    XSetSelectionOwner(watch, swap_message, swap_listener, CurrentTime);
    if (!swap_listener || XGetSelectionOwner(watch, swap_message) != swap_listener) {
        stop_damage();
        return 0;
    }
#endif
    damage_type = base + XDamageNotify;
    damage = XDamageCreate(watch, root, XDamageReportNonEmpty);
    XSync(watch, False);
    return damage != None;
}

/* Xlib may already have read a swap off the socket. Do not consume it
 * here. need_frame drains both the notification and ordinary XDamage.
 * Input also wakes this poll when there is no paint to wait for. */
static inline int poll_redraw(int input, long budget, int listen) {
    if (budget <= 0)
        return 0;
    listen = listen && damage;
    if (listen && XPending(watch))
        return 1;
    struct pollfd fds[] = {{input, POLLIN, 0}, {listen ? ConnectionNumber(watch) : -1, POLLIN, 0}};
    return poll(fds, 2, budget) > 0 && !fds[0].revents && (fds[1].revents & POLLIN);
}

static int need_frame(long now, int forced) {
    if (damage) {
        int dirty = 0;
        while (XPending(watch)) {
            XEvent e;
            XNextEvent(watch, &e);
#ifdef WITH_MCOMPOSITOR
            if (e.type == ClientMessage && e.xclient.window == swap_listener &&
                e.xclient.message_type == swap_message && e.xclient.format == 32) {
                dirty = 1;
#ifdef MOTION_CHECK
                observe_swap(&e.xclient);
#endif
                continue;
            }
#endif
            if (e.type != damage_type)
                continue;
            const XDamageNotifyEvent *event = (const XDamageNotifyEvent *)&e;
            if (event->damage == damage && event->drawable == root)
                dirty = 1;
        }
        if (!forced && !dirty && now < resync) {
            ++idle_skips;
            return 0;
        }
        /* Clear the old region before XGetImage on the other connection.
         * A change after this round trip must trigger another frame. */
        XDamageSubtract(watch, damage, None, None);
        XSync(watch, False);
        resync = now + 1000;
    }
    ++display_reads;
    return 1;
}
