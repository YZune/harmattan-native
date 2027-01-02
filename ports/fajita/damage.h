/* Keep damage traffic off the window manager's X11 event queue. The
 * compositor must still process key, focus and shape changes independently
 * of whether the next desktop image will be needed. */
#include <X11/extensions/Xdamage.h>
#include <poll.h>
static Display *watch;
static Damage damage;
static int damage_type, idle_skips, display_reads;
static long resync;
enum { ASYNC_REDRAW_MS = 12 };
#ifdef FAJITA_LINUX_739
#include "ime_damage.h"
#endif
#ifdef WITH_MCOMPOSITOR
static Window swap_listener;
static Atom swap_message;
static int overlay_pending;
#ifdef FAJITA_LINUX_739
static struct withdrawal {
    unsigned long window;
    long until_ms, copy_until_ms;
    unsigned published;
} withdrawal;
_Static_assert(sizeof(struct withdrawal) == 32, "Rust withdrawal");
void scanout_root_owner(struct withdrawal *, unsigned long window);
void scanout_withdraw(struct withdrawal *, unsigned long window, long now);
_Bool scanout_resume_root(struct withdrawal *, long now);
void scanout_overlay_released(struct withdrawal *, long now);
_Bool scanout_source_ready(struct withdrawal *, unsigned published, unsigned generation);
#endif
#ifdef SETTINGS_CHECK
static const char *sheet;
static unsigned sheet_serial;
#endif

static Bool overlay_marker(Display *display, XEvent *e, XPointer data) {
    (void)display;
    (void)data;
    return e->type == PropertyNotify && e->xproperty.window == swap_listener &&
           e->xproperty.atom == swap_message;
}

static Bool root_handoff(Display *display, XEvent *e, XPointer data) {
#ifdef FAJITA_LINUX_739
    if (e->type == UnmapNotify)
        return !e->xunmap.send_event && !e->xunmap.from_configure &&
               e->xunmap.event == root && withdrawal.window && e->xunmap.window == withdrawal.window;
#endif
    return overlay_marker(display, e, data);
}

static int root_pending(void) {
#ifdef FAJITA_LINUX_739
    return overlay_pending || withdrawal.until_ms;
#else
    return overlay_pending;
#endif
}

/* The root read and PropertyNotify use the same connection. A redirect
 * can start after need_frame() drained the queue, even during the read.
 * By the synchronous image reply every preceding marker is queued. Leave
 * it for need_frame(), including the wakeup for a completed handoff. */
static int overlay_ready(void) {
    XEvent event;
    if (root_pending())
        return 0;
    if (watch && XEventsQueued(watch, QueuedAlready) &&
        XCheckIfEvent(watch, &event, root_handoff, NULL)) {
        XPutBackEvent(watch, &event);
        return 0;
    }
    return 1;
}
#ifdef MOTION_CHECK
#include "motion_tag.h"
#include "edge_watch.h"
static struct edge_watch edge_probe;
static int swap_x;
static unsigned swap_serial, swap_tag, motion_points, unlock_origin;
static const char *motion_path, *stream_app, *fade;
static unsigned fade_start;
static struct entry_end {
    unsigned tag, us, state;
    unsigned last_tag, last_us, fade_count;
    unsigned fade_tags[4], fade_us[4];
} entry_end;
_Static_assert(sizeof entry_end == 56, "Rust motion entry");
_Bool scanout_entry_terminal(struct entry_end *, unsigned tag, unsigned us);
_Bool scanout_entry_fade(struct entry_end *, unsigned tag, unsigned us);
_Bool scanout_entry_is_fade(const struct entry_end *, unsigned tag, unsigned us);
unsigned scanout_entry_page(struct entry_end *, unsigned tag, unsigned us);

