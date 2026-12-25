/* Observe the original WM. Only mcompositor owns redirection, focus,
 * stacking, EWMH properties, transitions and the Nokia Swipe windows. */
#include <X11/extensions/Xcomposite.h>
#include <X11/extensions/shape.h>
#include "contacts.h"

enum role { EMPTY, DESKTOP, CALC, NOTES, CLOCK_APP, CALENDAR_APP,
#if defined(WITH_HARDWARE) && !defined(WITH_RETAIL_UI)
            SETTINGS_APP,
#endif
#ifdef WITH_RETAIL_UI
            DCP_APP, CONTACTS_APP, GALLERY_APP, GUIDE_APP, MUSIC_APP,
            PHONE_APP, MESSAGING_APP, CAMERA_APP, BROWSER_APP, SEARCH_APP, FEEDS_APP, OFFICE_APP, VIDEO_APP, ACCOUNTS_APP,
            EMAIL_SETUP_APP, MAIL_APP, SYNC_UI_APP, SHARE_UI_APP, TRANSFER_UI_APP, APPGL_APP, MAPS_APP, DRIVE_APP,
            ANGRY_BIRDS_APP, TERMINAL_APP,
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
                                "angrybirdsfreemagic", "meego-terminal",
#endif
#ifdef WITH_RESIDENT
                                "fajita-power",
#endif
};
#include "canvas.h"
static Display *d;
static Window root, win[ROLE_COUNT], keyboard, ovi_window;
static Atom state_atom;
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
static Atom pid_atom;
#endif
static enum role front;
static int errors, returning, restored;
#ifdef WITH_MCOMPOSITOR
static Window swipe_origin;
static long swipe_released;
static int swipe_pressed;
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

#ifdef FAJITA_LINUX_739
/* A synchronous attributes query per hidden child can stall the input
 * surface reader for most of a frame. Remember only rejected children
 * while the keyboard is up. A different stacking order or a larger tree
 * simply causes more queries. */
enum { CHILD_SLOTS = 128 };
static Window skipped_children[CHILD_SLOTS];

static Bool invalidate_child(Display *display, XEvent *event, XPointer unused) {
    (void)display;
    (void)unused;
    Window w;
    switch (event->type) {
    case MapNotify:       w = event->xmap.window; break;
    case ConfigureNotify: w = event->xconfigure.window; break;
    case ReparentNotify:  w = event->xreparent.window; break;
    case CreateNotify:    w = event->xcreatewindow.window; break;
    case DestroyNotify:   w = event->xdestroywindow.window; break;
    default: return False;
    }
    for (unsigned i = 0; i < CHILD_SLOTS; ++i)
        if (skipped_children[i] == w)
            skipped_children[i] = None;
    return False; /* Leave every notice in the original queue and order. */
}
#endif

#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
#include "ui_owner.h"
enum { PID_CACHE_CAP = 32 };
struct pid_cache_entry {
    Window window;
    unsigned long pid;
    int seen;
};
static struct pid_cache_entry pid_cache[PID_CACHE_CAP];
static Window pid_watched[PID_CACHE_CAP];
static int pid_watched_seen[PID_CACHE_CAP];
static Window active_app_win;
static unsigned long active_app_pid;

static void pid_cache_drop(Window window) {
    for (int j = 0; j < PID_CACHE_CAP; ++j)
        if (pid_cache[j].window == window)
            pid_cache[j] = (struct pid_cache_entry){0};
}

static void pid_watch_drop(Window window) {
    for (int j = 0; j < PID_CACHE_CAP; ++j) {
        if (pid_watched[j] == window) {
            pid_watched[j] = None;
            pid_watched_seen[j] = 0;
        }
    }
}

