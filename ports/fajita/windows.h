/* Non-reparenting window management for the original Harmattan applications.
 * Qt handles its own popups and keyboard. The real Home draws its switcher. */
#include <X11/extensions/Xcomposite.h>
#include <X11/extensions/shape.h>
#include "contacts.h"
#ifndef IPC_DIR
#define IPC_DIR "/tmp"
#endif

enum role { EMPTY, DESKTOP, CALC, NOTES, CLOCK_APP, CALENDAR_APP,
#ifdef WITH_HARDWARE
            SETTINGS_APP,
#endif
#ifdef WITH_RETAIL_UI
            DCP_APP, CONTACTS_APP, GALLERY_APP, GUIDE_APP, MUSIC_APP,
#endif
#ifdef WITH_RESIDENT
            POWER_APP,
#endif
            ROLE_COUNT };
static const char *name_of[] = {"none", "home", "calc", "notes", "clock", "organiser",
#ifdef WITH_HARDWARE
                                "fajita-settings",
#endif
#ifdef WITH_RETAIL_UI
                                "duicontrolpanel.launch", "contacts", "gallery", "userguide", "music-suite",
#endif
#ifdef WITH_RESIDENT
                                "fajita-power",
#endif
};
#ifdef WITH_MCOMPOSITOR
enum { native_wm = 1 };
#else
enum { native_wm = 0 };
#endif
#include "canvas.h"
static Display *d;
static Window root, win[ROLE_COUNT], focus, sliding;
static Window keyboard;
static Atom active_atom, clients_atom, stack_atom, close_atom, protocols_atom, delete_atom,
    state_atom;
static enum role front;
static int errors, returning, restored, shifted, dismissals;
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
#ifdef WITH_HARDWARE
static void drag_window(Window w, int x, int y);
#else
static void drag_window(Window w, int x, int y) { XMoveWindow(d, w, x, y); }
#endif
#ifdef WITH_RETAIL_UI
static Atom net_state, fullscreen;
static Window dcp_parent;
#include "lock_window.h"
#else
static int locking(void) { return 0; }
#endif

#include "clients.h"
#ifdef WITH_RETAIL_UI
#include "quick_launch.h"
#endif
#ifdef WITH_HARDWARE
#include "damage.h"
#include "surface.h"
#include "layers.h"
static int shape_event, empty_input;
#endif

/* Announce exactly the EWMH protocol handled by this small stacking manager.
 * Qt 4 may otherwise set input focus without bringing a window to the top. */