static void observe_swap(const XClientMessageEvent *event) {
    swap_serial = (unsigned)event->data.l[0];
    int milli = (int)event->data.l[1];
    swap_x = milli / 1000;
    swap_tag = (unsigned)event->data.l[3];
    if (edge_probe.start) {
        unsigned elapsed = (unsigned)event->data.l[2] - (unsigned)edge_probe.start;
        if (elapsed <= EDGE_SPAN_US + 50000)
            printf("WM paint=%u us=%u tag=%u\n", swap_serial, elapsed, swap_tag);
    }
    if (unlock_origin && milli)
        printf("WM drag=%u us=%u milli=%d\n", swap_serial,
               (unsigned)event->data.l[2] - unlock_origin, milli);
    /* Keep observing the two stock splash transitions after the
     * translation reaches zero. Read the actual submitted RGB grid. */
    unsigned stamp = (unsigned)event->data.l[2];
    if (motion_path && motion_points && !milli) {
        fade_start = stamp;
        fade = stream_app ? stream_app : motion_path;
        if (strcmp(fade, "opening_calc") && strcmp(fade, "clock"))
            fade = NULL;
    }
    if (fade && stamp - fade_start <= 420000) {
        printf("WM fade=%s swap=%u us=%u milli=%d tag=%u sum=%u\n",
               fade, swap_serial, stamp, milli, swap_tag, (unsigned)event->data.l[4]);
        if (stream_app && !motion_path && !strcmp(fade, stream_app) &&
            scanout_entry_fade(&entry_end, swap_tag, stamp))
            stream_app = NULL;
    }
    if (!motion_path || (!motion_points && !milli))
        return;
    if (stream_app)
        printf("WM flow=%s swap=%u us=%u milli=%d tag=%u\n", stream_app, swap_serial,
               (unsigned)event->data.l[2], milli, swap_tag);
    else
        printf("WM path=%s swap=%u us=%u milli=%d\n", motion_path, swap_serial,
               (unsigned)event->data.l[2], milli);
    if (stream_app && !milli && scanout_entry_terminal(&entry_end, swap_tag, stamp))
        stream_app = NULL;
    if (++motion_points >= 32 || !milli)
        motion_path = NULL;
}
#endif

static Bool swap_notice(Display *display, XEvent *event, XPointer data) {
    /* Never let a new owner overtake a pending root handoff. */
    if (data) {
        Bool *blocked = (Bool *)data;
        if (*blocked || root_handoff(display, event, NULL)) {
            *blocked = True;
            return False;
        }
    }
    return event->type == ClientMessage && event->xclient.window == swap_listener &&
           event->xclient.message_type == swap_message && event->xclient.format == 32;
}

static void record_swap(const XClientMessageEvent *event) {
    (void)event;
#ifdef FAJITA_LINUX_739
    scanout_root_owner(&withdrawal, None);
#endif
#ifdef UI_TRACE
    trace_event(TRACE_SWAP, event->data.l[2], event->data.l[0],
                event->data.l[3], event->data.l[4]);
#endif
#ifdef MOTION_CHECK
    observe_swap(event);
#elif defined(SETTINGS_CHECK)
    sheet_serial = (unsigned)event->data.l[0];
    if (sheet)
        printf("WM sheet=%s swap=%u us=%u tag=%u sum=%u\n", sheet,
               sheet_serial, (unsigned)event->data.l[2],
               (unsigned)event->data.l[3], (unsigned)event->data.l[4]);
#endif
}

/* The FIFO wait can span a swap. Keep pending handoffs and root damage
 * on watch for overlay_ready/need_frame, without issuing another read. */
static inline void pending_swaps(void) {
    XEvent event;
    Bool blocked = False;
    while (watch && XCheckIfEvent(watch, &event, swap_notice, (XPointer)&blocked))
        record_swap(&event.xclient);
}
#endif

