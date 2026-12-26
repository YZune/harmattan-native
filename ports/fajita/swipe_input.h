// SPDX-License-Identifier: GPL-2.0-or-later
/* Nokia Swipe owns the InputOnly window. Rust supplies landscape coordinates
 * and orders the activity, panel and flush callbacks. */
static int swipe_target(int x, int y, uint64_t *id) {
    int local_x, local_y;
    Window child = None;
    if (!XTranslateCoordinates(d, root, root, x, y, &local_x, &local_y, &child))
        return -1;
    *id = child;
    return swipe_input(child);
}

#ifdef UI_CHECK
static void swipe_down(uint64_t origin, int dy) {
    printf("WM down=%lx dy=%d\n", (unsigned long)origin, dy);
}
#endif