static int stacking_init(void) {
    int event, error, major = 0, minor = 0;
    if (!XCompositeQueryExtension(d, &event, &error) ||
        !XCompositeQueryVersion(d, &major, &minor) || (major == 0 && minor < 2))
        return 0;
#ifdef WITH_HARDWARE
    int shape_major, shape_minor;
    if (!XShapeQueryExtension(d, &shape_event, &error) ||
        !XShapeQueryVersion(d, &shape_major, &shape_minor) ||
        shape_major < 1 || (shape_major == 1 && shape_minor < 1))
        return 0;
    shape_event += ShapeNotify;
#endif
    if (native_wm) {
        /* mcompositor takes SubstructureRedirect, Composite and all EWMH
         * state. Observe maps for input isolation and fixed replay labels. */
        active_atom = XInternAtom(d, "_NET_ACTIVE_WINDOW", False);
        state_atom = XInternAtom(d, "WM_STATE", False);
        XSelectInput(d, root, SubstructureNotifyMask | StructureNotifyMask);
        XSync(d, False);
        printf("WM observer=1 composite=%d.%d\n", major, minor);
        return !errors;
    }
    /* Keep genuine pixmaps available while Home covers a running application.
     * The X server still composites children into the root on its own. */
    XCompositeRedirectSubwindows(d, root, CompositeRedirectAutomatic);
    printf("COMPOSITE %d.%d automatic\n", major, minor);
    const char label[] = "Fajita";
    Window check = XCreateSimpleWindow(d, root, -1, -1, 1, 1, 0, 0, 0);
    Atom support = XInternAtom(d, "_NET_SUPPORTING_WM_CHECK", False);
    Atom name = XInternAtom(d, "_NET_WM_NAME", False);
    Atom utf8 = XInternAtom(d, "UTF8_STRING", False);
    active_atom = XInternAtom(d, "_NET_ACTIVE_WINDOW", False);
    clients_atom = XInternAtom(d, "_NET_CLIENT_LIST", False);
    stack_atom = XInternAtom(d, "_NET_CLIENT_LIST_STACKING", False);
    close_atom = XInternAtom(d, "_NET_CLOSE_WINDOW", False);
    protocols_atom = XInternAtom(d, "WM_PROTOCOLS", False);
    delete_atom = XInternAtom(d, "WM_DELETE_WINDOW", False);
    state_atom = XInternAtom(d, "WM_STATE", False);
#ifdef WITH_RETAIL_UI
    net_state = XInternAtom(d, "_NET_WM_STATE", False);
    fullscreen = XInternAtom(d, "_NET_WM_STATE_FULLSCREEN", False);
#endif
    Atom features[] = {support, active_atom, clients_atom, stack_atom, close_atom,
#ifdef WITH_RETAIL_UI
                       net_state, fullscreen,
#endif
    };
    /* Qt's activation protocol and PR1.3 Switcher::windowToFront use
     * different masks for _NET_ACTIVE_WINDOW sent to the root. */
    XSelectInput(d, root, SubstructureNotifyMask | StructureNotifyMask);
    XChangeProperty(d, check, support, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&check, 1);
    XStoreName(d, check, label);
    XChangeProperty(d, check, name, utf8, 8, PropModeReplace, (const unsigned char *)label,
                    sizeof(label) - 1);
    XChangeProperty(d, root, support, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&check, 1);
    XChangeProperty(d, root, XInternAtom(d, "_NET_SUPPORTED", False), XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)features, (int)(sizeof features / sizeof features[0]));
    XChangeProperty(d, root, clients_atom, XA_WINDOW, 32, PropModeReplace, NULL, 0);
    XChangeProperty(d, root, stack_atom, XA_WINDOW, 32, PropModeReplace, NULL, 0);
    XSync(d, False);
    return !errors;
}

