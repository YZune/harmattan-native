/* Home owns the four buttons, their hit tests and activation. The bridge
 * handles the hold gesture and the stacking that the N9 compositor supplied. */
enum { BAR_HEIGHT = 160, BAR_HOLD_MS = 350 };
static struct {
    Window window, owner, launching;
    long due;
    int x, y, pressed;
} bar;

static int bar_surface(Window w) {
    XWindowAttributes a;
    return w && XGetWindowAttributes(d, w, &a) && a.map_state == IsViewable &&
           !a.x && a.y == HEIGHT - BAR_HEIGHT && a.width == WIDTH && a.height == BAR_HEIGHT;
}

static void hide_bar(void) {
    if (!bar.owner)
        return;
    XWindowAttributes a;
    if (XGetWindowAttributes(d, bar.owner, &a))
        XMoveWindow(d, bar.owner, 0, 0);
    if (bar_surface(bar.window))
        XLowerWindow(d, bar.window);
    bar.owner = None;
    XFlush(d);
}

static void inspect_bar(Window window, enum role top) {
    if (bar.owner && (window != bar.window || win[top] != bar.owner || locking()))
        hide_bar();
    bar.window = window;
    if (bar.launching && win[top] != bar.launching) {
        /* A direct A -> B launch leaves A above Home. Keep B in front,
         * but make its next edge swipe reveal Home, just like a cold launch. */
        if (top >= CALC && win[DESKTOP] && application_window(bar.launching)) {
            XWindowChanges above = {.sibling = bar.launching, .stack_mode = Above};
            XConfigureWindow(d, win[DESKTOP], CWSibling | CWStackMode, &above);
        }
        bar.launching = None;
    }
}

static void bar_drag(const struct touch *t, long now) {
    if (!bar.window || !from_bottom(t) || shifted > -60 || shifted < -240 ||
        abs(t->x - t->x0) * 2 >= t->y0 - t->y) {
        bar.due = 0;
    } else if (!bar.due || abs(t->x - bar.x) > SLOP || abs(t->y - bar.y) > SLOP) {
        bar.due = now + BAR_HOLD_MS;
        bar.x = t->x;
        bar.y = t->y;
    }
}

static void bar_tick(struct touch *t, long now) {
    if (!bar.due || now < bar.due)
        return;
    bar.due = 0;
    XWindowAttributes a;
    if (locking() || t->state != SWIPING || !from_bottom(t) || !sliding ||
        sliding != win[front] || !application_window(sliding) || !bar_surface(bar.window) ||
        !XGetWindowAttributes(d, sliding, &a) || a.map_state != IsViewable)
        return;
    bar.owner = sliding;
    sliding = None;
    shifted = 0;
    t->state = IGNORED; /* Lifting the dragging finger must never choose a button. */
    XMoveWindow(d, bar.owner, 0, -BAR_HEIGHT);
    XRaiseWindow(d, bar.window);
    XFlush(d);
}

/* Swallow the entire next contact. Only deliver a completed single tap
 * over the visible helper. Tapping outside simply closes it. */
static void bar_contact(struct action a, struct touch *t, int cancelled) {
    if (a.kind == DOWN)
        bar.pressed = 1;
    if (cancelled || a.kind == UP || (a.kind == MOVE &&
        (abs(t->x - t->x0) > SLOP || abs(t->y - t->y0) > SLOP))) {
        int x, y;
        Window child;
        if (bar.owner && bar.pressed && !cancelled && a.kind == UP &&
            t->state == IDLE && ui_y(t->y0) >= HEIGHT - BAR_HEIGHT &&
            bar_surface(bar.window) &&
            XTranslateCoordinates(d, root, root, ui_x(t->x0), ui_y(t->y0), &x, &y, &child) &&
            child == bar.window) {
            XTestFakeMotionEvent(d, 0, x, y, 0);
            XTestFakeButtonEvent(d, 1, True, 0);
            XTestFakeButtonEvent(d, 1, False, 0);
            bar.launching = bar.owner;
        }
        hide_bar();
        bar.pressed = 0;
        if (t->state == FORWARD)
            t->state = IGNORED;
    }
}
