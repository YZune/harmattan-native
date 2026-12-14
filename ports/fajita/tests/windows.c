/* Actual X11 stacking and XTEST on a private Xvfb server. Solid-color test
 * windows deliberately contain no product content or simulated data. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/Xatom.h>
#include <X11/Xproto.h>
#include <X11/extensions/XTest.h>
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <strings.h>
#include <string.h>
#include <unistd.h>
#include "../touch.h"
#define IPC_DIR "."
#define WITH_ORGANISER
#define WITH_HARDWARE
#define WITH_RETAIL_UI
#include "../windows.h"

static Display *client;
static struct touch t;
static long contact_ms;
static long msec(void) { return contact_ms; }

static Window make_window(char *name, int w, int h, unsigned color) {
    Window result = XCreateSimpleWindow(client, DefaultRootWindow(client), 0, 0, w, h, 0, 0, color);
    XClassHint hint = {name, name};
    assert(XSetClassHint(client, result, &hint));
    XSelectInput(client, result, ButtonPressMask | ButtonReleaseMask | PointerMotionMask);
    XMapWindow(client, result);
    XSync(client, False);
    inspect();
    return result;
}
static void sample(int x, int y, int down) {
    struct action a = track(&t, down, x, y, can_leave());
    handle(a, &t);
    if (settle.kind) {
        assert(!down && (a.kind == RESET || a.kind == HOME));
        XWindowAttributes mid;
        int target = a.kind == HOME ? (t.dir ? t.dir * WIDTH : -HEIGHT) : 0;
        int start = shifted;
        settle_slide(contact_ms + 75, 0);
        assert(settle.kind && XGetWindowAttributes(d, sliding, &mid));
        assert((t.dir ? mid.x : mid.y) == target + (start - target)/4);
        settle_slide(contact_ms + 150, 0);
        assert(!settle.kind && !sliding);
    }
    XSync(d, False);
    XSync(client, False);
}
static unsigned pixel(int x, int y) {
    XImage *im = XGetImage(d, root, x, y, 1, 1, AllPlanes, ZPixmap);
    assert(im);
    unsigned c = XGetPixel(im, 0, 0);
    XDestroyImage(im);
    return c & 0xffffff;
}
static void check_focus(Window expected) {
    Window f;
    int revert;
    assert(XGetInputFocus(d, &f, &revert));
    assert(f == expected);
}
static void check_wm_state(Window w, long expected) {
    Atom type;
    int format;
    unsigned long n, left;
    unsigned char *bytes = NULL;
    XSync(d, False);
    assert(XGetWindowProperty(client, w, state_atom, 0, 2, False, state_atom, &type, &format, &n,
                              &left, &bytes) == Success);
    assert(type == state_atom && format == 32 && n == 2 && !left);
    assert(((long *)bytes)[0] == expected && !((long *)bytes)[1]);
    XFree(bytes);
}

static void check_clients(Atom prop, const Window *list, int length) {
    Atom type;
    int format;
    unsigned long n, left;
    unsigned char *bytes = NULL;
    XSync(d, False);
    assert(XGetWindowProperty(client, root, prop, 0, 32, False, XA_WINDOW, &type, &format, &n,
                              &left, &bytes) == Success);
    assert(type == XA_WINDOW && format == 32 && !left && n == (unsigned long)length);
    assert(!memcmp(list, bytes, n * sizeof(Window)));
    XFree(bytes);
}
static void check_hidden_pixmap(Window w, unsigned expected) {
    int major, minor;
    assert(XCompositeQueryVersion(client, &major, &minor));
    Pixmap pixmap = XCompositeNameWindowPixmap(client, w);
    assert(pixmap);
    XImage *im = XGetImage(client, pixmap, 0, 0, WIDTH, HEIGHT, AllPlanes, ZPixmap);
    assert(im);
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x)
            assert((XGetPixel(im, x, y) & 0xffffff) == expected);
    XDestroyImage(im);
    XFreePixmap(client, pixmap);
}
static void verify_buttons(int expected, Window w, int x, int y) {
    int press = 0, release = 0;
    XSync(client, False);
    while (XPending(client)) {
        XEvent e;
        XNextEvent(client, &e);
        if (e.type == ButtonPress || e.type == ButtonRelease) {
            assert(e.xbutton.window == w);
            assert(e.xbutton.x == x && e.xbutton.y == y);
            if (e.type == ButtonPress)
                press++;
            if (e.type == ButtonRelease)
                release++;
        }
    }
    assert(press == expected && release == expected);
}
#include "lock.h"
#ifdef WITH_MCOMPOSITOR
#include "observer.h"
#endif

static void show_shortcuts(struct contacts *input, Window app) {
    contact_ms = 600;
    lock_point(input, 480, H-1, 30);
    lock_point(input, 480, panel_y(695), 30);
    assert(bar.due == contact_ms + BAR_HOLD_MS);
    lock_point(input, 482, panel_y(696), 30);
    bar_tick(&t, contact_ms + BAR_HOLD_MS - 1);
    assert(sliding == app && !bar.owner);
    bar_tick(&t, contact_ms + BAR_HOLD_MS);
    assert(!sliding && bar.owner == app && t.state == IGNORED);
    lock_point(input, 480, panel_y(742), 30);
    lock_point(input, 480, panel_y(742), -1);
    inspect();
    assert(bar.owner == app && t.state == IDLE && !bar.pressed);
    assert(pixel(122, 693) == 0x224466 && pixel(122, 694) == 0x886622);
    check_focus(app);
    verify_buttons(0, None, 0, 0);
}

static void check_shortcuts(Window home) {
    struct contacts input;
    assert(init_contacts(&input, 2, 0));
    Window tray = make_window("meegotouchhome", WIDTH, BAR_HEIGHT, 0x886622);
    XMoveWindow(client, tray, 0, HEIGHT - BAR_HEIGHT);
    XSync(client, False);
    inspect();
    assert(bar.window == tray && !bar.owner && pixel(122, 730) == 0x102030);
    Window app = make_window("clock", WIDTH, HEIGHT, 0x224466);
    show_shortcuts(&input, app);
    lock_point(&input, 420, panel_y(300), 31);
    lock_point(&input, 420, panel_y(300), -1);
    assert(!bar.owner && pixel(122, 730) == 0x224466);
    show_shortcuts(&input, app);
    lock_point(&input, 420, panel_y(762), 32);
    lock_point(&input, 630, panel_y(762), 32);
    lock_point(&input, 630, panel_y(762), -1);
    assert(!bar.owner && !bar.pressed);
    show_shortcuts(&input, app);
    lock_point(&input, 420, panel_y(762), 33);
    assert(select_slot(&input, 1));
    lock_point(&input, 500, panel_y(762), 34);
    lock_point(&input, 500, panel_y(762), -1);
    assert(select_slot(&input, 0));
    lock_point(&input, 420, panel_y(762), -1);
    assert(!bar.owner && !bar.launching && !input.ignore);
    show_shortcuts(&input, app);
    lock_point(&input, 420, panel_y(762), 36);
    cancel_input(&t);
    lock_point(&input, 420, panel_y(762), -1);
    assert(!bar.owner && !bar.pressed && t.state == IDLE);
    show_shortcuts(&input, app);
    guard.phase = OPENING;
    inspect();
    assert(!bar.owner && pixel(122, 730) == 0x224466);
    guard.phase = UNLOCKED;
    show_shortcuts(&input, app);
    lock_point(&input, panel_x(420), panel_y(774), 35);
    lock_point(&input, panel_x(420), panel_y(774), -1);
    verify_buttons(1, tray, 420, 80);
    assert(!bar.owner && bar.launching == app);
    lock_point(&input, 420, panel_y(762), -1); /* Empty report during a cold launch. */
    Window launched = make_window("notes", WIDTH, HEIGHT, 0x335577);
    inspect();
    assert(front == NOTES && !bar.launching);
    check_clients(stack_atom, (Window[]){app, home, launched}, 3);
    sample(2, 950, 1);
    sample(810, 950, 1);
    sample(810, 950, 0);
    assert(front == DESKTOP && pixel(122, 730) == 0x102030);
    XDestroyWindow(client, launched);
    XDestroyWindow(client, app);
    XDestroyWindow(client, tray);
    XSync(client, False);
    inspect();
    assert(!bar.window && !bar.owner && !errors);
}