static void stop_damage(void) {
#ifdef FAJITA_LINUX_739
    watch_ime(None);
#endif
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
    /* PR1.3 MSGrabber owns the server during animations. Only the
     * panel reader and its observer keep running. Never change how
     * the compositor serializes ordinary clients or delivers input. */
    if (!XTestGrabControl(d, True) || !XTestGrabControl(watch, True)) {
        stop_damage();
        return 0;
    }
    XSync(d, False);
    printf("XORG concurrent_scanout=1\n");
    swap_message = XInternAtom(watch, "_FAJITA_SWAP", False);
    swap_listener = XCreateWindow(watch, root, 0, 0, 1, 1, 0, 0, InputOnly, CopyFromParent, 0, NULL);
    overlay_pending = 0;
    XSelectInput(watch, swap_listener, PropertyChangeMask);
#ifdef FAJITA_LINUX_739
    /* Order withdrawals with the root read, independently of d's
     * foreground updates. Do not select SubstructureRedirectMask. */
    withdrawal = (struct withdrawal){0};
    XSelectInput(watch, root, SubstructureNotifyMask);
#endif
    XSetSelectionOwner(watch, swap_message, swap_listener, CurrentTime);
    if (!swap_listener || XGetSelectionOwner(watch, swap_message) != swap_listener) {
        stop_damage();
        return 0;
    }
#endif
#ifdef FAJITA_LINUX_739
    if (!XQueryExtension(watch, DAMAGE_NAME, &ime.opcode, &base, &ime.error_base)) {
        stop_damage();
        return 0;
    }
#endif
    damage_type = base + XDamageNotify;
    damage = XDamageCreate(watch, root, XDamageReportNonEmpty);
    XSync(watch, False);
    return damage != None;
}

#ifdef WITH_COMPANION
static int pointer_fd = -1;
#endif

/* Xlib may already have read a swap off the socket. Do not consume it
 * here. need_frame drains both the notification and ordinary XDamage.
 * Input also wakes this poll when there is no paint to wait for. */
static inline int poll_redraw(int input, long budget, int listen) {
    if (budget <= 0)
        return 0;
    listen = listen && damage;
    if (listen && XPending(watch))
        return 1;
    struct pollfd fds[] = {{input, POLLIN, 0}, {listen ? ConnectionNumber(watch) : -1, POLLIN, 0},
#ifdef WITH_COMPANION
                           {pointer_fd, POLLIN, 0},
#endif
    };
    return poll(fds, sizeof fds / sizeof fds[0], budget) > 0 && !fds[0].revents &&
           (fds[1].revents & POLLIN);
}

static int need_frame(long now, int forced) {
    if (damage) {
        int dirty = 0;
        while (XPending(watch)) {
            XEvent e;
            XNextEvent(watch, &e);
#ifdef WITH_MCOMPOSITOR
#ifdef FAJITA_LINUX_739
            if (e.type == UnmapNotify && root_handoff(watch, &e, NULL)) {
                scanout_withdraw(&withdrawal, e.xunmap.window, now);
                continue;
            }
#endif
            if (overlay_marker(watch, &e, NULL)) {
#ifdef FAJITA_LINUX_739
                scanout_root_owner(&withdrawal, None);
                if (overlay_pending && e.xproperty.state == PropertyDelete)
                    scanout_overlay_released(&withdrawal, now);
#endif
                overlay_pending = e.xproperty.state == PropertyNewValue;
#ifdef MOTION_CHECK
                if (edge_probe.start) {
                    edge_probe.redirects += overlay_pending;
                    edge_probe.releases += !overlay_pending;
                }
#endif
                dirty = 1;
                continue;
            }
            if (swap_notice(watch, &e, NULL)) {
                dirty = 1;
                record_swap(&e.xclient);
                continue;
            }
#endif
            if (e.type != damage_type)
                continue;
#ifdef FAJITA_LINUX_739
            if (ime_event(watch, &e, NULL)) {
                record_ime(&e);
                continue;
            }
#endif
            const XDamageNotifyEvent *event = (const XDamageNotifyEvent *)&e;
            if (event->damage == damage && event->drawable == root)
                dirty = 1;
        }
#if defined(FAJITA_LINUX_739) && defined(WITH_MCOMPOSITOR)
        dirty |= scanout_resume_root(&withdrawal, now);
#endif
        if (!forced && !dirty && now < resync) {
            ++idle_skips;
            return 0;
        }
        /* Both root readers issue a synchronous request on watch. X11
         * orders the subtract before that read, including the SHM fallback.
         * Flush even if a pending overlay defers the read. */
        XDamageSubtract(watch, damage, None, None);
        XFlush(watch);
        resync = now + 1000;
    }
    ++display_reads;
    return 1;
}
