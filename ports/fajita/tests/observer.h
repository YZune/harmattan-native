#include "upload.h"
#include "handoff.h"

#ifdef FAJITA_LINUX_739
#include "../lock_preview.h"
/* The startup player paints directly, with no compositor swap message.
 * XDamage must wake the reader for each paint, including the one after
 * an empty exposure. The Home handoff still forces a read if idle. */
static void check_startup_damage(void) {
    GC gc = XCreateGC(client, root, 0, NULL);
    assert(gc);
    for (int i = 0; i < 3; ++i) {
        XSetForeground(client, gc, i == 1 ? 0 : 0x245678);
        XFillRectangle(client, root, gc, 0, 0, CANVAS_W, CANVAS_H);
        XSync(client, False);
        assert(poll_redraw(-1, 100, 1));
        unsigned long serial = NextRequest(watch);
        assert(need_frame(1300, 0));
        /* The following root read will synchronize the single subtract. */
        assert(NextRequest(watch) == serial + 1);
        XImage *im = root_image();
        assert(im);
        if (im != shared_surface)
            XDestroyImage(im);
        assert(!need_frame(1300, 0));
    }
    XFreeGC(client, gc);
    assert(need_frame(1300, 1));
}

static void check_preview(Window layer) {
    assert(!lock_preview());
    Window popup = make_window("sysuid", 82, 460, 0);
    XStoreName(client, popup, "MCompositorNotificationSinkWindow");
    XSync(client, False);
    assert(lock_preview());
    XLowerWindow(client, popup);
    XSync(client, False);
    assert(!lock_preview());
    XStoreName(client, popup, "Status");
    XRaiseWindow(client, popup);
    XSync(client, False);
    assert(!lock_preview());
    Atom type = XInternAtom(client, "_NET_WM_WINDOW_TYPE", False);
    Atom types[] = {XInternAtom(client, "_NET_WM_WINDOW_TYPE_NOTIFICATION", False)};
    XChangeProperty(client, popup, type, XA_ATOM, 32, PropModeReplace, (unsigned char *)types, 1);
    XSync(client, False);
    assert(lock_preview());
    XUnmapWindow(client, popup);
    XSync(client, False);
    assert(!lock_preview());
    XClassHint hint = {"other", "Other"};
    XSetClassHint(client, popup, &hint);
    XMapRaised(client, popup);
    XSync(client, False);
    assert(!lock_preview());
    XDestroyWindow(client, popup);
    XSync(client, False);
    assert(!lock_preview() && guard.window == layer);
    puts("PASS Sysuid notification visibility and stacking over Screen Lock");
}

/* An idle WM scan must still see a map, a resize or a new class,
 * without a separate round trip for every hidden client window. */
static void check_window_scan(Window im, Window app) {
    enum { HIDDEN = 96 };
    Window idle[HIDDEN];
    for (unsigned i = 0; i < HIDDEN; ++i)
        idle[i] = XCreateSimpleWindow(client, root, 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0);
    Window editor = idle[45];
    XClassHint hint = {"contacts", "contacts"};
    XSetClassHint(client, editor, &hint);
    XSync(client, False);
    /* Queue all 96 creation notices before the warm-up scan. Notifications
     * arriving during QueryTree intentionally wake the following scan. */
    XSync(d, False);
    inspect();
    assert(front == CALC && keyboard == im && !win[CONTACTS_APP]);
    /* NextRequest is Xlib's cached sequence number. Synchronize both
     * boundaries so it includes precisely this scan's XCB reads. */
    XSync(d, False);
    unsigned long before = NextRequest(d);
    inspect();
    XSync(d, False);
    unsigned long requests = NextRequest(d) - before;
    fprintf(stderr, "WM quiet scan keyboard=%d hidden=%d requests=%lu\n", !!im, HIDDEN, requests);
    assert(requests < HIDDEN && !win[CONTACTS_APP]);

    XMapWindow(client, editor);
    XSync(client, False);
    XSync(d, False);
    before = NextRequest(d);
    inspect();
    XSync(d, False);
    assert(NextRequest(d) - before < HIDDEN);
    assert(front == CONTACTS_APP && win[CONTACTS_APP] == editor);
    XResizeWindow(client, editor, 32, 32);
    XSync(client, False);
    inspect();
    inspect();
    assert(front == CALC && !win[CONTACTS_APP]);
    XResizeWindow(client, editor, CANVAS_W, CANVAS_H);
    XSync(client, False);
    inspect();
    assert(front == CONTACTS_APP);
    /* WM_CLASS can change without a structural event on the root. */
    XClassHint notes = {"notes", "notes"};
    XSetClassHint(client, editor, &notes);
    XSync(client, False);
    inspect();
    assert(front == NOTES && win[NOTES] == editor && !win[CONTACTS_APP]);
    XReparentWindow(client, editor, app, 0, 0);
    XSync(client, False);
    inspect();
    assert(front == CALC && !win[NOTES]);
    XReparentWindow(client, editor, root, 0, 0);
    XSync(client, False);
    inspect();
    assert(front == NOTES && win[NOTES] == editor);
    XUnmapWindow(client, editor);
    XSync(client, False);
    inspect();
    assert(front == CALC && !win[NOTES]);
    for (unsigned i = 0; i < HIDDEN; ++i)
        XDestroyWindow(client, idle[i]);
    XSync(client, False);
    inspect();
    assert(front == CALC && win[CALC] == app && keyboard == im && !errors);
    check_focus(app);
    puts("PASS window scan, map, resize, class change, reparent and unmap");
}

