/* Observe the original WM. Only mcompositor owns redirection, focus,
 * stacking, EWMH properties, transitions and the Nokia Swipe windows. */
#include <X11/extensions/Xcomposite.h>
#include <X11/extensions/shape.h>
#include "forward_input.h"

enum role { EMPTY, DESKTOP, CALC, NOTES, CLOCK_APP, CALENDAR_APP,
#if defined(WITH_HARDWARE) && !defined(WITH_RETAIL_UI)
            SETTINGS_APP,
#endif
#ifdef WITH_RETAIL_UI
            DCP_APP, CONTACTS_APP, GALLERY_APP, GUIDE_APP, MUSIC_APP,
            PHONE_APP, MESSAGING_APP, CAMERA_APP, BROWSER_APP, SEARCH_APP, FEEDS_APP, OFFICE_APP, VIDEO_APP, ACCOUNTS_APP,
            EMAIL_SETUP_APP, MAIL_APP, SYNC_UI_APP, SHARE_UI_APP, TRANSFER_UI_APP, APPGL_APP, MAPS_APP, DRIVE_APP,
#if !defined(PR13_OVERLAY) || defined(PROBE_ANGRYBIRDS)
            ANGRY_BIRDS_APP,
#endif
#ifndef PR13_OVERLAY
            TERMINAL_APP,
#endif
#endif
#ifdef WITH_RESIDENT
            POWER_APP,
#endif
            ROLE_COUNT };
static const char *name_of[] = {"none", "home", "calc", "notes", "clock", "organiser",
#if defined(WITH_HARDWARE) && !defined(WITH_RETAIL_UI)
                                "fajita-settings",
#endif
#ifdef WITH_RETAIL_UI
                                "duicontrolpanel.launch", "contacts", "gallery", "userguide", "music-suite",
                                "call-history", "messaging-ui", "camera-ui", "grob", "search", "feedreader", "office-tools", "video-suite", "accounts-ui",
                                "emailplugin", "mail", "sync-ui", "share-ui", "transfer-ui", "appgl-test", "maps", "drive-qml",
#if !defined(PR13_OVERLAY) || defined(PROBE_ANGRYBIRDS)
                                "angrybirdsfreemagic",
#endif
#ifndef PR13_OVERLAY
                                "meego-terminal",
#endif
#endif
#ifdef WITH_RESIDENT
                                "fajita-power",
#endif
};
#include "../../adapters/graphics/canvas.h"
static Display *d;
static Window root, win[ROLE_COUNT], keyboard, ovi_window;
static Atom state_atom;
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
static Atom pid_atom;
#endif
static enum role front;
static int errors, returning, restored;
static struct forward_state forwarding;
#ifdef WITH_MCOMPOSITOR
static int swipe_input(Window child) {
    if (!child)
        return 0;
    XWindowAttributes attrs;
    char *name = NULL;
    int match = XGetWindowAttributes(d, child, &attrs) && attrs.class == InputOnly &&
                XFetchName(d, child, &name) && name && !strcmp(name, "MCompositor swipe");
    if (name)
        XFree(name);
    return match;
}
#endif
#ifdef WITH_RETAIL_UI
#include "lock_window.h"
#ifdef UI_CHECK
static Window dcp_parent;
#endif
#endif

#ifdef WITH_HARDWARE
#include "damage.h"
#include "surface.h"
#ifndef WITH_MCOMPOSITOR
static int shape_event;
#endif
#endif

static int observer_init(void) {
    int event, error, major = 0, minor = 0;
    if (!XCompositeQueryExtension(d, &event, &error) ||
        !XCompositeQueryVersion(d, &major, &minor) || (major == 0 && minor < 2))
        return 0;
#if defined(WITH_HARDWARE) && !defined(WITH_MCOMPOSITOR)
    int shape_major, shape_minor;
    if (!XShapeQueryExtension(d, &shape_event, &error) ||
        !XShapeQueryVersion(d, &shape_major, &shape_minor) ||
        shape_major < 1 || (shape_major == 1 && shape_minor < 1))
        return 0;
    shape_event += ShapeNotify;
#endif
    state_atom = XInternAtom(d, "WM_STATE", False);
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    pid_atom = XInternAtom(d, "_NET_WM_PID", False);
#endif
    XSelectInput(d, root, SubstructureNotifyMask | StructureNotifyMask);
    XSync(d, False);
    printf("WM observer=1 composite=%d.%d\n", major, minor);
    return !errors;
}

