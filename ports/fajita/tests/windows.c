/* A client connection simulates the original WM on an isolated Xvfb. */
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
#define WITH_ORGANISER
#define WITH_HARDWARE
#define WITH_RETAIL_UI
static unsigned activity, gestures;
static int activity_event(int gesture, int pressed) {
    assert(gesture == 0 || gesture == 1);
    assert(pressed == 0 || pressed == 1);
    if (gesture)
        ++gestures;
    else
        ++activity;
    return 1;
}
/* A host Xvfb has no evdev. Only this test client synthesizes pointer events. */
#include "../contacts.h"
static int panel_contact(const struct contacts *input, struct action a);
static Display *client;
#ifdef FAJITA_LINUX_739
#include <xcb/xcbext.h>
/* Withdraw a real window on the other connection after submission of a
 * complete batch, without depending on a sleep or a racing test thread. */
static Window withdraw_on_reply;
static void *observed_reply(xcb_connection_t *c, unsigned sequence, xcb_generic_error_t **error) {
    void *reply = xcb_wait_for_reply(c, sequence, error);
    if (withdraw_on_reply) {
        XUnmapWindow(client, withdraw_on_reply);
        XSync(client, False);
        withdraw_on_reply = None;
    }
    return reply;
}
#define xcb_wait_for_reply observed_reply
#endif
#include "../windows.h"
#undef xcb_wait_for_reply

static int panel_contact(const struct contacts *input, struct action a) {
    assert(a.kind == UP || (input && input->live == 1));
    return XTestFakeMotionEvent(d, 0, ui_y(a.y), WIDTH - 1 - ui_x(a.x), 0) &&
           (a.kind == MOVE || XTestFakeButtonEvent(d, 1, a.kind == DOWN, 0));
}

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
static void check_focus(Window expected) {
    Window f;
    int revert;
    assert(XGetInputFocus(d, &f, &revert));
    assert(f == expected);
}
#include "lock.h"
#include "observer.h"

int main(int argc, char **argv) {
    assert(argc == 2 && argv[1][0] == ':' && strlen(argv[1]) >= 2);
    assert(XInitThreads());
    d = XOpenDisplay(argv[1]);
    client = XOpenDisplay(argv[1]);
    assert(d && client && DisplayWidth(d, 0) == CANVAS_W && DisplayHeight(d, 0) == CANVAS_H);
    root = DefaultRootWindow(d);
    XSetErrorHandler(xerror);
    assert(observer_init());
    assert(start_damage());
    assert(need_frame(0, 1));
    XSync(d, False);
    assert(!need_frame(80, 0) && idle_skips == 1);
    assert(need_frame(1300, 0));
    XSync(d, False);
    check_observer();
    return 0;
}