/* The card reader and the root reader can be in XShmGetImage at the
 * same time. A stale client XID must affect only the former connection. */
static void *read_card(void *arg) {
    Pixmap id = *(const Pixmap *)arg;
    thumbnail_reader = 1;
    Display *c = XOpenDisplay(DisplayString(d));
    assert(c && !shared_surface && attach_image(c, getuid()));
    for (int i = 0; i < 16; ++i) {
        assert(shared_image(id));
        assert(XGetPixel(shared_surface, 239, 417) == 0x112233);
    }
    assert(!shared_image(None));
    assert(shared_image(id) && !shm_failed);
    detach_surface();
    XCloseDisplay(c);
    return NULL;
}

/* Compare a translated pair to the actual X11 composition, then exercise
 * live damage on both the hidden Home and the foreground window. */
static void check_layers(Window home) {
    static unsigned images[2][HEIGHT][WIDTH];
    unsigned char *bytes = (unsigned char *)images;
    Window app = make_window("clock", WIDTH, HEIGHT, 0x112233);
    assert(win[CLOCK_APP] == app && win[DESKTOP] == home);
    assert(!layer_frame(bytes, 1));
    sliding = app;
    drag_window(app, 57, 0);
    assert(layer_frame(bytes, 1) && layers.captures == 2 && layers.x == 57);
    assert(images[0][25][16] == 0x102030 && images[1][25][16] == 0x112233);
    assert(pixel(16, 25) == 0x112233); /* no real movement */
    if (shared_surface) {
        pthread_t reader;
        assert(!pthread_create(&reader, NULL, read_card, &layers.pixmap[1]));
        for (int i = 0; i < 16; ++i) {
            assert(shared_image(layers.pixmap[0]));
            assert(XGetPixel(shared_surface, 239, 417) == 0x102030);
        }
        assert(!pthread_join(reader, NULL) && !shm_failed && !thumbnail_reader);
    }
    Display *observer = XOpenDisplay(DisplayString(d));
    int first, error, major, minor;
    assert(observer && XDamageQueryExtension(observer, &first, &error) &&
           XDamageQueryVersion(observer, &major, &minor));
    Damage monitor = XDamageCreate(observer, layers.pixmap[1], XDamageReportNonEmpty);
    XDamageSubtract(observer, monitor, None, None);
    XSync(observer, True);
    unsigned serial = layers.serial;
    drag_window(app, -15, 0);
    assert(layer_frame(bytes, 1) && layers.serial == serial && layers.x == -15);
    XSetWindowBackground(client, app, 0x115577);
    XClearArea(client, app, 10, 20, 43, 12, False);
    XSync(client, False);
    XSync(observer, False);
    assert(XPending(observer));
    XCloseDisplay(observer);
    XSync(layers.display, False);
    assert(layer_frame(bytes, 1) && layers.serial != serial && layers.captures == 3);
    assert(images[1][25][16] == 0x115577 && images[1][31][9] == 0x112233);
    XSetWindowBackground(client, home, 0x557799);
    XClearWindow(client, home);
    XSync(client, False);
    XSync(layers.display, False);
    assert(layer_frame(bytes, 1) && layers.captures == 4 && images[0][25][16] == 0x557799);
    Window popup = XCreateSimpleWindow(client, root, 0, 0, 8, 8, 0, 0, 0x010101);
    XMapRaised(client, popup);
    XSync(client, False);
    XSync(layers.display, False);
    assert(!layer_frame(bytes, 1) && layers.bypasses == 1 && !layers.display);
    assert(pixel(1, 1) == 0x010101 && pixel(1, 25) == 0x115577 && pixel(478, 25) == 0x557799);
    drag_window(app, 20, 0);
    assert(pixel(9, 25) == 0x557799);
    XDestroyWindow(client, popup);
    XMoveWindow(client, app, 0, 0);
    XSync(client, False);
    sliding = None;
    assert(!layer_frame(bytes, 1) && !layers.failed);
    XRectangle shape = {0, 0, WIDTH-1, HEIGHT};
    XShapeCombineRectangles(client, app, ShapeBounding, 0, 0, &shape, 1, ShapeSet, Unsorted);
    XSync(client, False);
    sliding = app;
    drag_window(app, 0, -17);
    assert(!layer_frame(bytes, 1) && layers.bypasses == 2);
    assert(pixel(15, HEIGHT-1) == 0x557799);
    sliding = None;
    assert(!layer_frame(bytes, 0) && !layers.owner);
    XDestroyWindow(client, app);
    XSetWindowBackground(client, home, 0x102030);
    XClearWindow(client, home);
    XSync(client, False);
    inspect();
    assert(!errors && pixel(20, 20) == 0x102030);
}

