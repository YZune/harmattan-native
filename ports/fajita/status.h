/* Diagnostic-only inspection. All drawing remains with sysuid and Qt. */
static unsigned long first_id(Window owner, const char *name) {
    Atom type = None;
    int format = 0;
    unsigned long count = 0, after = 0, id = 0;
    unsigned char *raw = NULL;
    Atom key = XInternAtom(d, name, True);
    if (owner && key &&
        XGetWindowProperty(d, owner, key, 0, 1, False, AnyPropertyType, &type, &format, &count,
                           &after, &raw) == Success &&
        raw && count == 1 && format == 32)
        id = *(unsigned long *)raw;
    if (raw)
        XFree(raw);
    return id;
}

static void status_info(void) {
    Window w = first_id(root, "_MEEGOTOUCH_STATUSBAR_PROPERTY_WINDOW");
    Pixmap p = first_id(w, "_MEEGOTOUCH_STATUSBAR_PIXMAP");
    Window parent;
    int x, y;
    unsigned width, height, border, depth;
    if (p && XGetGeometry(d, p, &parent, &x, &y, &width, &height, &border, &depth)) {
        printf("STATUS window=%lx pixmap=%lx size=%ux%u depth=%u\n", w, p, width, height, depth);
        if (width < WIDTH || width > 1024 || height != 72)
            return;
        XImage *source = XGetImage(d, p, 0, 0, width, height, AllPlanes, ZPixmap);
        if (source) {
            for (int i = 0; i < 2; ++i) {
                int ink[3] = {0};
                for (unsigned j = 0; j < width; ++j)
                    for (int row = i * 36; row < 36 * (i + 1); ++row)
                        if (XGetPixel(source, j, row) & 0xffffff)
                            ++ink[j < 320 ? 0 : j < WIDTH ? 1 : 2];
                printf("STATUS_INK row=%d left=%d right=%d extra=%d\n", i, ink[0], ink[1], ink[2]);
            }
            XDestroyImage(source);
        }
    } else
        printf("STATUS absent\n");
}
