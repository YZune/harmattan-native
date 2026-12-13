/* Dedicated offline check. Never accept remote commands or real contacts. */
static void ui_point(int x, int y, int down) {
    static struct contacts input;
    static int id;
    if (!input.count)
        init_contacts(&input, 4, 2);
    struct point *p = &input.slot[input.current];
    if (down && p->id < 0)
        tracking_id(&input, ++id);
    if (!down)
        tracking_id(&input, -1);
    p->x = x;
    p->y = y;
    guard.activity = msec();
    handle(route_contacts(&input, &finger, 1), &finger);
    XSync(d, False);
}

static void ui_drag(int x, int y, int dx, int dy) {
    for (int i = 0; i <= 12; ++i) {
        ui_point(panel_x(x + dx*i/12), panel_y(y + dy*i/12), 1);
        usleep(21000);
        if (!need_frame(msec(), 1) || !present_frame(NULL))
            ++errors;
    }
    ui_point(0, 0, 0);
}

static void ui_tap(int x, int y) {
    ui_point(panel_x(x), panel_y(y), 1);
    usleep(100000);
    ui_point(0, 0, 0);
}

static void ui_shot(const char *label) {
    static int index;
    if (!need_frame(msec(), 1) || !present_frame(NULL) || !capture(index)) {
        printf("UI_TEST failed=%s\n", label);
        return;
    }
    printf("UI_TEST image=%d label=%s front=%s window=%lx lock=%lx phase=%d hash=%08x\n",
           index++, label, name_of[front], win[front], guard.window, guard.phase, last_hash);
}

/* Fixed actions only. Times are measured from the first valid Home frame. */
enum test_action { IMAGE, TOUCH, TWICE, STROKE, MAPS, KEY, LAUNCH, MINIMIZE };
struct test_step {
    int when;
    enum test_action action;
    const char *label;
    int x, y, dx, dy;
};
#define SNAP(at, name) {at, IMAGE, #name, 0, 0, 0, 0}
#define SETTINGS(at) {at, LAUNCH, NULL, 297, 101, 0, 0}
#define LEAVE(at) {at, MINIMIZE, NULL, 2, 420, 385, 0}
#define BACK(at) PRESS(at, 43, 816)
#define PRESS(at, x, y) {at, TOUCH, NULL, x, y, 0, 0}
#define SWIPE(at, x, y, dx, dy) {at, STROKE, NULL, x, y, dx, dy}
static const struct test_step steps[] = {
    SNAP(1500, home), SNAP(4600, lock),
    SWIPE(5250, 2, 390, 70, 0), SNAP(6250, cancel),
    SWIPE(6800, 2, 390, 395, 0), SNAP(8100, unlocked),
    SETTINGS(8650), SNAP(11300, settings), {12000, MAPS, NULL, 0, 0, 0, 0},
    SWIPE(12500, 321, 167, -145, 0), SNAP(13900, light),
    PRESS(14400, 167, 251), SNAP(15900, phone),
    PRESS(16500, 168, 214), SNAP(18300, display),
    PRESS(18800, 226, 146), SNAP(19600, timeout), PRESS(20200, 110, 341),
    SNAP(21300, short_timeout), BACK(21900), PRESS(23200, 166, 136), SNAP(25400, battery),
    BACK(26100), BACK(27300), PRESS(28500, 160, 510), SNAP(30200, language),
    PRESS(30900, 155, 136), SNAP(32900, clock),
    PRESS(33500, 217, 305), SNAP(34400, hour_menu), PRESS(35000, 80, 437),
    SNAP(36800, twelve), BACK(37500), PRESS(38700, 178, 215), SNAP(41000, region),
    BACK(41700), PRESS(43000, 172, 296), SNAP(46200, input),
    BACK(47000), BACK(48300), PRESS(49600, 157, 592), SNAP(51700, apps),
    PRESS(52500, 174, 136), SNAP(54600, calendar), BACK(55200), BACK(56500),
    PRESS(57900, 168, 670), SNAP(59300, notification),
    PRESS(59800, 168, 135), SNAP(61400, privacy), BACK(61900),
    PRESS(62900, 168, 216), SNAP(64400, events), BACK(64900), BACK(65900),
    PRESS(67000, 171, 350), SNAP(68900, tones), BACK(69500),
    PRESS(70600, 149, 750), SNAP(72600, about), BACK(73200),
    PRESS(74400, 223, 430), SNAP(77700, wallpaper),
    PRESS(78200, 228, 186), SNAP(80200, preview),
    LEAVE(80800), SNAP(82300, editor_home),
    SETTINGS(83000), SNAP(84900, reopened),
    PRESS(85500, 90, 35), SNAP(87000, discarded),
    PRESS(87600, 228, 186), SNAP(89500, chosen),
    PRESS(90000, 390, 35), SNAP(92100, applied),
    BACK(92800), SNAP(94800, root),
    SNAP(110000, over_dcp), SNAP(125400, standby),
    PRESS(126000, 206, 475), SNAP(127000, single),
    {127500, TWICE, NULL, 206, 475, 0, 0}, SNAP(129200, woken),
    SWIPE(129800, 477, 450, -390, 0), SNAP(131500, resumed),
    LEAVE(132100), SNAP(133800, final_home),
    {134500, KEY, NULL, 0, 0, 0, 0}, SNAP(136500, last_lock),
    SWIPE(137400, 220, 853, 0, -699), SNAP(139500, last_home),
};

static void ui_check(long now) {
    static unsigned step;
    static enum role expected = DESKTOP;
    static Window editor;
    if (step >= sizeof steps / sizeof steps[0] || now - ready < steps[step].when ||
        guard.easing || guard.switching || guard.phase == OPENING || guard.phase == CLOSING)
        return;
    const struct test_step *op = &steps[step++];
    if (front != expected) {
        printf("UI_TEST failed=foreground\n");
        step = sizeof steps / sizeof steps[0];
        return;
    }
    switch (op->action) {
    case IMAGE:
        ui_shot(op->label);
        if (!strcmp(op->label, "preview"))
            editor = win[DCP_APP];
        if ((!strcmp(op->label, "preview") || !strcmp(op->label, "reopened") ||
             !strcmp(op->label, "chosen")) && (!dcp_parent ||
              (!strcmp(op->label, "reopened") && editor != win[DCP_APP]))) {
            printf("UI_TEST failed=editor\n");
            step = sizeof steps / sizeof steps[0];
        }
        break;
    case LAUNCH:
        expected = DCP_APP;
        ui_tap(op->x, op->y);
        break;
    case MINIMIZE:
        expected = DESKTOP;
        ui_drag(op->x, op->y, op->dx, op->dy);
        break;
    case TOUCH: ui_tap(op->x, op->y); break;
    case TWICE:
        ui_tap(op->x, op->y);
        usleep(90000);
        ui_tap(op->x, op->y);
        break;
    case STROKE: ui_drag(op->x, op->y, op->dx, op->dy); break;
    case MAPS:
    case KEY: {
        const char *path = op->action == MAPS ? "/run/ui-inspect" : "/run/ui-key";
        int f = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (f < 0)
            printf("UI_TEST failed=signal\n");
        else
            close(f);
        break;
    }
    }
}