static int xerror(Display *display, XErrorEvent *e) {
#ifdef WITH_HARDWARE
    if (surface_error(display, e))
        return 0;
    if (display == layers.display) {
        layers.failed = 1;
        return 0;
    }
#else
    (void)display;
#endif
    /* Qt also creates short-lived popup windows. A window gone between
       QueryTree and inspection must not become a focus or swipe target. */
    if (e->error_code == BadWindow &&
        (e->request_code == X_GetWindowAttributes || e->request_code == X_GetProperty))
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
#ifdef WITH_HARDWARE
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

static void activate(Window w) {
    if (!native_wm && w && w != focus) {
        XSetInputFocus(d, w, RevertToParent, CurrentTime);
        XChangeProperty(d, root, active_atom, XA_WINDOW, 32, PropModeReplace, (unsigned char *)&w,
                        1);
        focus = w;
        XFlush(d);
    }
}

/* Xvfb does not alpha-blend a compositor client's transparent area onto
 * the root. Use the keyboard's own dynamic hit region for its visible shape.
 * Leave the original keyboard geometry and input shape untouched. */
static void keyboard_shape(Window w) {
#ifdef WITH_HARDWARE
    /* Keep both regions on the X server. Maliit can go through a short
     * empty shape while the keyboard opens, changes layout or unmaps.
     * Copy the input region as one operation, without querying rectangles
     * twice across a concurrent change or replaying stale geometry. */
    XShapeCombineShape(d, w, ShapeBounding, 0, 0, w, ShapeInput, ShapeSet);
#else
    int n = 0, order = 0, nb = 0, border_order;
    XRectangle *input = XShapeGetRectangles(d, w, ShapeInput, &n, &order);
    XRectangle *bounds = XShapeGetRectangles(d, w, ShapeBounding, &nb, &border_order);
    if (input && n > 0 && n <= 512 &&
        (n != nb || !bounds || memcmp(input, bounds, n * sizeof(XRectangle)))) {
        XShapeCombineRectangles(d, w, ShapeBounding, 0, 0, input, n, ShapeSet, order);
        printf("KEYBOARD clipped to %d input rectangles\n", n);
    }
    if (bounds)
        XFree(bounds);
    if (input)
        XFree(input);
#endif
}

static int can_edit(enum role which) {
    if (which == NOTES || which == CALENDAR_APP)
        return 1;
#ifdef WITH_RETAIL_UI
    if (which == DCP_APP || which == CONTACTS_APP || which == GALLERY_APP ||
        which == GUIDE_APP || which == MUSIC_APP)
        return 1;
#endif
#ifdef WITH_HARDWARE
    if (which == SETTINGS_APP)
        return 1;
#endif
    return 0;
}

static void inspect(void) {
    Window r, parent, *child = NULL, old[ROLE_COUNT];
    /* In observer mode keep notices that arrive after the tree snapshot.
     * Raising an existing app can otherwise consume its own stack change
     * and leave the observer on Home until the 160 ms periodic scan. */
    int notices = native_wm ? XPending(d) : 0;
    unsigned count = 0;
    if (!XQueryTree(d, root, &r, &parent, &child, &count))
        return;
    memcpy(old, win, sizeof old);
    memset(win, 0, sizeof win);
    enum role top = EMPTY;
    int desk_at = -1, guard_at = -1, keyboard_at = -1, front_at = -1;
#ifdef WITH_RETAIL_UI
    int lock_at = -1, panel_at = -1, bar_at = -1;
    dcp_parent = None;
#endif
    Window prior_keyboard = keyboard;
    keyboard = 0;
    static Window recorded[32];
    static int recorded_count;
    for (unsigned i = 0; i < count; i++) {
        XWindowAttributes a;
        if (!XGetWindowAttributes(d, child[i], &a))
            continue;
        /* ICCCM 4.1.3.1. Qt defers reuse of a withdrawn top-level window
         * until its WM_STATE reflects the unmap. In particular Maliit uses
         * the same XID for successive editing sessions. A swipe lowers a
         * mapped window and must not withdraw it. */
        if (!native_wm && a.map_state == IsUnmapped &&
            (child[i] == prior_keyboard || contains(old, ROLE_COUNT, child[i]))) {
            unsigned long state[] = {WithdrawnState, None};
            XChangeProperty(d, child[i], state_atom, state_atom, 32, PropModeReplace,
                            (const unsigned char *)state, 2);
            printf("WITHDRAW id=%lx keyboard=%d\n", child[i], child[i] == prior_keyboard);
        }
        if (a.map_state != IsViewable || a.width < 100 || a.height < 100)
            continue;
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
            keyboard_at = i;
        }
        /* A second, landscape-sized Home helper can otherwise occlude the
         * right-hand columns of the real portrait launcher and switcher. */
        if (which == DESKTOP && a.x == 320 && !a.y && a.width == 160 && a.height == 480)
            guard_at = i;
#ifdef WITH_RETAIL_UI
        if (which == DESKTOP && !a.x && a.y == HEIGHT - BAR_HEIGHT &&
            a.width == WIDTH && a.height == BAR_HEIGHT)
            bar_at = i;
#endif
        int known = 0;
        for (int j = 0; j < recorded_count; j++)
            if (recorded[j] == child[i])
                known = 1;
        if (!known && recorded_count < 32) {
            recorded[recorded_count++] = child[i];
            printf("X_WINDOW %lx %s/%s xy=%d,%d wh=%dx%d depth=%d override=%d class=%d\n", child[i],
                   h.res_name ? h.res_name : "-", h.res_class ? h.res_class : "-", a.x, a.y,
                   a.width, a.height, a.depth, a.override_redirect, a.class);
        }
        if (h.res_name)
            XFree(h.res_name);
        if (h.res_class)
            XFree(h.res_class);
        if (which && a.width == CANVAS_W && a.height == CANVAS_H) {
            top = which;
            front_at = i;
#ifdef WITH_RETAIL_UI
            if (which == DCP_APP) {
                /* A systemwide MSheet is another full-size DCP window.
                 * Keep its page underneath it on a return from Home. */
                dcp_parent = win[which];
                if (!native_wm && dcp_parent && panel_at < desk_at) {
                    XWindowChanges below = {.sibling = child[i], .stack_mode = Below};
                    XConfigureWindow(d, dcp_parent, CWSibling | CWStackMode, &below);
                }
                panel_at = i;
            }
#endif
            if (which == DESKTOP)
                desk_at = i;
            win[which] = child[i];
        }
    }
    if (!native_wm && desk_at >= 0 && guard_at > desk_at) {
        XLowerWindow(d, child[guard_at]);
        printf("LAYER auxiliary %lx below portrait Home\n", child[guard_at]);
    }
#ifdef WITH_RETAIL_UI
    if (!native_wm)
        inspect_bar(bar_at >= 0 ? child[bar_at] : None, top);
    if (!native_wm && !bar.owner && desk_at >= 0 && bar_at > desk_at)
        XLowerWindow(d, bar.window);
#endif
#if defined(WITH_HARDWARE) && defined(WITH_MCOMPOSITOR)
    if (keyboard && keyboard != prior_keyboard) {
        XShapeSelectInput(d, keyboard, ShapeNotifyMask);
        keyboard_shape(keyboard);
        XFlush(d);
    }
#endif
    if (!native_wm && keyboard && !sliding && !locking()) {
        if (keyboard != prior_keyboard) {
            unsigned long state[] = {NormalState, None};
            XChangeProperty(d, keyboard, state_atom, state_atom, 32, PropModeReplace,
                            (const unsigned char *)state, 2);
#ifdef WITH_HARDWARE
            empty_input = 0;
            XShapeSelectInput(d, keyboard, ShapeNotifyMask);
            keyboard_shape(keyboard);
#endif
        }
#ifndef WITH_HARDWARE
        keyboard_shape(keyboard);
#endif
        /* Maliit determines the shape and input region. It must be above
         * the editor without becoming the focused application itself. */
        int editor = can_edit(top);
#ifdef WITH_HARDWARE
        editor &= !empty_input;
#endif
        if (editor &&
            (keyboard_at < front_at || keyboard != prior_keyboard)) {
            XWindowChanges position = {.sibling = win[top], .stack_mode = Above};
            XConfigureWindow(d, keyboard, CWSibling | CWStackMode, &position);
            XClearArea(d, keyboard, 0, 0, 0, 0, True);
            printf("LAYER keyboard %lx over %s\n", keyboard, name_of[top]);
        } else if (top == DESKTOP && keyboard_at > desk_at)
            XLowerWindow(d, keyboard);
    }
    if (!native_wm)
        publish_clients(child, count);
#ifdef WITH_RETAIL_UI
    Window was_locked = guard.window;
    guard.window = lock_at >= 0 ? child[lock_at] : None;
#ifdef WITH_MCOMPOSITOR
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
    if (guard.window && !native_wm) {
        if (!was_locked && guard.phase == OPENING)
            XMoveWindow(d, guard.window, 0, 0);
        if (lock_at < front_at || lock_at < keyboard_at)
            XRaiseWindow(d, guard.window);
        activate(guard.window);
    }
#endif
    if (child)
        XFree(child);
    if (sliding && sliding != win[front])
        sliding = 0;
    if (!sliding && (top != front || old[top] != win[top])) {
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
        front = top;
        if (!native_wm && !locking())
            activate(win[front]);
    }
    /* The desktop may issue another invoker request for a running app.
       Only reuse a live, mapped instance of that exact application. */
    if (!sliding && !locking())
        for (int k = CALC; k < ROLE_COUNT; k++) {
            char file[120];
            snprintf(file, sizeof file, IPC_DIR "/raise.%s", name_of[k]);
            if (win[k] && !unlink(file)) {
                if (native_wm) {
                    XEvent request = {0};
                    request.xclient.type = ClientMessage;
                    request.xclient.window = win[k];
                    request.xclient.message_type = active_atom;
                    request.xclient.format = 32;
                    request.xclient.data.l[0] = 2;
                    XSendEvent(d, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &request);
                } else {
                    XRaiseWindow(d, win[k]);
                    activate(win[k]);
                }
                XSync(d, False);
                printf("RAISE %s id=%lx\n", name_of[k], win[k]);
            }
        }
#if defined(WITH_MCOMPOSITOR) && defined(DESKTOP_CHECK)
    static Window book;
    if (win[CONTACTS_APP])
        book = win[CONTACTS_APP];
#endif
    while (native_wm ? notices-- > 0 : XPending(d)) {
        XEvent e;
        XNextEvent(d, &e);
        if (native_wm) {
#if defined(WITH_HARDWARE) && defined(WITH_MCOMPOSITOR)
            if (keyboard && e.type == shape_event) {
                const XShapeEvent *shape = (const XShapeEvent *)&e;
                if (shape->window == keyboard && shape->kind == ShapeInput) {
                    keyboard_shape(keyboard);
                    XFlush(d);
                }
            }
#endif
#if defined(WITH_MCOMPOSITOR) && defined(DESKTOP_CHECK)
            if (book && e.type == DestroyNotify && !e.xdestroywindow.send_event &&
                e.xdestroywindow.event == root && e.xdestroywindow.window == book) {
                printf("WM destroyed=%lx\n", book);
                book = None;
            }
#endif
            continue;
        }
#ifdef WITH_HARDWARE
        if (e.type == shape_event) {
            const XShapeEvent *shape = (const XShapeEvent *)&e;
            if (keyboard && shape->window == keyboard && shape->kind == ShapeInput) {
                int hidden = !shape->width || !shape->height;
                if (hidden) {
                    XLowerWindow(d, keyboard);
                } else {
                    keyboard_shape(keyboard);
                    if (empty_input && !sliding && !locking() && can_edit(top)) {
                        XWindowChanges position = {.sibling = win[top], .stack_mode = Above};
                        XConfigureWindow(d, keyboard, CWSibling | CWStackMode, &position);
                    }
                }
                empty_input = hidden;
            }
            continue;
        }
#endif
        if (sliding || locking() || e.type != ClientMessage || e.xclient.format != 32 ||
            !application_window(e.xclient.window))
            continue;
        if (e.xclient.message_type == active_atom) {
            printf("ACTIVE request id=%lx\n", e.xclient.window);
            XRaiseWindow(d, e.xclient.window);
            activate(e.xclient.window);
        } else if (e.xclient.message_type == close_atom)
            close_request(e.xclient.window, e.xclient.data.l[0]);
#ifdef WITH_RETAIL_UI
        else if (e.xclient.message_type == net_state)
            fullscreen_request(&e.xclient);
#endif
    }
    if (!native_wm && !sliding && !locking() && front == DESKTOP && focus == win[DESKTOP]) {
        /* Some legacy clients use XSetInputFocus without an EWMH request.
         * Never promote an unknown window, keyboard or pop-up. */
        Window requested = 0;
        int revert = 0;
        if (XGetInputFocus(d, &requested, &revert) && application_window(requested)) {
            printf("FOCUS request id=%lx\n", requested);
            XRaiseWindow(d, requested);
            activate(requested);
        }
    }
}