int main(int argc, char **argv) {
    assert(argc == 2 && argv[1][0] == ':' && strlen(argv[1]) >= 2);
    assert(XInitThreads());
    d = XOpenDisplay(argv[1]);
    client = XOpenDisplay(argv[1]);
    assert(d && client && DisplayWidth(d, 0) == CANVAS_W && DisplayHeight(d, 0) == CANVAS_H);
    root = DefaultRootWindow(d);
    XSetErrorHandler(xerror);
    assert(stacking_init());
    assert(start_damage());
    assert(need_frame(0, 1));
    XSync(d, False);
    assert(!need_frame(80, 0) && idle_skips == 1);
    assert(need_frame(1300, 0));
    XSync(d, False);
#ifdef WITH_MCOMPOSITOR
    check_observer();
    return 0;
#endif
    Atom type;
    int format;
    unsigned long n, left;
    unsigned char *features = NULL;
    assert(XGetWindowProperty(client, root, XInternAtom(client, "_NET_SUPPORTED", True), 0, 16,
                              False, XA_ATOM, &type, &format, &n, &left, &features) == Success);
    assert(type == XA_ATOM && format == 32 && n == 7 && !left);
    assert(((Atom *)features)[1] == active_atom);
    assert(((Atom *)features)[5] == net_state && ((Atom *)features)[6] == fullscreen);
    XFree(features);
    Window home = make_window("meegotouchhome", WIDTH, HEIGHT, 0x102030);
    assert(front == DESKTOP && !can_leave());
    XSync(d, False);
    assert(need_frame(1450, 0));
    XSync(d, False);
    assert(!need_frame(1500, 0));
    XClearArea(client, home, 5, 8, 32, 32, False);
    XSync(client, False);
    XSync(d, False);
    assert(need_frame(1550, 0) && display_reads == 4);
    assert(need_frame(1600, 1));
    int shared = attach_surface(getuid());
    for (int i = 0; i < 8; ++i) {
        XImage *image = desktop_image();
        assert(image && XGetPixel(image, 239, 417) == 0x102030);
        XPutPixel(image, 239, 417, 0xff7722);
        release_image(image);
    }
    assert(!shared || shared_frames == 8);
    printf("Shared surface reads %d\n", shared_frames);
    detach_surface();
    XImage *copy = desktop_image();
    assert(copy && XGetPixel(copy, 239, 417) == 0x102030);
    release_image(copy);
    check_layers(home);
    if (shared) {
        assert(attach_surface(getuid()));
        memset(&layers, 0, sizeof layers);
        check_layers(home);
        assert(layers.shared == 4);
        detach_surface();
    }
    Window auxiliary = make_window("meegotouchhome", 160, 480, 0x362436);
    XMoveWindow(client, auxiliary, 320, 0);
    XSync(client, False);
    assert(pixel(378, 122) == 0x362436);
    inspect();
    assert(pixel(378, 122) == 0x102030);
    XDestroyWindow(client, auxiliary);
    XSync(client, False);
    check_focus(home);
    sample(panel_x(69), panel_y(100), 1);
    sample(panel_x(69), panel_y(100), 0);
    verify_buttons(1, home, 69, 100);
    Window calc = make_window("calc", WIDTH, HEIGHT, 0x665544);
    check_clients(clients_atom, (Window[]){home, calc}, 2);
    check_clients(stack_atom, (Window[]){home, calc}, 2);
    assert(win[CALC] == calc && front == CALC && can_leave());
    check_focus(calc);
    assert(pixel(5, 200) == 0x665544);
    sample(1, 1000, 1);
    sample(210, 1000, 1);
    assert(sliding == calc && pixel(20, 200) == 0x102030 && pixel(200, 200) == 0x665544);
    sample(210, 1000, 0);
    assert(front == CALC && restored == 1 && !sliding && pixel(20, 200) == 0x665544);
    sample(1, 1000, 1);
    sample(820, 1004, 1);
    sample(820, 1004, 0);
    assert(front == DESKTOP && returning == 1 && pixel(250, 210) == 0x102030);
    check_clients(clients_atom, (Window[]){home, calc}, 2);
    check_clients(stack_atom, (Window[]){calc, home}, 2);
    check_hidden_pixmap(calc, 0x665544);
    check_focus(home);
    verify_buttons(0, 0, 0, 0);
    FILE *request = fopen("raise.calc", "wx");
    assert(request);
    fclose(request);
    inspect();
    inspect();
    assert(front == CALC && win[CALC] == calc && pixel(50, 210) == 0x665544);
    check_focus(calc);
    sample(W - 1, 1200, 1);
    sample(210, 1200, 1);
    assert(pixel(20, 200) == 0x665544 && pixel(460, 200) == 0x102030);
    sample(210, 1200, 0);
    assert(front == DESKTOP && returning == 2);
    XSetInputFocus(client, calc, RevertToParent, CurrentTime);
    XSync(client, False);
    inspect();
    inspect();
    assert(front == CALC && pixel(250, 210) == 0x665544);
    sample(3, 1080, 1);
    sample(750, 1080, 1);
    sample(750, 1080, 0);
    assert(front == DESKTOP && returning == 3);
    Window panel = make_window("meego-im-uiserver", WIDTH, HEIGHT, 0x443311);
    assert(front == DESKTOP && keyboard == panel && pixel(30, 250) == 0x102030);
    Window notes = make_window("Notes", WIDTH, HEIGHT, 0x113355);
    assert(front == NOTES && win[CALC] == calc && win[NOTES] == notes);
    assert(pixel(38, 122) == 0x443311);
    check_focus(notes);
    check_clients(stack_atom, (Window[]){calc, home, notes}, 3);
    XRectangle keyboard_area = {0, 536, WIDTH, HEIGHT - 536};
    XShapeCombineRectangles(client, panel, ShapeInput, 0, 0, &keyboard_area, 1, ShapeSet, Unsorted);
    XSync(client, False);
    inspect();
    assert(pixel(38, 122) == 0x113355 && pixel(38, 550) == 0x443311);
    /* Exercise the blank transition and a keyboard with a split candidate
     * bar as it maps above the settings page. Do not retain stale bounds. */
    Window settings_editor = make_window("fajita-settings", WIDTH, HEIGHT, 0x214365);
    assert(front == SETTINGS_APP);
#ifdef KEYBOARD_STRESS
    const int steps = 2048;
#else
    const int steps = 48;
#endif
    int shared_before = shared_frames, shared_expected = 0;
    for (int step = 0; step < steps; ++step) {
        /* Alternate capture paths. Servers without MIT-SHM must keep
         * working, and changing the local copy cannot affect the server. */
        if (step % 32 == 0) {
            detach_surface();
            if (step % 64 == 0)
                assert(attach_surface(getuid()) == shared);
        }
        XShapeCombineRectangles(client, panel, ShapeInput, 0, 0, NULL, 0, ShapeSet, Unsorted);
        XSync(client, False);
        inspect();
        assert(pixel(50, 600) == 0x214365);
        int top = 360 + (step * 23) % 257;
        XRectangle areas[] = {{0, top, 192, 45}, {276, top, WIDTH - 276, 45},
                              {0, top+45, WIDTH, HEIGHT - top - 45}};
        XShapeCombineRectangles(client, panel, ShapeInput, 0, 0, areas, 3, ShapeSet, Unsorted);
        XSync(client, False);
        inspect();
        assert(pixel(50, top+4) == 0x443311 && pixel(211, top+4) == 0x214365);
        assert(pixel(200, 700) == 0x443311 && pixel(200, top-1) == 0x214365);
        check_focus(settings_editor);
        if (step % 3 == 0) {
            XUnmapWindow(client, panel);
            XSync(client, False);
            inspect();
            assert(!keyboard);
            XMapWindow(client, panel);
            XSync(client, False);
            inspect();
            assert(keyboard == panel && pixel(51, 700) == 0x443311);
        }
        assert(need_frame(2000+step*25, 0));
        shared_expected += shared && step % 64 < 32;
        XImage *full = desktop_image();
        assert(full && (XGetPixel(full, 200, 700) & 0xffffff) == 0x443311);
        assert((XGetPixel(full, 211, top+4) & 0xffffff) == 0x214365);
        XPutPixel(full, 211, top+4, 0xffff00);
        release_image(full);
        assert(pixel(211, top+4) == 0x214365);
    }
    detach_surface();
    assert(shared_frames - shared_before == shared_expected);
    printf("Keyboard transitions %d shared %d ordinary %d\n", steps, shared_expected, steps - shared_expected);
    XDestroyWindow(client, settings_editor);
    XShapeCombineRectangles(client, panel, ShapeInput, 0, 0, &keyboard_area, 1, ShapeSet, Unsorted);
    XSync(client, False);
    inspect();
    assert(front == NOTES && pixel(38, 122) == 0x113355 && pixel(38, 550) == 0x443311);
    sample(panel_x(163), panel_y(575), 1);
    sample(panel_x(163), panel_y(575), 0);
    verify_buttons(1, panel, 163, 575);
    check_focus(notes);
    struct contacts keys;
    assert(init_contacts(&keys, 4, 2));
    keys.slot[2] = (struct point){5, panel_x(473), panel_y(666)};
    struct action pan = route_contacts(&keys, &t, 1);
    assert(pan.kind == DOWN && t.state == FORWARD);
    handle(pan, &t);
    keys.slot[2].x = panel_x(33);
    pan = route_contacts(&keys, &t, 1);
    assert(pan.kind == MOVE);
    handle(pan, &t);
    tracking_id(&keys, -1);
    pan = route_contacts(&keys, &t, 1);
    assert(pan.kind == UP);
    handle(pan, &t);
    XSync(d, False);
    XSync(client, False);
    int pressed = 0, released = 0;
    while (XPending(client)) {
        XEvent e;
        XNextEvent(client, &e);
        if (e.type == ButtonPress || e.type == ButtonRelease) {
            assert(e.xbutton.window == panel && e.xbutton.y == 666);
            assert(e.xbutton.x == (e.type == ButtonPress ? 473 : 33));
            pressed += e.type == ButtonPress;
            released += e.type == ButtonRelease;
        }
    }
    assert(pressed == 1 && released == 1 && front == NOTES);
    keys.slot[2] = (struct point){5, panel_x(242), panel_y(849)};
    assert(route_contacts(&keys, &t, 1).kind == DOWN);
    keys.slot[2].y = panel_y(352);
    assert(route_contacts(&keys, &t, 1).kind == MOVE);
    tracking_id(&keys, -1);
    assert(route_contacts(&keys, &t, 1).kind == UP && t.state == IDLE);
    keys.slot[2] = (struct point){6, panel_x(7), panel_y(535)};
    assert(route_contacts(&keys, &t, 1).kind == NONE && t.state == POSSIBLE);
    keys.slot[2].x = panel_x(409);
    assert(route_contacts(&keys, &t, 1).kind == DRAG);
    tracking_id(&keys, -1);
    assert(route_contacts(&keys, &t, 1).kind == HOME && t.state == IDLE);
    XUnmapWindow(client, panel);
    XSync(client, False);
    inspect();
    assert(!keyboard && pixel(38, 122) == 0x113355);
    check_wm_state(panel, WithdrawnState);
    check_wm_state(notes, NormalState);
    check_wm_state(calc, NormalState);
    XDeleteProperty(client, panel, state_atom);
    XMapWindow(client, panel);
    XSync(client, False);
    inspect();
    check_wm_state(panel, NormalState);
    assert(keyboard == panel && front == NOTES);
    assert(pixel(38, 122) == 0x113355 && pixel(38, 550) == 0x443311);
    sample(panel_x(80), panel_y(599), 1);
    sample(panel_x(80), panel_y(599), 0);
    verify_buttons(1, panel, 80, 599);
    check_focus(notes);
    XUnmapWindow(client, panel);
    XSync(client, False);
    inspect();
    check_wm_state(panel, WithdrawnState);
    XDestroyWindow(client, panel);
    Window popup = make_window("notes", 240, 341, 0x112233);
    check_clients(clients_atom, (Window[]){home, calc, notes}, 3);
    check_clients(stack_atom, (Window[]){calc, home, notes}, 3);
    assert(win[NOTES] == notes && pixel(10, 10) == 0x112233);
    XDestroyWindow(client, popup);
    XSync(client, False);
    inspect();
    sample(0, 1100, 1);
    sample(850, 1100, 1);
    sample(850, 1100, 0);
    assert(front == DESKTOP && returning == 4);
    check_hidden_pixmap(calc, 0x665544);
    check_hidden_pixmap(notes, 0x113355);
    check_clients(stack_atom, (Window[]){notes, calc, home}, 3);
    check_focus(home);
    verify_buttons(0, 0, 0, 0);
    XEvent msg = {0};
    msg.xclient.type = ClientMessage;
    msg.xclient.message_type = active_atom;
    msg.xclient.window = notes;
    msg.xclient.format = 8;
    assert(XSendEvent(client, root, False, SubstructureNotifyMask, &msg));
    XSync(client, False);
    inspect();
    inspect();
    assert(front == DESKTOP);
    msg.xclient.format = 32;
    msg.xclient.data.l[0] = 1;
    assert(XSendEvent(client, root, False, StructureNotifyMask, &msg));
    XSync(client, False);
    inspect();
    inspect();
    assert(front == NOTES && win[NOTES] == notes);
    check_focus(notes);
    /* A non-participating client stays mapped and receives no close. */
    sample(450, TOP + 2, 1);
    sample(455, TOP + 980, 1);
    assert(sliding == notes && pixel(140, 170) == 0x102030);
    sample(455, TOP + 980, 0);
    assert(!sliding && front == NOTES && dismissals == 0 && pixel(140, 170) == 0x113355);
    assert(XSetWMProtocols(client, notes, &delete_atom, 1));
    msg.xclient.message_type = close_atom;
    msg.xclient.data.l[0] = 13579;
    assert(XSendEvent(client, root, False, SubstructureNotifyMask, &msg));
    XSync(client, False);
    inspect();
    XSync(d, False);
    XSync(client, False);
    XEvent close;
    assert(XCheckTypedWindowEvent(client, notes, ClientMessage, &close));
    assert(close.xclient.message_type == protocols_atom &&
           close.xclient.data.l[0] == (long)delete_atom && close.xclient.data.l[1] == 13579);
    sample(530, TOP, 1);
    sample(528, TOP + 280, 1);
    sample(528, TOP + 280, 0);
    assert(!XCheckTypedWindowEvent(client, notes, ClientMessage, &close));
    assert(XTestFakeMotionEvent(d, 0, 297, 100, 0));
    sample(530, 4, 1);
    sample(528, TOP + 820, 1);
    sample(528, TOP + 820, 0);
    assert(XCheckTypedWindowEvent(client, notes, ClientMessage, &close));
    assert(close.xclient.message_type == protocols_atom &&
           close.xclient.data.l[0] == (long)delete_atom && close.xclient.data.l[1] == CurrentTime);
    assert(front == NOTES && dismissals == 1);
    check_focus(notes);
    Window pointer_root, hover;
    int mouse_x, mouse_y, rel_x, rel_y;
    unsigned buttons;
    assert(XQueryPointer(client, root, &pointer_root, &hover, &mouse_x, &mouse_y, &rel_x, &rel_y,
                         &buttons));
    assert(mouse_x == WIDTH / 2 && mouse_y == HEIGHT - 2 && !(buttons & Button1Mask));
    assert(pixel(10, 10) == 0x113355);
    sample(2, 1100, 1);
    sample(830, 1100, 1);
    sample(830, 1100, 0);
    assert(front == DESKTOP && returning == 5);
    Window time_app = make_window("Clock", WIDTH, HEIGHT, 0x445566);
    assert(front == CLOCK_APP && can_leave());
    sample(W - 3, 1050, 1);
    sample(160, 1050, 1);
    sample(160, 1050, 0);
    assert(front == DESKTOP && returning == 6);
    Window calendar = make_window("Organiser", WIDTH, HEIGHT, 0x13579b);
    assert(front == CALENDAR_APP && can_leave());
    sample(1, 1050, 1);
    sample(800, 1050, 1);
    sample(800, 1050, 0);
    assert(front == DESKTOP && returning == 7);
    check_clients(clients_atom, (Window[]){home, calc, notes, time_app, calendar}, 5);
    check_clients(stack_atom, (Window[]){calendar, time_app, notes, calc, home}, 5);
    check_hidden_pixmap(time_app, 0x445566);
    check_hidden_pixmap(calendar, 0x13579b);
    Window settings = make_window("Fajita-settings", WIDTH, HEIGHT, 0x103050);
    assert(front == SETTINGS_APP && can_leave());
    sample(1, 940, 1);
    sample(790, 940, 1);
    sample(790, 940, 0);
    assert(front == DESKTOP && returning == 8);
    check_hidden_pixmap(settings, 0x103050);
    XDestroyWindow(client, settings);
    XDestroyWindow(client, calendar);
    XDestroyWindow(client, time_app);
    XDestroyWindow(client, notes);
    XDestroyWindow(client, calc);
    XSync(client, False);
    inspect();
    assert(!win[NOTES] && !win[CALC] && front == DESKTOP && !errors);
    check_clients(clients_atom, (Window[]){home}, 1);
    for (enum role role = CONTACTS_APP; role < ROLE_COUNT; ++role) {
        unsigned color = 0x456780 + role;
        Window app = make_window((char *)name_of[role], WIDTH, HEIGHT, color);
        assert(front == role && can_leave() && can_edit(role) && win[role] == app);
        check_focus(app);
        if (role == MUSIC_APP) {
            sample(516, H-1, 1);
            sample(516, TOP+VIEW-320, 1);
            assert(shifted < 0 && sliding == app);
            sample(516, TOP+VIEW-320, 0);
            assert(front == MUSIC_APP && !sliding);
            sample(516, H-1, 1);
            sample(516, TOP+VIEW-820, 1);
            sample(516, TOP+VIEW-820, 0);
        } else {
            sample(1, 960, 1);
            sample(820, 960, 1);
        }
        if (role == CONTACTS_APP) {
            handle(track(&t, 0, 820, 960, can_leave()), &t);
            assert(settle.kind == HOME && sliding == app);
            struct contacts next;
            assert(init_contacts(&next, 2, 0));
            tracking_id(&next, 11);
            next.slot[0].x = panel_x(130);
            next.slot[0].y = panel_y(200);
            handle(route_contacts(&next, &t, 1), &t);
            assert(!settle.kind && !sliding && front == DESKTOP && t.state == FORWARD);
            tracking_id(&next, -1);
            handle(route_contacts(&next, &t, 1), &t);
            XSync(d, False);
            XSync(client, False);
            verify_buttons(1, home, 130, 200);
        } else if (role != MUSIC_APP)
            sample(820, 960, 0);
        assert(front == DESKTOP && !errors);
        check_hidden_pixmap(app, color);
        check_clients(clients_atom, (Window[]){home, app}, 2);
        XDestroyWindow(client, app);
        XSync(client, False);
        inspect();
        assert(!win[role] && !errors);
        check_clients(clients_atom, (Window[]){home}, 1);
    }
    Window closing = make_window("Contacts", WIDTH, HEIGHT, 0x3388bc);
    sample(1, 960, 1);
    sample(250, 960, 1);
    handle(track(&t, 0, 250, 960, can_leave()), &t);
    assert(settle.kind == RESET && sliding == closing);
    XDestroyWindow(client, closing);
    XSync(client, False);
    XSync(d, False);
    settle_slide(contact_ms+20, 0);
    assert(!settle.kind && !sliding && front == DESKTOP && !errors);
    check_shortcuts(home);
    check_lock(home);
    stop_damage();
    XCloseDisplay(client);
    XCloseDisplay(d);
    puts("PASS real X11 input, edges, focus, EWMH lists, hidden pixmaps, popup and WM_DELETE");
}