static int xerror(Display *display, XErrorEvent *e) {
#ifdef WITH_HARDWARE
#ifdef FAJITA_LINUX_739
    if (ime_damage_error(display, e))
        return 0;
#endif
    if (surface_error(display, e))
        return 0;
#else
    (void)display;
#endif
    /* Qt also creates short-lived popup windows. A window gone between
       QueryTree and inspection must not become a focus or swipe target. */
    if (e->error_code == BadWindow &&
        (e->request_code == X_GetWindowAttributes || e->request_code == X_GetProperty ||
         e->request_code == X_ChangeWindowAttributes))
        return 0;
    printf("X_ERROR type=%d request=%d window=%lx\n", e->error_code, e->request_code,
           e->resourceid);
    ++errors;
    return 0;
}

static enum role classify(XClassHint h) {
    const char *keys[] = {h.res_name, h.res_class};
    for (unsigned i = 0; i < 2; ++i) {
        if (!keys[i])
            continue;
        if (!strcasecmp(keys[i], "meegotouchhome"))
            return DESKTOP;
#ifdef WITH_RETAIL_UI
        if (!strcasecmp(keys[i], "duicontrolpanel.launch") || !strcasecmp(keys[i], "duicontrolpanel"))
            return DCP_APP;
        for (int role = CONTACTS_APP; role < ROLE_COUNT; ++role)
            if (!strcasecmp(keys[i], name_of[role]))
                return role;
#endif
#if defined(WITH_HARDWARE) && !defined(WITH_RETAIL_UI)
        if (!strcasecmp(keys[i], "fajita-settings"))
            return SETTINGS_APP;
#endif
        if (!strcasecmp(keys[i], "calc"))
            return CALC;
        if (!strcasecmp(keys[i], "notes"))
            return NOTES;
#if defined(WITH_ORGANISER) || defined(WITH_CLOCK)
        if (!strcasecmp(keys[i], "clock"))
            return CLOCK_APP;
#endif
#ifdef WITH_ORGANISER
        if (!strcasecmp(keys[i], "organiser") || !strcasecmp(keys[i], "calendar"))
            return CALENDAR_APP;
#endif
    }
    return EMPTY;
}

#if defined(WITH_HARDWARE) && !defined(WITH_MCOMPOSITOR)
/* Xvfb does not alpha-blend a compositor client's transparent area onto
 * the root. Use the keyboard's own dynamic hit region for its visible shape.
 * Leave the original keyboard geometry and input shape untouched. */
static void keyboard_shape(Window w) {
    /* Keep both regions on the X server. Maliit can go through a short
     * empty shape while the keyboard opens, changes layout or unmaps.
     * Copy the input region as one operation, without querying rectangles
     * twice across a concurrent change or replaying stale geometry. */
    XShapeCombineShape(d, w, ShapeBounding, 0, 0, w, ShapeInput, ShapeSet);
}
#endif

#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
#include "ui_owner.h"
#include "pid_cache.h"
#include "window_query.h"
static struct pid_cache pid_cache;
static struct rejected_children excluded;
static struct foreground active_app;

static Bool invalidate_child(Display *display, XEvent *e, XPointer arg) {
    (void)display;
    (void)arg;
    switch (e->type) {
    case PropertyNotify:
        if (pid_atom && e->xproperty.atom == pid_atom)
            pid_cache_invalidate_property(&pid_cache, e->xproperty.window);
        break;
    case DestroyNotify:
        child_invalidate(&excluded, e->xdestroywindow.window);
        pid_cache_invalidate_window(&pid_cache, e->xdestroywindow.window);
        break;
    case CreateNotify:
        child_invalidate(&excluded, e->xcreatewindow.window);
        pid_cache_invalidate_window(&pid_cache, e->xcreatewindow.window);
        break;
    case UnmapNotify:
        child_invalidate(&excluded, e->xunmap.window);
        pid_cache_invalidate_property(&pid_cache, e->xunmap.window);
        break;
    case MapNotify:
        child_invalidate(&excluded, e->xmap.window);
        pid_cache_invalidate_property(&pid_cache, e->xmap.window);
        break;
    case ReparentNotify:
        child_invalidate(&excluded, e->xreparent.window);
        pid_cache_invalidate_window(&pid_cache, e->xreparent.window);
        break;
    case ConfigureNotify:
        child_invalidate(&excluded, e->xconfigure.window);
        break;
    default:
        break;
    }
    return False; /* Keep event ordering intact for the notices drain. */
}

