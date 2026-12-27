/* Exercise slots above the mtev ID limit as well as IDs that cannot
 * be forwarded unchanged. The actual panel and replay share input_report. */
static struct contacts simulated;

static void ui_slot(int slot, int x, int y, int down) {
    static int id = 4096;
    if (!simulated.count)
        init_contacts(&simulated, 10, 8);
    if (!select_slot(&simulated, slot)) {
        ++errors;
        return;
    }
    struct point *p = &simulated.slot[slot];
    if (down && p->id < 0)
        tracking_id(&simulated, ++id);
    if (!down)
        tracking_id(&simulated, -1);
    p->x = x;
    p->y = y;
}

static void ui_report(void) {
    input_report(&simulated, &finger, 1);
    XSync(d, False);
}

static void ui_point(int x, int y, int down) {
    ui_slot(8, x, y, down);
    ui_report();
}

static void ui_drag(int x, int y, int dx, int dy) {
    for (int i = 0; i <= 12; ++i) {
        ui_point(panel_x(x + dx*i/12), panel_y(y + dy*i/12), 1);
        usleep(21000);
        if (!need_frame(msec(), 1) || !render_frame(NULL, 0, -1))
            ++errors;
    }
    ui_point(0, 0, 0);
}

static void ui_tap(int x, int y) {
    ui_point(panel_x(x), panel_y(y), 1);
    usleep(100000);
    ui_point(0, 0, 0);
}