/* Span multiple batches of mapped clients, including an unknown client
 * with no WM_CLASS and a legacy hint longer than the inline XCB read. */
static void check_window_batches(Window app) {
    enum { WINDOWS = 69 };
    Window children[WINDOWS];
    for (unsigned i = 0; i < WINDOWS; ++i) {
        children[i] = XCreateSimpleWindow(client, root, 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0);
        XMapWindow(client, children[i]);
    }
    Window first = children[0], last = children[WINDOWS - 1];
    XClassHint one = {"notes", "notes"};
    XSetClassHint(client, first, &one);
    unsigned long owner = 9876;
    XChangeProperty(client, last, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (const unsigned char *)&owner, 1);
    XSync(client, False);
    inspect();
    assert(front == NOTES && win[NOTES] == first && active_app.window == last && active_app.pid == owner);
    char name[1200];
    memset(name, 'x', sizeof name - 1);
    name[sizeof name - 1] = 0;
    XClassHint two = {name, "contacts"};
    XSetClassHint(client, last, &two);
    XSync(client, False);
    inspect();
    assert(front == CONTACTS_APP && win[CONTACTS_APP] == last);
    XSetWindowAttributes attrs = {.override_redirect = True};
    XChangeWindowAttributes(client, last, CWOverrideRedirect, &attrs);
    XRaiseWindow(client, first);
    XSync(client, False);
    inspect();
    assert(front == NOTES && !active_app.window && !active_app.pid);
    /* A child disappearing between QueryTree and the first checked read
     * must not consume later replies or escape to the Xlib error handler. */
    XDestroyWindow(client, first);
    XSync(client, False);
    void *wire = XGetXCBConnection(d);
    struct child_query vanished = query_child(wire, first), live = query_child(wire, last);
    XWindowAttributes a;
    xGetPropertyReply *hint;
    assert(!child_attributes(wire, vanished, first, &a, &hint) && !hint);
    assert(child_attributes(wire, live, last, &a, &hint) && hint && hint->bytesAfter);
    assert(a.override_redirect && a.map_state == IsViewable);
    free(hint);
    for (unsigned i = 1; i < WINDOWS; ++i)
        XDestroyWindow(client, children[i]);
    XSync(client, False);
    inspect();
    assert(!errors && front == CALC && win[CALC] == app);
    check_focus(app);
    puts("PASS multi-batch stacking, unknown PID owner, class fallback and disappearing child");
}

static void check_window_withdrawal(Window app) {
    Window w = XCreateSimpleWindow(client, root, 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0);
    unsigned long pid = 27871;
    XChangeProperty(client, w, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (const unsigned char *)&pid, 1);
    for (int i = 0; i < 96; ++i) {
        XMapRaised(client, w);
        XSync(client, False);
        inspect();
        assert(active_app.window == w && active_app.pid == pid);
        withdraw_on_reply = w;
        inspect();
        assert(!withdraw_on_reply && !active_app.window && !active_app.pid);
        inspect();
        assert(!active_app.window && !active_app.pid && !errors);
    }
    XDestroyWindow(client, w);
    XSync(client, False);
    inspect();
    assert(!errors && front == CALC && win[CALC] == app);
    check_focus(app);
    puts("PASS unknown client withdrawn while reading the window batch");
}