/* The observer owns this connection. Peek at server notifications in
 * queue order without consuming any or issuing a synchronizing request. */
static Bool window_change(Display *display, XEvent *e, XPointer arg) {
    (void)display;
    if (e->xany.send_event)
        return False;
    switch (e->type) {
    case PropertyNotify:
        if (e->xproperty.atom != pid_atom && e->xproperty.atom != XA_WM_CLASS)
            return False;
        /* fallthrough */
    case MapNotify: case UnmapNotify: case ConfigureNotify: case CirculateNotify:
    case ReparentNotify: case CreateNotify: case DestroyNotify:
        *(uint64_t *)arg = e->xany.serial;
        break;
    }
    return False;
}

static uint64_t latest_window_change(void) {
    XEvent unused;
    uint64_t serial = 0;
    XCheckIfEvent(d, &unused, window_change, (XPointer)&serial);
    return serial;
}

static uint64_t cached_owner_pid(uint64_t window) {
    struct pid_lookup look = pid_cache_prepare(&pid_cache, window);
    if (look.need_watch)
        XSelectInput(d, window, PropertyChangeMask);
    if (look.pid)
        return (unsigned long)look.pid;
    unsigned long pid = owner_pid(window);
    /* Store only non-zero PIDs for actively watched windows. */
    if (look.cacheable && pid)
        pid_cache_store(&pid_cache, window, pid);
    return pid;
}
#endif