static int can_leave(void) { return !locking() && win[DESKTOP] && application_window(win[front]); }

static void end_slide(enum event_kind kind, int dir) {
    /* The application may decline to close or show a dialog. */
    if (kind == DISMISS)
        XMoveWindow(d, sliding, 0, 0);
    if (kind == HOME && can_leave() && win[front] == sliding) {
#ifdef WITH_RETAIL_UI
        if (front == DCP_APP && dcp_parent) {
            Window group[] = {win[DESKTOP], sliding, dcp_parent};
            XRestackWindows(d, group, 3);
        } else
#endif
            XLowerWindow(d, sliding);
        activate(win[DESKTOP]);
        /* The touch is over. Do not leave X11's invisible cursor
         * parked on a focused launcher label after lowering a client. */
        XTestFakeMotionEvent(d, 0, WIDTH / 2, HEIGHT - 2, 0);
        printf("SWIPE %s dir=%d id=%lx %s=%d\n", name_of[front], dir, sliding, dir ? "dx" : "dy", shifted);
        returning++;
    } else if (kind == DISMISS && can_leave() && win[front] == sliding) {
        /* Park the pointer outside the launchers, as on a side swipe. */
        XTestFakeMotionEvent(d, 0, WIDTH / 2, HEIGHT - 2, 0);
        Window current;
        int revert;
        if (XGetInputFocus(d, &current, &revert) && current == sliding &&
            close_request(sliding, CurrentTime)) {
            printf("DISMISS %s id=%lx dy=%d\n", name_of[front], sliding, shifted);
            dismissals++;
        } else
            restored++;
    } else
        restored++;
    if (kind != DISMISS)
        XMoveWindow(d, sliding, 0, 0);
    XSync(d, False);
    sliding = 0;
    shifted = 0;
    inspect();
}