static void check_ime_damage(Window im, XEvent notice) {
    assert(ime.window == im && ime.damage && !errors);
    collect_ime();
    unsigned before = ime.changes;
    /* A compositor message queued before the redraw must stay available. */
    notice.xclient.data.l[0] = 73;
    assert(XSendEvent(client, swap_listener, False, NoEventMask, &notice));
    GC gc = XCreateGC(client, im, 0, NULL);
    XFillRectangle(client, im, gc, 5, 6, 100, 110);
    XFreeGC(client, gc);
    XSync(client, False);
    XSync(watch, False);
    collect_ime();
    assert(ime.changes > before && ime.paints.pending);
    XEvent e;
    assert(XCheckTypedWindowEvent(watch, swap_listener, ClientMessage, &e));
    assert(e.xclient.data.l[0] == 73 && e.xclient.message_type == swap_message);

    const long tick = 123456000;
    XDamageNotifyEvent *paint = (XDamageNotifyEvent *)&e;
    ime.paints.pending = 0;
    paint->timestamp = tick / 1000;
    record_ime(&e);
    paint->timestamp += 13;
    record_ime(&e);
    assert(!ime_budget(&ime.paints, tick + 13500, tick + 13000, ASYNC_REDRAW_MS));
    assert(ime_budget(&ime.paints, tick + 14000, tick + 13000, ASYNC_REDRAW_MS) == 11000);
    assert(!ime.paints.pending);
    puts("PASS input damage, pending swap, single wait and asynchronous redraw limit");
}
#endif

/* A second connection owns the redirect and the lock window. The display
 * bridge must never restack, take focus, or synthesise its own swipe. */
