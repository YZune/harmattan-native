/* Nokia Swipe owns the InputOnly window. The first actual point past
 * the black margin is forwarded with the contact at the edge. */
static int forward_contact(struct action a, struct touch *t, const struct contacts *input) {
    static int pressed;
    if (a.kind != DOWN && a.kind != MOVE && a.kind != UP)
        return pressed;
    if (guard.standby && !pressed) {
        if (standby_contact(&guard, a, t, msec()) && !activity_event(1, 0))
            ++errors;
        return 0;
    }
    if (a.kind == DOWN) {
        int x, y;
        Window child = None;
        if (!XTranslateCoordinates(d, root, root, ui_y(a.y), WIDTH - 1 - ui_x(a.x), &x, &y, &child))
            return 0;
        int edge = swipe_input(child);
        swipe_origin = None;
        swipe_released = 0;
        if (!lock_press(&guard, t, child, edge))
            return 0;
        if (edge) {
            swipe_origin = locking() ? guard.window : win[front];
            swipe_pressed = 1;
        }
    }
    if (a.kind != DOWN && !pressed)
        return 0;
    if ((a.kind == DOWN || a.kind == UP) && !activity_event(0, a.kind == DOWN))
        ++errors;
    if (!panel_contact(input, a))
        ++errors;
    if (a.kind == DOWN) {
        pressed = 1;
        if (a.y != t->y && !panel_contact(input, (struct action){MOVE, t->x, t->y}))
            ++errors;
    } else if (a.kind == UP) {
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
    return pressed;
}