static Bool invalidate_pid(Display *display, XEvent *e, XPointer arg) {
    (void)display;
    (void)arg;
    switch (e->type) {
    case PropertyNotify:
        if (pid_atom && e->xproperty.atom == pid_atom)
            pid_cache_drop(e->xproperty.window);
        break;
    case DestroyNotify:
        pid_cache_drop(e->xdestroywindow.window);
        pid_watch_drop(e->xdestroywindow.window);
        break;
    case CreateNotify:
        pid_cache_drop(e->xcreatewindow.window);
        pid_watch_drop(e->xcreatewindow.window);
        break;
    case UnmapNotify:
        pid_cache_drop(e->xunmap.window);
        break;
    case MapNotify:
        pid_cache_drop(e->xmap.window);
        break;
    default:
        break;
    }
    return False; /* Keep event ordering intact for the notices drain. */
}

static void watch_pid_property(Window window) {
    int free_slot = -1;
    for (int j = 0; j < PID_CACHE_CAP; ++j) {
        if (pid_watched[j] == window) {
            pid_watched_seen[j] = 1;
            return;
        }
        if (free_slot < 0 && !pid_watched[j])
            free_slot = j;
    }
    if (free_slot >= 0) {
        pid_watched[free_slot] = window;
        pid_watched_seen[free_slot] = 1;
        XSelectInput(d, window, PropertyChangeMask);
    }
}

static unsigned long cached_owner_pid(Window window) {
    watch_pid_property(window);
    int free_slot = -1;
    for (int j = 0; j < PID_CACHE_CAP; ++j) {
        if (pid_cache[j].window == window) {
            pid_cache[j].seen = 1;
            return pid_cache[j].pid;
        }
        if (free_slot < 0 && !pid_cache[j].window)
            free_slot = j;
    }
    unsigned long pid = owner_pid(window);
    /* Never cache invalid/missing PIDs so late _NET_WM_PID updates are seen. */
    if (pid && free_slot >= 0) {
        pid_cache[free_slot] = (struct pid_cache_entry){
            .window = window, .pid = pid, .seen = 1,
        };
    }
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
#ifdef FAJITA_LINUX_739
    /* QueryTree synchronizes the root's SubstructureNotify stream. Include
     * changes queued during the query without consuming the next scan's
     * notices. Always reread visible clients, including their WM_CLASS. */
    if (!keyboard)
        memset(skipped_children, 0, sizeof skipped_children);
    else if (XPending(d)) {
        XEvent unused;
        XCheckIfEvent(d, &unused, invalidate_child, NULL);
    }
#endif
    memcpy(old, win, sizeof old);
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
    Window scan_app_win = None;
    unsigned long scan_app_pid = 0;
    for (int j = 0; j < PID_CACHE_CAP; ++j) {
        pid_cache[j].seen = 0;
        pid_watched_seen[j] = 0;
    }
    if (XPending(d)) {
        XEvent unused;
        XCheckIfEvent(d, &unused, invalidate_pid, NULL);
    }
#endif
    static Window recorded[32];
    static char recorded_class[32][64];
    static int recorded_count;
    for (unsigned i = 0; i < count; i++) {
#ifdef FAJITA_LINUX_739
        if (i < CHILD_SLOTS) {
            if (skipped_children[i] == child[i])
                continue;
            skipped_children[i] = None;
        }
#endif
        XWindowAttributes a;
        if (!XGetWindowAttributes(d, child[i], &a))
            continue;
        if (a.map_state != IsViewable || a.width < 100 || a.height < 100) {
#ifdef FAJITA_LINUX_739
            if (i < CHILD_SLOTS)
                skipped_children[i] = child[i];
#endif
            continue;
        }
        XClassHint h = {0};
        XGetClassHint(d, child[i], &h);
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
        if (h.res_name)
            XFree(h.res_name);
        if (h.res_class)
            XFree(h.res_class);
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
        if (a.class == InputOutput && !a.override_redirect &&
            a.width == CANVAS_W && a.height == CANVAS_H) {
            if (which == DESKTOP) {
                scan_app_win = None;
                scan_app_pid = 0;
            } else {
                int is_overlay = (child[i] == keyboard);
#ifdef WITH_RETAIL_UI
                if (lock_at == (int)i)
                    is_overlay = 1;
#endif
                if (!is_overlay && a.depth != 32) {
                    unsigned long wpid = cached_owner_pid(child[i]);
                    if (wpid) {
                        scan_app_win = child[i];
                        scan_app_pid = wpid;
                    }
                }
            }
        }
#endif
    }
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    for (int j = 0; j < PID_CACHE_CAP; ++j) {
        if (pid_cache[j].window && !pid_cache[j].seen)
            pid_cache[j] = (struct pid_cache_entry){0};
        if (pid_watched[j] && !pid_watched_seen[j])
            pid_watched[j] = None;
    }
    active_app_win = scan_app_win;
    active_app_pid = scan_app_pid;
#ifdef FAJITA_LAUNCH_METRICS_H
    bridge_active_window(active_app_pid);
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
    if (guard.phase == LOCKED && was_locked && was_locked == swipe_origin && !guard.switching) {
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
            swipe_origin = None;
        }
        if (state)
            XFree(state);
    }
    /* A returned lock surface after button-up is observable independently
     * of the plugin's distance and velocity thresholds. */
    if (swipe_released && !swipe_pressed && swipe_origin && !guard.callback &&
        lock_is_ready() && swipe_origin == guard.window && msec() - swipe_released >= 400) {
        ++restored;
        swipe_origin = None;
        swipe_released = 0;
        printf("WM lock=restored\n");
    }
