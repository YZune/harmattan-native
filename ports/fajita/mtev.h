/* The ARM32 mtev driver reads type A events from the kernel. Preserve the
 * final active position and end the sequence with a separate BTN_TOUCH=0. */

static int panel_contact(int x, int y, int start, int active) {
    static int last_x, last_y;
    if (active) {
        last_x = x;
        last_y = y;
    }
    struct input_event frame[] = {
        {.type = EV_KEY, .code = BTN_TOUCH, .value = 1},
        {.type = EV_ABS, .code = ABS_X, .value = last_x},
        {.type = EV_ABS, .code = ABS_Y, .value = last_y},
        {.type = EV_ABS, .code = ABS_MT_POSITION_X, .value = last_x},
        {.type = EV_ABS, .code = ABS_MT_POSITION_Y, .value = last_y},
        {.type = EV_ABS, .code = ABS_MT_TOUCH_MAJOR, .value = 1},
        {.type = EV_ABS, .code = ABS_MT_TRACKING_ID, .value = 0},
        {.type = EV_SYN, .code = SYN_MT_REPORT},
        {.type = EV_SYN, .code = SYN_REPORT},
        {.type = EV_KEY, .code = BTN_TOUCH, .value = 0},
        {.type = EV_SYN, .code = SYN_REPORT}
    };
    int first = start ? 0 : active ? 1 : 3;
    ssize_t len = ((active ? 9 : 11) - first) * sizeof *frame;
    return write(PANEL_FD, frame + first, len) == len;
}