#ifdef WITH_RETAIL_UI
/* Finish a Home swipe or ease an aborted edge drag back to its original
 * position. Keep reading evdev. A new press finishes the transition before
 * deciding its destination and keyboard ownership. */
static struct app_settle {
    enum event_kind kind;
    int dir;
    long released;
} settle;

static void settle_slide(long now, int interrupt) {
    if (!settle.kind)
        return;
    if (XPending(d)) {
        XWindowAttributes a;
        if (!sliding || !XGetWindowAttributes(d, sliding, &a) || a.map_state != IsViewable) {
            sliding = None;
            settle.kind = NONE;
            shifted = 0;
            inspect();
            return;
        }
    }
    long remaining = 150 - (now - settle.released);
    if (interrupt || remaining <= 0) {
        enum event_kind kind = settle.kind;
        settle.kind = NONE;
        end_slide(kind, settle.dir);
        return;
    }
    if (remaining > 150)
        remaining = 150;
    int target = settle.kind == HOME ? (settle.dir ? settle.dir * WIDTH : -HEIGHT) : 0;
    int offset = target + (shifted - target) * remaining * remaining / (150 * 150);
    drag_window(sliding, settle.dir ? offset : 0, settle.dir ? 0 : offset);
    XFlush(d);
}
#endif