#endif
    if (child)
        XFree(child);
    if (top != front || old[top] != win[top]) {
        printf("FRONT %s id=%lx\n", name_of[top], win[top]);
#ifdef WITH_MCOMPOSITOR
        if (swipe_origin && swipe_origin == old[front] && front >= CALC && top == DESKTOP) {
#ifdef UI_CHECK
            printf("WM leave=%s id=%lx mapped=%d\n", name_of[front], swipe_origin, !!win[front]);
#endif
            ++returning;
        }
        swipe_origin = None;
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

#ifdef WITH_MCOMPOSITOR
static int can_leave(void) { return !locking() && win[DESKTOP] && front >= CALC && win[front]; }
#endif

#ifdef WITH_MCOMPOSITOR
#include "swipe_input.h"
#endif

static void handle(struct action a, struct touch *t, const struct contacts *input) {
#ifdef WITH_MCOMPOSITOR
    forward_contact(a, t, input);
#else
    (void)input;
    /* Dedicated hardware probes have no WM or desktop gestures. */
    (void)t;
    if (a.kind == NONE)
        return;
    XTestFakeMotionEvent(d, 0, ui_x(a.x), ui_y(a.y), 0);
    if (a.kind == DOWN || a.kind == UP)
        XTestFakeButtonEvent(d, 1, a.kind == DOWN, 0);
    XFlush(d);
#endif
}

static void input_report(struct contacts *input, struct touch *t, int enabled) {
#ifdef WITH_MCOMPOSITOR
    handle(sync_desktop(&guard, input, t, enabled, can_leave()), t, input);
#else
    handle(sync_contacts(input, t, enabled, PASSTHROUGH), t, input);
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE) && defined(FAJITA_LAUNCH_METRICS_H)
    int has_pos = input->primary >= 0 && input->primary < input->count;
    int px = has_pos ? input->slot[input->primary].x : 0;
    int py = has_pos ? input->slot[input->primary].y : 0;
    bridge_touch_state(t->state != IDLE || input->primary >= 0 || input->live > 0,
                       has_pos, px, py);
#endif
}

static void cancel_input(struct touch *t) {
#ifdef WITH_MCOMPOSITOR
    handle(cancel_desktop(&guard, t), t, NULL);
#else
    handle(cancel_touch(t), t, NULL);
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE) && defined(FAJITA_LAUNCH_METRICS_H)
    bridge_touch_cancel();
#endif
}