static void check_observer(void) {
#ifdef FAJITA_LINUX_739
    check_startup_damage();
#endif
    check_upload();
    const char *reserved[] = {"_NET_SUPPORTING_WM_CHECK", "_NET_SUPPORTED", "_NET_ACTIVE_WINDOW",
                              "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING"};
    for (unsigned i = 0; i < sizeof reserved / sizeof reserved[0]; ++i) {
        Atom actual;
        int format;
        unsigned long count, after;
        unsigned char *data = NULL;
        Atom key = XInternAtom(client, reserved[i], False);
        assert(XGetWindowProperty(client, root, key, 0, 1, False, AnyPropertyType,
                                  &actual, &format, &count, &after, &data) == Success && actual == None);
        XFree(data);
    }
    assert(XGetSelectionOwner(client, XInternAtom(client, "_NET_WM_CM_S0", False)) == None);
    XSelectInput(client, root, SubstructureRedirectMask);
    XSync(client, False);
    assert(!errors);
    assert(swap_listener && XGetSelectionOwner(client, swap_message) == swap_listener);
    XEvent notice = {0};
    notice.xclient.type = ClientMessage;
    notice.xclient.window = swap_listener;
    notice.xclient.message_type = swap_message;
    notice.xclient.format = 32;
    assert(XSendEvent(client, swap_listener, False, NoEventMask, &notice));
    XSync(client, False);
    /* A swap can arrive while the next timer is still in the future.
     * Coalescing or an expired budget must not consume it. */
    assert(!poll_redraw(-1, 1, 0) && !poll_redraw(-1, 0, 1));
    assert(poll_redraw(-1, 100, 1));
    assert(need_frame(1301, 0) && !need_frame(1302, 0));
#ifdef FAJITA_LINUX_739
    /* During an entry read, only the compositor's swap notifications
     * may be removed. Root handoff, damage and unrelated messages stay
     * in order for the ordinary damage loop. */
    XEvent other[6] = {notice, notice, notice, notice, notice, notice};
    other[0].xclient.window = root;
    other[1].xclient.message_type = XA_CARDINAL;
    other[2].xclient.format = 8;
    other[3].type = PropertyNotify;
    other[3].xproperty.atom = XA_CARDINAL;
    other[4].type = UnmapNotify;
    other[5].type = damage_type;
    int reads = display_reads;
    for (int i = 5; i >= 0; --i) {
        other[i].xany.serial = i + 1;
        XPutBackEvent(watch, &notice);
        XPutBackEvent(watch, &other[i]);
    }
    scanout_root_owner(&withdrawal, root);
    pending_swaps();
    assert(!withdrawal.window && !withdrawal.until_ms);
    for (int i = 0; i < 6; ++i) {
        XEvent got;
        assert(XPending(watch));
        XNextEvent(watch, &got);
        assert(got.type == other[i].type && got.xany.serial == other[i].xany.serial);
    }
    assert(!XPending(watch) && display_reads == reads);
    XEvent barriers[2] = {{.xproperty = {.type = PropertyNotify, .window = swap_listener, .atom = swap_message}},
                          {.xunmap = {.type = UnmapNotify, .event = root, .window = swap_listener}}};
    for (int i = 0; i < 2; ++i) {
        XPutBackEvent(watch, &notice);
        XPutBackEvent(watch, &barriers[i]);
        scanout_root_owner(&withdrawal, swap_listener);
        pending_swaps();
        assert(XPending(watch) == 2 && withdrawal.window == swap_listener);
        XEvent marker;
        XNextEvent(watch, &marker);
        assert(root_handoff(watch, &marker, NULL));
        pending_swaps();
        assert(!XPending(watch) && !withdrawal.window && display_reads == reads);
    }
#endif
    int contact[2];
    char sample;
    assert(!pipe(contact) && write(contact[1], "X", 1) == 1);
    assert(!poll_redraw(contact[0], 100, 1));
    assert(read(contact[0], &sample, 1) == 1 && sample == 'X');
    close(contact[0]);
    close(contact[1]);
    check_handoff();

    Window home = make_window("meegotouchhome", CANVAS_W, CANVAS_H, 0x888888);
    Window app = make_window("calc", CANVAS_W, CANVAS_H, 0x111111);
    XSetInputFocus(client, app, RevertToParent, CurrentTime);
    XSync(client, False);
    inspect();
    assert(front == CALC);
    check_focus(app);
#ifdef FAJITA_LINUX_739
    check_window_scan(None, app);
    check_window_batches(app);
    check_window_withdrawal(app);
#endif
    /* The observer must never turn a changing input region into a
     * visible clip. Give the keyboard a distinct, asymmetric outline. */
    Window im = make_window("meego-im-uiserver", CANVAS_W, CANVAS_H, 0x555555);
    assert(im == keyboard);
#ifdef FAJITA_LINUX_739
    check_ime_damage(im, notice);
    check_window_scan(im, app);
#endif
    XRectangle visible = {535, 1, 315, 475};
    XShapeCombineRectangles(client, im, ShapeBounding, 0, 0, &visible, 1, ShapeSet, Unsorted);
#ifdef KEYBOARD_STRESS
    int layouts = 2048;
#else
    int layouts = 4;
#endif
    for (int i = 0; i < layouts; ++i) {
        XRectangle layout = {565, 0, 289, 480};
        XShapeCombineRectangles(client, im, ShapeInput, 0, 0, &layout, i%2, ShapeSet, Unsorted);
        XSync(client, False);
        XSync(d, False);
        inspect();
        XSync(d, False);
        int n, order;
        XRectangle *shape = XShapeGetRectangles(client, im, ShapeBounding, &n, &order);
        assert(n == 1 && shape && !memcmp(&visible, shape, sizeof visible));
        XFree(shape);
        shape = XShapeGetRectangles(client, im, ShapeInput, &n, &order);
        assert(n == i%2 && (!n || (shape && !memcmp(&layout, shape, sizeof layout))));
        if (shape)
            XFree(shape);
        check_focus(app);
    }
    XDestroyWindow(client, im);
    XSync(client, False);
    inspect();
    assert(!keyboard);
#ifdef FAJITA_LINUX_739
    assert(!ime.damage && !ime.paints.pending && !errors);
    /* Simulate disappearance after XQueryTree, before registration. */
    watch_ime(im);
    assert(ime.gone && !ime.damage && !ime.window && !ime.request && !errors);
    puts("PASS input surface destroyed before release and before registration");
#endif
    int channel[2], wake;
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, channel));
    assert(dup2(channel[0], 0) == 0);
    close(channel[0]);
    struct contacts input;
    assert(init_contacts(&input, 2, 0));
    service_event(channel[1], SCREEN_READY);
    assert(lock_tick(2800, &wake) && guard.phase == UNLOCKED);
    expect_command(channel[1], SCREEN_DESKTOP);
    service_event(channel[1], SCREEN_ON);
    assert(lock_tick(2805, &wake) && guard.phase == OPENING);
    /* A press that arrived before sysuid cannot start on the new layer. */
    unsigned before_lock = activity;
    lock_point(&input, 380, TOP+500, 40);
    assert(t.state == IGNORED && activity == before_lock);
    Window layer = make_window("sysuid", CANVAS_W, CANVAS_H, 0x404040);
    XStoreName(client, layer, "Screen Lock");
    Window edge = XCreateWindow(client, root, 0, CANVAS_H-18, CANVAS_W, 18, 0, 0, InputOnly,
                                CopyFromParent, 0, NULL);
    XStoreName(client, edge, "MCompositor swipe");
    XMapRaised(client, edge);
    XSelectInput(client, edge, ButtonPressMask | ButtonReleaseMask | PointerMotionMask);
    XSync(client, False);
    inspect();
    assert(lock_tick(2810, &wake) && lock_is_ready());
    lock_point(&input, 390, TOP+550, 40);
    lock_point(&input, 390, TOP+550, -1);
    assert(t.state == IDLE && activity == before_lock && !gestures);