/* Maliit's own layout pan starts in its outermost 15 logical pixels.
 * Decide ownership only at press time, using the current XShape region.
 * Starting above the keyboard still lets the shell take the edge swipe. */
static struct action route_contacts(struct contacts *input, struct touch *t, int enabled) {
#ifdef WITH_RETAIL_UI
    if (settle.kind && enabled && !input->ignore) {
        for (int i = 0; i < input->count; ++i)
            if (input->slot[i].id >= 0) {
                settle_slide(msec(), 1);
                break;
            }
    }
    if (native_wm)
        return sync_contacts(input, t, enabled && (!locking() || lock_is_ready()),
                             locking() || can_leave() ? WM_EDGES : PASSTHROUGH);
    if (locking())
        return sync_contacts(input, t, enabled && lock_is_ready(), LOCAL_EDGES);
    if (bar.owner || bar.pressed) {
        struct action a = sync_contacts(input, t, enabled, 0);
        bar_contact(a, t, !enabled || input->ignore);
        return (struct action){NONE, 0, 0};
    }
#endif
    int leave = !native_wm && can_leave();
    if (leave && keyboard && t->state == IDLE && enabled && !input->ignore) {
        for (int i = 0; i < input->count; ++i) {
            struct point p = input->slot[i];
            if (p.id < 0 || !in_view(p.x, p.y) ||
                (p.x >= EDGE && p.x < W - EDGE && p.y < TOP + VIEW - EDGE))
                continue;
            int x, y;
            Window child = None;
            if (XTranslateCoordinates(d, root, root, ui_x(p.x), ui_y(p.y), &x, &y, &child) &&
                child == keyboard)
                leave = 0;
            break;
        }
    }
    return sync_contacts(input, t, enabled, leave);
}

