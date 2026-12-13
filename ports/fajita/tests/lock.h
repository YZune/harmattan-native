/* Exercise the real stacking manager with an ordinary X window and the
 * socket protocol. No proprietary application is required on the host. */
static long ready = 100;
#include "../lock_session.h"

static void lock_point(struct contacts *c, int x, int y, int id) {
    tracking_id(c, id);
    c->slot[c->current].x = x;
    c->slot[c->current].y = y;
    handle(route_contacts(c, &t, 1), &t);
    XSync(d, False);
}

static void service_event(int fd, unsigned char value) {
    assert(send(fd, &value, 1, 0) == 1);
}

static void expect_command(int fd, int expected) {
    unsigned char value = 0;
    assert(recv(fd, &value, 1, MSG_DONTWAIT) == 1 && value == expected);
}

static void check_fullscreen(Window w, long action, int expected) {
    XEvent msg = {0};
    msg.xclient.type = ClientMessage;
    msg.xclient.message_type = net_state;
    msg.xclient.window = w;
    msg.xclient.format = 32;
    msg.xclient.data.l[0] = action;
    msg.xclient.data.l[2] = fullscreen;
    assert(XSendEvent(client, root, False, SubstructureNotifyMask, &msg));
    XSync(client, False);
    inspect();
    XSync(d, False);
    Atom type;
    int format;
    unsigned long n, left;
    unsigned char *value = NULL;
    assert(XGetWindowProperty(client, w, net_state, 0, 4, False, XA_ATOM, &type,
                              &format, &n, &left, &value) == Success);
    assert(type == XA_ATOM && format == 32 && !left && n == 1UL + expected);
    assert(((Atom *)value)[0] == XInternAtom(client, "_NET_WM_STATE_MODAL", True));
    assert(!expected || ((Atom *)value)[1] == fullscreen);
    XFree(value);
    assert(win[DCP_APP] == w);
    check_wm_state(w, NormalState);
}

static void standby_tap(struct contacts *input, long now, int x, int duration) {
    contact_ms = now;
    lock_point(input, x, 1180, 352);
    contact_ms += duration;
    lock_point(input, x, 1180, -1);
}

static long check_standby(int fd, struct contacts *input, Window layer, int edge) {
    int wake;
    long now = guard.activity + STANDBY_MS;
    service_event(fd, SCREEN_OPTIONS | SHOW_CLOCK);
    assert(lock_tick(now - 1, 1, &wake) && lock_is_ready() && !guard.standby);
    assert(lock_tick(now, 1, &wake) && !lock_is_ready() && locking());
    expect_command(fd, SCREEN_STANDBY);
    service_event(fd, SCREEN_DIMMED);
    assert(lock_tick(now + 10, 1, &wake) && !wake && guard.standby && lock_is_ready());
    standby_tap(input, now + 40, 460, 60);
    standby_tap(input, now + 180, 460, 60);
    assert(lock_tick(now + 300, 1, &wake) && !guard.tapped && !wake);
    service_event(fd, SCREEN_OPTIONS | SHOW_CLOCK | DOUBLE_TAP);
    assert(lock_tick(now + 320, 1, &wake) && guard.standby);
    standby_tap(input, now + 400, 460, 50);
    standby_tap(input, now + 550, 750, 50); /* Too far away. */
    standby_tap(input, now + 660, 750, 360); /* Held too long. */
    standby_tap(input, now + 1150, 460, 70);
    standby_tap(input, now + 1800, 460, 70); /* Too late. */
    assert(!guard.tapped && lock_is_ready() && guard.standby);
    if (!edge) {
        standby_tap(input, now + 1950, 465, 70);
        assert(guard.tapped);
    } else if (edge == 1)
        service_event(fd, SCREEN_KEY);
    else if (edge == 2)
        service_event(fd, SCREEN_OPTIONS);
    assert(lock_tick(now + 2100, 1, &wake) && locking() && !can_leave());
    if (edge != 3) {
        expect_command(fd, SCREEN_WAKE);
        assert(!lock_is_ready());
        service_event(fd, SCREEN_AWAKE);
        assert(lock_tick(now + 2120, 1, &wake) && wake && !guard.standby);
    } else
        assert(guard.standby); /* An edge swipe still works from the clock. */
    assert(lock_is_ready());
    check_focus(layer);
    verify_buttons(0, layer, 0, 0);
    return now + 2200;
}