static void inspect(void) {
    Window r, parent, *child = NULL, old[ROLE_COUNT];
    /* In observer mode keep notices that arrive after the tree snapshot.
     * Raising an existing app can otherwise consume its own stack change
     * and leave the observer on Home until the 160 ms periodic scan. */
    int notices = XPending(d);
    unsigned count = 0;
    if (!XQueryTree(d, root, &r, &parent, &child, &count))
        return;
    memcpy(old, win, sizeof old);
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    int refreshed = 0;
    unsigned long tree = LastKnownRequestProcessed(d);
read_children:
#endif
    memset(win, 0, sizeof win);
    enum role top = EMPTY;
#ifdef WITH_RETAIL_UI
    int lock_at = -1;
#ifdef UI_CHECK
    dcp_parent = None;
#endif
#endif
#if defined(WITH_HARDWARE) && !defined(WITH_MCOMPOSITOR) && !defined(FAJITA_LINUX_739)
    Window prior_keyboard = keyboard;
#endif
    keyboard = 0;
    ovi_window = 0;
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    struct foreground scan = {.canvas_width = CANVAS_W, .canvas_height = CANVAS_H};
    pid_cache_begin_scan(&pid_cache);
    /* QueryTree orders all prior changes on the root's SubstructureNotify
     * stream. Inspect them before using either cache. Leave newer notices
     * queued for the next scan and reread every visible client's WM_CLASS. */
    if (XPending(d)) {
        XEvent unused;
        XCheckIfEvent(d, &unused, invalidate_child, NULL);
    }
#endif
    static Window recorded[32];
    static char recorded_class[32][64];
    static int recorded_count;
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    struct child_batch batch = {0};
    void *wire = XGetXCBConnection(d);
    for (;;) {
        struct child_query q = child_next(&batch, &excluded, child, count, wire, query_child);
        unsigned i = q.index;
        if (i == count)
            break;
        xGetPropertyReply *property;
        XWindowAttributes a;
        if (!child_attributes(wire, q, child[i], &a, &property))
            continue;
#else
    for (unsigned i = 0; i < count; i++) {
        XWindowAttributes a;
        if (!XGetWindowAttributes(d, child[i], &a))
            continue;
#endif
        if (a.map_state != IsViewable || a.width < 100 || a.height < 100) {
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
            free(property);
            child_reject(&excluded, child[i]);
#endif
            continue;
        }
        XClassHint h = {0};
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
        if (!borrow_hint(property, &h)) {
            free(property);
            property = NULL;
            XGetClassHint(d, child[i], &h);
        }
#else
        XGetClassHint(d, child[i], &h);
#endif
        enum role which = classify(h);
#ifdef WITH_RETAIL_UI
        if (locking() && a.width == CANVAS_W && a.height == CANVAS_H && system_surface(&h, child[i]))
            lock_at = i;
#endif
        if (h.res_name && !strcasecmp(h.res_name, "meego-im-uiserver") && a.width == CANVAS_W &&
            a.height == CANVAS_H) {
            keyboard = child[i];
        }
        if (h.res_name && !strcasecmp(h.res_name, "oviplugin") && a.width == CANVAS_W &&
            a.height == CANVAS_H) {
            ovi_window = child[i];
        }
        char identity[64];
        snprintf(identity, sizeof identity, "%s/%s", h.res_name ? h.res_name : "-",
                 h.res_class ? h.res_class : "-");
        int known = -1;
        for (int j = 0; j < recorded_count; j++)
            if (recorded[j] == child[i]) {
                known = j;
                break;
            }
        int changed = known >= 0 && strcmp(recorded_class[known], identity) != 0;
        if ((known < 0 && recorded_count < 32) || changed) {
            if (known < 0)
                known = recorded_count++;
            recorded[known] = child[i];
            snprintf(recorded_class[known], sizeof recorded_class[known], "%s", identity);
            printf("X_WINDOW %lx %s xy=%d,%d wh=%dx%d depth=%d override=%d class=%d\n", child[i],
                   identity, a.x, a.y, a.width, a.height, a.depth, a.override_redirect, a.class);
        }
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
        if (property) {
            free(property);
        } else
#endif
        {
            if (h.res_name)
                XFree(h.res_name);
            if (h.res_class)
                XFree(h.res_class);
        }
        if (which && a.width == CANVAS_W && a.height == CANVAS_H) {
            top = which;
#ifdef UI_CHECK
            /* Record whether the PR1.3 settings sheet still has its page. */
            if (which == DCP_APP)
                dcp_parent = win[which];
#endif
            win[which] = child[i];
        }
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
        const struct window_info info = {
            .window = child[i], .width = a.width, .height = a.height, .depth = a.depth,
            .input_output = a.class == InputOutput, .override_redirect = a.override_redirect,
            .home = which == DESKTOP, .keyboard = child[i] == keyboard,
#ifdef WITH_RETAIL_UI
            .lock_surface = lock_at == (int)i,
#endif
        };
        foreground_observe(&scan, &info, cached_owner_pid);
#endif
    }
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    pid_cache_end_scan(&pid_cache);
    /* All cookies have been drained. Replace the whole view before
     * publishing the foreground, IME, lock or swipe state. Keep the
     * completed scan if the server cannot supply a new tree. */
    if (child_refresh_tree(&refreshed, tree, latest_window_change)) {
        Window *fresh = NULL;
        unsigned length = 0;
        int pending = XPending(d);
        if (XQueryTree(d, root, &r, &parent, &fresh, &length)) {
            if (child)
                XFree(child);
            child = fresh;
            count = length;
            notices = pending;
            goto read_children;
        }
    }
    active_app = scan;
#ifdef FAJITA_LAUNCH_METRICS_H
    bridge_active_window(active_app.pid);
#endif
#endif
#ifdef FAJITA_LINUX_739
    watch_ime(keyboard);
#elif defined(WITH_HARDWARE) && !defined(WITH_MCOMPOSITOR)
    if (keyboard && keyboard != prior_keyboard) {
        XShapeSelectInput(d, keyboard, ShapeNotifyMask);
        keyboard_shape(keyboard);
        XFlush(d);
    }
#endif
#ifdef WITH_RETAIL_UI
    Window was_locked = guard.window;
    guard.window = lock_at >= 0 ? child[lock_at] : None;
    if (guard.phase == LOCKED && was_locked && was_locked == forwarding.origin && !guard.switching) {
        Atom actual;
        int format;
        unsigned long length, after;
        unsigned char *state = NULL;
        if (XGetWindowProperty(d, was_locked, state_atom, 0, 2, False, state_atom,
                               &actual, &format, &length, &after, &state) == Success &&
            actual == state_atom && format == 32 && length == 2 && !after &&
            *(unsigned long *)state == IconicState) {
            printf("WM lock=iconic\n");
            guard.callback = 1;
            swipe_take_origin(&forwarding);
        }
        if (state)
            XFree(state);
    }
    if (swipe_restored(&forwarding, &guard, msec())) {
        ++restored;
        printf("WM lock=restored\n");
    }
#endif
    if (child)
        XFree(child);
    if (top != front || old[top] != win[top]) {
        printf("FRONT %s id=%lx\n", name_of[top], win[top]);
#ifdef WITH_MCOMPOSITOR
        Window swipe_origin = swipe_take_origin(&forwarding);
        if (swipe_origin && swipe_origin == old[front] && front >= CALC && top == DESKTOP) {
#ifdef UI_CHECK
#if defined(PR13_UPSTART) && defined(PROBE_HISTORY)
            /* The batched child attributes predate the front transition.
             * Sample the actual swipe origin once at handoff, including
             * when it disappeared from the visible list. Never infer an
             * unmap from a failed X request or a destroyed window. */
            XWindowAttributes origin;
            int state = XGetWindowAttributes(d, swipe_origin, &origin) ? origin.map_state : -1;
            printf("WM sample=%s id=%lx listed=%d state=%d\n", name_of[front], swipe_origin, !!win[front], state);
            printf("WM leave=%s id=%lx mapped=%d\n", name_of[front], swipe_origin,
                   state == IsViewable ? 1 : state == IsUnmapped ? 0 : -1);
#else
            printf("WM leave=%s id=%lx mapped=%d\n", name_of[front], swipe_origin, !!win[front]);
#endif
#endif
            ++returning;
        }
#endif
#ifdef UI_TRACE
        trace_event(TRACE_FRONT, trace_now(), win[top], top, old[front]);
#endif
        front = top;
    }
#if defined(WITH_MCOMPOSITOR) && defined(DESKTOP_CHECK)
    static Window book;
    if (win[CONTACTS_APP])
        book = win[CONTACTS_APP];
#endif
    while (notices-- > 0) {
        XEvent e;
        XNextEvent(d, &e);
#ifdef UI_TRACE
        if (!e.xany.send_event && e.xany.window == root) {
            if (e.type == MapNotify)
                trace_event(TRACE_MAP, trace_now(), e.xmap.window, 0, 0);
            if (e.type == UnmapNotify)
                trace_event(TRACE_UNMAP, trace_now(), e.xunmap.window, 0, 0);
            if (e.type == DestroyNotify)
                trace_event(TRACE_DESTROY, trace_now(), e.xdestroywindow.window, 0, 0);
        }
#endif
#if defined(WITH_HARDWARE) && !defined(WITH_MCOMPOSITOR)
        if (keyboard && e.type == shape_event) {
            const XShapeEvent *shape = (const XShapeEvent *)&e;
            if (shape->window == keyboard && shape->kind == ShapeInput) {
                keyboard_shape(keyboard);
                XFlush(d);
            }
        }
#endif
#if defined(WITH_MCOMPOSITOR) && defined(DESKTOP_CHECK)
        if (book && e.type == UnmapNotify && !e.xunmap.send_event &&
            e.xunmap.event == root && e.xunmap.window == book)
            printf("WM book_unmap=%lx\n", book);
        if (book && e.type == MapNotify && !e.xmap.send_event &&
            e.xmap.event == root && e.xmap.window == book)
            printf("WM book_map=%lx\n", book);
        if (book && e.type == DestroyNotify && !e.xdestroywindow.send_event &&
            e.xdestroywindow.event == root && e.xdestroywindow.window == book) {
            printf("WM destroyed=%lx\n", book);
            book = None;
        }
#endif
    }
}

static long msec(void);
static void flush_input(void) { XFlush(d); }

#ifdef WITH_MCOMPOSITOR
static int can_leave(void) { return !locking() && win[DESKTOP] && front >= CALC && win[front]; }
#include "swipe_input.h"
#else
/* Dedicated hardware probes have no WM or desktop gestures. */
static int probe_motion(const struct contacts *input, struct action a) {
    (void)input;
    return XTestFakeMotionEvent(d, 0, ui_x(a.x), ui_y(a.y), 0);
}
static int probe_button(int down) { return XTestFakeButtonEvent(d, 1, down, 0); }
#endif

static void input_report(struct contacts *input, struct touch *t, int enabled) {
    static const struct forward_ops ops = {
        .now = msec, .flush = flush_input,
#ifdef WITH_MCOMPOSITOR
        .send = panel_contact, .target = swipe_target, .activity = activity_event,
#ifdef UI_CHECK
        .log_down = swipe_down,
#endif
#else
        .send = probe_motion, .button = probe_button,
#endif
    };
    struct launch_metrics *stats = NULL;
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE) && defined(FAJITA_LAUNCH_METRICS_H)
    stats = &metrics;
#endif
    int failed = forward_input(&forwarding, input, t, enabled,
#ifdef WITH_MCOMPOSITOR
                               &guard, can_leave(), win[front],
#else
                               NULL, false, None,
#endif
                               stats, &ops);
    errors += failed;
}

static void cancel_input(struct touch *t) {
    input_report(NULL, t, 0);
}