#ifdef WITH_MCOMPOSITOR
#include "swipe_input.h"
#endif

static void handle(struct action a, struct touch *t) {
#ifdef WITH_MCOMPOSITOR
    forward_contact(a, t);
    return;
#endif
#ifdef WITH_RETAIL_UI
    if (locking()) {
        if (!lock_is_ready())
            return;
        if (guard.standby && a.kind != NONE) {
            standby_contact(a, t, msec());
            if (a.kind == DOWN || a.kind == MOVE || a.kind == UP || a.kind == TAP)
                return;
        }
        if (a.kind == DRAG || a.kind == HOME || a.kind == DISMISS || a.kind == RESET) {
            lock_motion(a, t);
            return;
        }
        if (a.kind == TAP || a.kind == DOWN) {
            int x, y;
            Window child;
            if (!XTranslateCoordinates(d, root, root, ui_x(a.x), ui_y(a.y), &x, &y, &child) ||
                child != guard.window)
                return;
        }
    }
#endif
    switch (a.kind) {
    case NONE:
        return;
    case TAP:
    case MOVE:
    case DOWN:
    case UP:
        XTestFakeMotionEvent(d, 0, ui_x(a.x), ui_y(a.y), 0);
        if (a.kind == DOWN || a.kind == TAP)
            XTestFakeButtonEvent(d, 1, True, 0);
        if (a.kind == TAP) {
            XSync(d, False);
            usleep(70000);
        }
        if (a.kind == UP || a.kind == TAP)
            XTestFakeButtonEvent(d, 1, False, 0);
        break;
    case DRAG:
        if (can_leave()) {
            if (!sliding)
                sliding = win[front];
            if (t->dir) {
                shifted = (a.x - t->x0) * WIDTH / W;
                drag_window(sliding, shifted, 0);
            } else {
                shifted = (a.y - t->y0) * HEIGHT / VIEW;
                drag_window(sliding, 0, shifted);
            }
#ifdef WITH_RETAIL_UI
            bar_drag(t, msec());
#endif
        }
        break;
    case DISMISS:
    case HOME:
    case RESET:
#ifdef WITH_RETAIL_UI
        bar.due = 0;
#endif
        if (sliding) {
#ifdef WITH_RETAIL_UI
            /* A lost tracking ID or extra finger must reset immediately. */
            if (t->state == IDLE && shifted && a.kind != DISMISS) {
                settle = (struct app_settle){a.kind, t->dir, msec()};
                break;
            }
#endif
            end_slide(a.kind, t->dir);
        }
        break;
    }
    XFlush(d);
}

static void cancel_input(struct touch *t) {
    struct action a = cancel_touch(t);
#ifdef WITH_RETAIL_UI
    if (bar.owner || bar.pressed) {
        bar_contact(a, t, 1);
        return;
    }
#endif
    handle(a, t);
}