#ifdef FAJITA_LINUX_739
    check_preview(layer);
#endif
    check_focus(app);
    /* A margin must never turn into an ordinary app tap. */
    lock_point(&input, 540, 0, 5);
    lock_point(&input, 540, TOP+25, 5);
    assert(t.state == IGNORED && !forwarding.edge);
    lock_point(&input, 540, TOP+25, -1);
    Window bottom = XCreateWindow(client, root, CANVAS_W-8, 0, 8, CANVAS_H, 0, 0,
                                  InputOnly, CopyFromParent, 0, NULL);
    XStoreName(client, bottom, "MCompositor swipe");
    XMapRaised(client, bottom);
    XSelectInput(client, bottom, ButtonPressMask | ButtonReleaseMask | PointerMotionMask);
    XSync(client, False);
    lock_point(&input, 372, TOP+72, 7);
    cancel_input(&t);
    assert(t.state == IGNORED);
    lock_point(&input, 372, TOP+72, -1);
    assert(t.state == IDLE);
    /* The client still needs its release if MCE dims during a press. */
    unsigned before_dim = activity;
    lock_point(&input, 372, TOP+72, 41);
    assert(input.live == 1 && activity == before_dim + 1);
    service_event(channel[1], SCREEN_DIMMED);
    assert(lock_tick(2830, &wake) && guard.standby);
    lock_point(&input, 372, TOP+72, -1);
    assert(!input.live && activity == before_dim + 2 && !guard.taps.last && !gestures);
    unsigned previous = activity;
    lock_point(&input, 540, H-1, 8);
    lock_point(&input, 540, TOP+VIEW-108, 8);
    lock_point(&input, 540, TOP+VIEW-108, -1);
    assert(!forwarding.edge && !gestures && activity == previous);
    /* A second finger, even within one report, must break a standby
     * tap pair. The next clean pair must still reach MCE. */
    contact_ms = 900;
    lock_point(&input, 250, TOP+400, 21);
    contact_ms += 40;
    lock_point(&input, 250, TOP+400, -1);
    assert(guard.taps.last && !gestures);
    contact_ms += 80;
    lock_point(&input, 250, TOP+400, 22);
    assert(select_slot(&input, 1));
    tracking_id(&input, 23);
    tracking_id(&input, -1);
    assert(select_slot(&input, 0));
    contact_ms += 40;
    lock_point(&input, 250, TOP+400, -1);
    assert(!guard.taps.last && !guard.taps.down && !gestures && activity == previous);
    contact_ms = 1200;
    lock_point(&input, 250, TOP+400, 9);
    contact_ms += 40;
    lock_point(&input, 250, TOP+400, -1);
    assert(!gestures && activity == previous);
    contact_ms += 170;
    lock_point(&input, 250, TOP+400, 10);
    contact_ms += 40;
    lock_point(&input, 250, TOP+400, -1);
    assert(gestures == 1 && activity == previous && guard.standby);
    service_event(channel[1], SCREEN_AWAKE);
    assert(lock_tick(2900, &wake) && !guard.standby && wake);
    lock_point(&input, 540, H-1, 6);
    assert(t.state == MARGIN && !forwarding.edge);
    lock_point(&input, 540, TOP+VIEW-108, 6);
    assert(t.state == FORWARD && forwarding.edge && forwarding.origin == layer);
    lock_point(&input, 540, TOP+VIEW-108, -1);
    assert(gestures == 1 && !forwarding.edge);
    XEvent button;
    assert(XCheckTypedWindowEvent(client, bottom, ButtonPress, &button));
    assert(button.xbutton.x_root == CANVAS_W-1 && button.xbutton.y_root == 479-ui_x(540));
    assert(XCheckTypedWindowEvent(client, bottom, ButtonRelease, &button));
    assert(button.xbutton.x_root == ui_y(TOP+VIEW-108) && button.xbutton.y_root == 479-ui_x(540));