static void check_lock(Window home) {
    int channel[2], wake;
    assert(socketpair(AF_UNIX, SOCK_DGRAM, 0, channel) == 0);
    int saved = dup(0);
    assert(saved >= 0 && dup2(channel[0], 0) == 0);
    struct contacts input;
    assert(init_contacts(&input, 4, 2));
    Window dcp = make_window("duicontrolpanel.launch", WIDTH, HEIGHT, 0x315273);
    assert(front == DCP_APP && can_leave());
    Atom modal = XInternAtom(client, "_NET_WM_STATE_MODAL", False);
    XChangeProperty(client, dcp, net_state, XA_ATOM, 32, PropModeReplace,
                    (unsigned char *)&modal, 1);
    check_fullscreen(dcp, 1, 1);
    check_fullscreen(dcp, 1, 1);
    check_fullscreen(dcp, 2, 0);
    check_fullscreen(dcp, 2, 1);
    check_fullscreen(dcp, 0, 0);
    check_fullscreen(dcp, 9, 0);
    Window sheet = make_window("duicontrolpanel.launch", WIDTH, HEIGHT, 0x776633);
    assert(win[DCP_APP] == sheet && front == DCP_APP && dcp_parent == dcp);
    sample(1, 1000, 1);
    sample(770, 1000, 1);
    sample(770, 1000, 0);
    assert(front == DESKTOP && win[DCP_APP] == sheet && pixel(40, 540) == 0x102030);
    XRaiseWindow(client, sheet);
    XSync(client, False);
    inspect();
    check_focus(sheet);
    XDestroyWindow(client, sheet);
    XSync(client, False);
    inspect();
    assert(front == DCP_APP && win[DCP_APP] == dcp && !dcp_parent);
    check_focus(dcp);
    verify_buttons(0, dcp, 0, 0);
    service_event(channel[1], SCREEN_READY);
    service_event(channel[1], 15);
    assert(lock_tick(2500, 1, &wake) && !locking() && guard.delay == 15);
    Window layer = None;
#ifdef LOCK_STRESS
    enum { cycles = 1024 };
    _Static_assert(cycles / 4 >= TOP + EDGE, "cover the entire letterbox and inner margin");
#else
    enum { cycles = 4 };
#endif
    for (int step = 0; step < cycles; ++step) {
        int edge = step % 4;
        long now = 2600 + step * 38000L;
        if (edge == 1) {
            /* A short release during a contact waits until the gesture ends. */
            service_event(channel[1], SCREEN_KEY);
            assert(lock_tick(now - 50, 0, &wake) && !locking());
        } else if (edge >= 2) {
            assert(lock_tick(guard.activity + 14999, 1, &wake) && !locking());
        }
        assert(lock_tick(now, 1, &wake) && guard.phase == OPENING);
        expect_command(channel[1], SCREEN_OPEN);
        assert(!can_leave());
        if (!layer) {
            layer = make_window("sysuid", WIDTH, HEIGHT, 0x647586);
            XStoreName(client, layer, "Notification");
            XSync(client, False);
            inspect();
            assert(!guard.window);
            XStoreName(client, layer, "Screen Lock");
        } else {
            XMapRaised(client, layer);
        }
        if (edge % 2) {
            service_event(channel[1], SCREEN_ON);
            assert(lock_tick(now + 10, 1, &wake) && !lock_is_ready());
        }
        XSync(client, False);
        inspect();
        assert(guard.window == layer && front == DCP_APP);
        check_fullscreen(dcp, 1, 0);
        check_clients(clients_atom, (Window[]){home, dcp}, 2);
        lock_point(&input, 280, TOP + 384, 123);
        lock_point(&input, 280, TOP + 384, -1);
        verify_buttons(0, layer, 0, 0);
        if (!(edge % 2)) {
            assert(lock_tick(now + 20, 1, &wake) && !lock_is_ready());
            service_event(channel[1], SCREEN_ON);
        }
        assert(lock_tick(now + 30, 1, &wake) && lock_is_ready() && wake);
        check_focus(layer);
        service_event(channel[1], SCREEN_KEY);
        assert(lock_tick(now + 35, 1, &wake) && lock_is_ready() && wake);
        assert(pixel(4, 4) == 0x647586);
        now = check_standby(channel[1], &input, layer, edge);
        if (!edge) {
            /* Adding a second contact even past the unlock threshold cancels. */
            lock_point(&input, 1, 1100, 90);
            lock_point(&input, 670, 1100, 90);
            assert(sliding == layer && pixel(4, 100) == 0x315273);
            assert(select_slot(&input, 0));
            lock_point(&input, 10, 1100, 91);
            lock_point(&input, 10, 1100, -1);
            assert(select_slot(&input, 2));
            lock_point(&input, 670, 1100, -1);
            assert(lock_tick(now + 40, 0, &wake) && guard.easing);
            assert(lock_tick(now + 220, 0, &wake) && lock_is_ready());
            assert(!sliding && pixel(4, 100) == 0x647586);
        }
        /* Vary the distance from the physical edge. Include the black
         * bars, the first picture row and the last eligible edge pixel. */
        int side = (step / 4 + 2) % EDGE, vertical = (step / 4) % (TOP + EDGE);
        int x = edge == 0 ? side : edge == 1 ? W-1-side : 400;
        int y = edge == 2 ? vertical : edge == 3 ? H-1-vertical : 950;
        lock_point(&input, x, y, 99);
        lock_point(&input, 520, 1100, 99);
        assert(sliding == layer);
        lock_point(&input, 520, 1100, -1);
        assert(lock_tick(now+300, 0, &wake) && guard.easing && !lock_is_ready());
        lock_point(&input, 560, 960, 100);
        lock_point(&input, 560, 960, -1);
        assert(lock_tick(now+380, 0, &wake) && sliding);
        assert(lock_tick(now+470, 0, &wake) && guard.phase == CLOSING && !sliding);
        expect_command(channel[1], SCREEN_CLOSE);
        service_event(channel[1], SCREEN_OFF);
        assert(lock_tick(now+500, 1, &wake) && locking());
        XUnmapWindow(client, layer);
        XSync(client, False);
        inspect();
        assert(lock_tick(now+570, 1, &wake) && !locking() && wake && can_leave());
        check_focus(dcp);
        verify_buttons(0, layer, 0, 0);
        assert(pixel(4, 100) == 0x315273 && front == DCP_APP);
    }
    assert(guard.opens == cycles && guard.closes == cycles);
    long last = 2600 + cycles * 38000L;
    service_event(channel[1], SCREEN_KEY);
    assert(lock_tick(last, 1, &wake) && locking());
    assert(!lock_tick(last + 4001, 1, &wake) && !can_leave());
    assert(dup2(saved, 0) == 0);
    close(saved);
    close(channel[0]);
    close(channel[1]);
    XDestroyWindow(client, layer);
    XDestroyWindow(client, dcp);
    XSync(client, False);
    assert(!errors);
    puts("Screen lock acknowledgement, four edges, timeout and cancellation passed");
}
