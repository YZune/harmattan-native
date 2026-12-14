/* The original InputOnly window owns the gesture. XTEST forwards a
 * single pointer, including the first actual point past a black margin. */
static void forward_contact(struct action a, struct touch *t) {
    static int pressed;
    if (a.kind != DOWN && a.kind != MOVE && a.kind != UP)
        return;
    if (guard.standby && !pressed) {
        standby_contact(a, t, msec());
        if (guard.tapped) {
            if (!activity_event(1, 0))
                ++errors;
            guard.tapped = 0;
        }
        return;
    }
    if (a.kind == DOWN) {
        int x, y;
        Window child = None;
        if (!XTranslateCoordinates(d, root, root, ui_y(a.y), WIDTH - 1 - ui_x(a.x), &x, &y, &child))
            return;
        int edge = swipe_input(child);
        swipe_origin = None;
        swipe_released = 0;
        if ((!in_view(t->x0, t->y0) && !edge) ||
            (locking() && (!lock_is_ready() || (!edge && child != guard.window)))) {
            t->state = IGNORED;
            return;
        }
        if (edge) {
            swipe_origin = locking() ? guard.window : win[front];
            swipe_pressed = 1;
            guard.taps = (struct taps){0};
        }
    }
    if (a.kind != DOWN && !pressed)
        return;
    if ((a.kind == DOWN || a.kind == UP) && !activity_event(0, a.kind == DOWN))
        ++errors;
    XTestFakeMotionEvent(d, 0, ui_y(a.y), WIDTH - 1 - ui_x(a.x), 0);
    if (a.kind == DOWN) {
        XTestFakeButtonEvent(d, 1, True, 0);
        pressed = 1;
        if (a.y != t->y)
            XTestFakeMotionEvent(d, 0, ui_y(t->y), WIDTH - 1 - ui_x(t->x), 0);
    } else if (a.kind == UP) {
        XTestFakeButtonEvent(d, 1, False, 0);
        if (swipe_pressed && swipe_origin) {
            swipe_released = msec();
#ifdef UI_CHECK
            if (!locking() && t->state == IDLE && t->y0 < TOP + 32 && a.y - t->y0 > 24)
                printf("WM down=%lx dy=%d\n", swipe_origin, ui_y(a.y) - ui_y(t->y0 < TOP ? TOP : t->y0));
#endif
        }
        swipe_pressed = pressed = 0;
    }
    XFlush(d);
}