#ifdef LOCK_STRESS
    for (int i = 0; i < 1024; ++i) {
        int x = 25 + i % (W-100);
        lock_point(&input, x, H-1-i%TOP, i+10);
        lock_point(&input, x, TOP+VIEW-123, i+10);
        lock_point(&input, x, TOP+VIEW-123, -1);
        assert(XCheckTypedWindowEvent(client, bottom, ButtonPress, &button));
        assert(button.xbutton.x_root == CANVAS_W-1 && button.xbutton.y_root == 479-ui_x(x));
        assert(XCheckTypedWindowEvent(client, bottom, ButtonRelease, &button));
        assert(lock_is_ready() && !forwarding.edge && gestures == 1);
        check_focus(app);
    }
#endif
    lock_point(&input, 3, TOP+462, 1);
    lock_point(&input, 900, TOP+462, 1);
    lock_point(&input, 900, TOP+462, -1);
    assert(forwarding.origin == layer && !returning);
    XUnmapWindow(client, layer);
    XSync(client, False);
    inspect();
    assert(lock_tick(3030, &wake) && locking() && !lock_is_ready());
    assert(lock_tick(3050, &wake) && guard.phase == LOCKED);
    service_event(channel[1], SCREEN_OFF);
    assert(lock_tick(3070, &wake) && !locking() && !returning);
    lock_point(&input, 3, TOP+462, 2);
    lock_point(&input, 880, TOP+462, 2);
    lock_point(&input, 880, TOP+462, -1);
    assert(forwarding.origin == app && !returning && front == CALC);
    XRaiseWindow(client, home);
    XSync(client, False);
    inspect();
    assert(front == DESKTOP && returning == 1 && !errors);
    check_focus(app);
    /* No second source of activation, even when a stale request exists. */
    FILE *request = fopen("raise.calc", "wx");
    assert(request && !fclose(request));
    inspect();
    XEvent activation;
    assert(front == DESKTOP && !XCheckTypedEvent(client, ClientMessage, &activation));
    assert(!unlink("raise.calc"));
    XRaiseWindow(client, app);
    XSync(client, False);
    inspect();
    assert(front == CALC && !errors);
    /* Losing the lock window alone may never grant a successful unlock. */
    guard.phase = LOCKED;
    assert(lock_tick(4000, &wake) && !lock_is_ready());
    assert(!lock_tick(5501, &wake) && locking());
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
    /* Late and updated _NET_WM_PID must invalidate the foreground cache. */
    Window late = make_window("lateapp", CANVAS_W, CANVAS_H, 0x112233);
    assert(active_app.window == None && active_app.pid == 0);
    unsigned long first_pid = 1234, second_pid = 5678;
    XChangeProperty(client, late, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&first_pid, 1);
    XSync(client, False);
    inspect();
    assert(active_app.window == late && active_app.pid == 1234 && !errors);
    inspect();
    assert(active_app.window == late && active_app.pid == 1234 && !errors);
    XChangeProperty(client, late, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&second_pid, 1);
    XSync(client, False);
    inspect();
    assert(active_app.window == late && active_app.pid == 5678 && !errors);
    /* A new client needs neither a known WM_CLASS nor a permanent size.
     * Change its owner while hidden and remap it below the size cutoff. */
    XUnmapWindow(client, late);
    XSync(client, False);
    inspect();
    inspect();
    assert(!active_app.window && !active_app.pid && !errors);
    second_pid = 9012;
    XChangeProperty(client, late, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&second_pid, 1);
    XResizeWindow(client, late, 32, 32);
    XMapWindow(client, late);
    XSync(client, False);
    inspect();
    inspect();
    assert(!active_app.window && !active_app.pid && !errors);
    XResizeWindow(client, late, CANVAS_W, CANVAS_H);
    XSync(client, False);
    inspect();
    assert(active_app.window == late && active_app.pid == second_pid && !errors);
    Window ime_overlay = make_window("meego-im-uiserver", CANVAS_W, CANVAS_H, 0);
    XChangeProperty(client, ime_overlay, pid_atom, XA_CARDINAL, 32, PropModeReplace,
                    (unsigned char *)&first_pid, 1);
    XSync(client, False);
    inspect();
    assert(keyboard == ime_overlay && active_app.window == late && active_app.pid == second_pid);
    XRaiseWindow(client, home);
    XSync(client, False);
    inspect();
    assert(!active_app.window && !active_app.pid && !errors);
    XRaiseWindow(client, late);
    XSync(client, False);
    inspect();
    assert(active_app.window == late && active_app.pid == second_pid && !errors);
    XDestroyWindow(client, ime_overlay);
    XDestroyWindow(client, late);
    XSync(client, False);
    inspect();
    /* Client exit + exact XID reuse must invalidate both pid_cache and pid_watched. */
    Display *c1 = XOpenDisplay(DisplayString(d));
    assert(c1);
    Window w1 = XCreateSimpleWindow(c1, DefaultRootWindow(c1), 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0x223344);
    XClassHint ch1 = {"xidapp", "Xidapp"};
    XSetClassHint(c1, w1, &ch1);
    unsigned long p1 = 2222, p2 = 3333, p3 = 4444;
    Atom c1_pid = XInternAtom(c1, "_NET_WM_PID", False);
    XChangeProperty(c1, w1, c1_pid, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)&p1, 1);
    XSync(c1, False);
    XMapRaised(client, w1);
    XSync(client, False);
    inspect();
    assert(active_app.window == w1 && active_app.pid == 2222 && !errors);
    XCloseDisplay(c1);
    Display *c2 = XOpenDisplay(DisplayString(d));
    assert(c2);
    Window w2 = XCreateSimpleWindow(c2, DefaultRootWindow(c2), 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0x334455);
    assert(w2 == w1);
    XClassHint ch2 = {"xidapp", "Xidapp"};
    XSetClassHint(c2, w2, &ch2);
    Atom c2_pid = XInternAtom(c2, "_NET_WM_PID", False);
    XChangeProperty(c2, w2, c2_pid, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)&p2, 1);
    XSync(c2, False);
    XMapRaised(client, w2);
    XSync(client, False);
    inspect();
    assert(active_app.window == w2 && active_app.pid == 3333 && !errors);
    XCloseDisplay(c2);
    Display *c3 = XOpenDisplay(DisplayString(d));
    assert(c3);
    Window w3 = XCreateSimpleWindow(c3, DefaultRootWindow(c3), 0, 0, CANVAS_W, CANVAS_H, 0, 0, 0x445566);
    assert(w3 == w1);
    XClassHint ch3 = {"xidapp", "Xidapp"};
    XSetClassHint(c3, w3, &ch3);
    XSync(c3, False);
    XMapRaised(client, w3);
    XSync(client, False);
    inspect();
    assert(active_app.window == None && active_app.pid == 0 && !errors);
    Atom c3_pid = XInternAtom(c3, "_NET_WM_PID", False);
    XChangeProperty(c3, w3, c3_pid, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)&p3, 1);
    XSync(c3, False);
    inspect();
    assert(active_app.window == w3 && active_app.pid == 4444 && !errors);
    XCloseDisplay(c3);
    inspect();
    puts("PASS foreground _NET_WM_PID late-set, update and XID reuse invalidation");
#endif
    close(channel[1]);
    close(0);
    stop_damage();
    XCloseDisplay(client);
    XCloseDisplay(d);
    puts("PASS X11 observe-only display, overlay swap, original swipe input and lock ordering");
}
