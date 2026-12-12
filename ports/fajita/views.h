/* Diagnostic-only. Drag on the desktop with ordinary pointer events.
 * The original Home owns navigation, choosing a page and drawing its cards. */
static int flick(int dir) {
    if (front != DESKTOP || sliding || finger.state != IDLE)
        return 0;
    printf("HOME flick dir=%d\n", dir);
    int x = dir > 0 ? 40 : WIDTH - 40, y = 620;
    XTestFakeMotionEvent(d, 0, x, y, 0);
    XSync(d, False);
    usleep(65000);
    pointer(panel_x(x), panel_y(y), 1);
    usleep(45000);
    for (int i = 1; i <= 16; ++i) {
        pointer(panel_x(x + dir * i * 25), panel_y(y), 1);
        usleep(17000);
        if (i % 4 == 0) {
            if (!present())
                return 0;
            Window base, child;
            int rx, ry, cx, cy;
            unsigned mask;
            if (!XQueryPointer(d, root, &base, &child, &rx, &ry, &cx, &cy, &mask))
                return 0;
            printf("PANNING xy=%d,%d fnv=%08x child=%lx buttons=%x\n", rx, ry, last_hash, child,
                   mask);
        }
    }
    pointer(panel_x(x + dir * 400), panel_y(y), 0);
    return !sliding && finger.state == IDLE;
}

static void choose_card(void) {
    /* When available, use the icon rectangle the original SwitcherButton
     * publishes on its real application window. Never raise the app directly. */
    int chosen = 0, x = 117, y = 187;
    Atom geometry = XInternAtom(d, "_NET_WM_ICON_GEOMETRY", False);
    for (int role = CALC; role <= NOTES; ++role) {
        if (!win[role])
            continue;
        Atom type = None;
        int format = 0;
        unsigned long count = 0, after = 0;
        unsigned char *raw = NULL;
        int rc = XGetWindowProperty(d, win[role], geometry, 0, 4, False, XA_CARDINAL, &type,
                                    &format, &count, &after, &raw);
        if (rc == Success && raw && type == XA_CARDINAL && format == 32 && count == 4 && !after) {
            const unsigned long *rect = (unsigned long *)raw;
            printf("CARD %s id=%lx xy=%lu,%lu wh=%lux%lu\n", name_of[role], win[role], rect[0],
                   rect[1], rect[2], rect[3]);
            if (!chosen && rect[0] < WIDTH && rect[1] < HEIGHT && rect[2] > 48 && rect[3] > 48 &&
                rect[2] <= WIDTH - rect[0] && rect[3] <= HEIGHT - rect[1]) {
                x = rect[0] + rect[2] / 2;
                y = rect[1] + rect[3] / 2;
                chosen = role;
            }
        }
        if (raw)
            XFree(raw);
    }
    printf("CARD tap source=%s\n", chosen ? name_of[chosen] : "top-left");
    tap(x, y);
}
