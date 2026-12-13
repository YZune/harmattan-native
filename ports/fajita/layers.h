/* During an owned edge drag, keep X11 focus, stacking, client pixmaps and
 * input at their original positions. Only translate the two visible images.
 * Everything except a plain pair of full-screen windows stays with X11. */
static struct {
    int enabled, x, y, failed, notify;
    Window owner;
    Display *display;
    Pixmap pixmap[2];
    Damage watch[2];
    unsigned serial, captures, shared, reuses, bypasses, samples;
} layers;

static void drag_window(Window w, int x, int y) {
    if (layers.enabled && w == sliding && (!layers.owner || layers.owner == w) && !layers.failed) {
        layers.owner = w;
        layers.x = x;
        layers.y = y;
    } else {
        XMoveWindow(d, w, x, y);
    }
}

static void close_layers(void) {
    /* A connection per gesture owns both named pixmaps, both damage
     * objects and shape subscriptions, including on a disappearing client. */
    if (layers.display)
        XCloseDisplay(layers.display);
    layers.display = NULL;
    layers.owner = None;
    layers.failed = 0;
}

static int open_layers(void) {
    int base, error, major, minor;
    Display *c = layers.display = XOpenDisplay(DisplayString(d));
    if (!c || !XCompositeQueryVersion(c, &major, &minor) || (!major && minor < 2) ||
        !XDamageQueryExtension(c, &base, &error) || !XDamageQueryVersion(c, &major, &minor) ||
        major < 1 || !XShapeQueryExtension(c, &major, &error))
        return 0;
    layers.notify = base + XDamageNotify;
    XSelectInput(c, root, SubstructureNotifyMask | StructureNotifyMask);
    Window r, parent, *children;
    unsigned n;
    if (!XQueryTree(c, root, &r, &parent, &children, &n))
        return 0;
    int found = 0;
    for (int i = (int)n - 1; i >= 0 && found < 2; --i) {
        XWindowAttributes a;
        Window w = children[i];
        if (!XGetWindowAttributes(c, w, &a))
            break;
        if (a.class == InputOnly || a.map_state != IsViewable)
            continue;
        if (w != (found ? win[DESKTOP] : layers.owner) || a.x || a.y || a.border_width ||
            a.width != WIDTH || a.height != HEIGHT || (a.depth != 24 && a.depth != 32) ||
            a.visual->class != TrueColor || a.visual->red_mask != 0xff0000 ||
            a.visual->green_mask != 0xff00 || a.visual->blue_mask != 0xff)
            break;
        Bool shaped, clipped;
        int x, y, cx, cy;
        unsigned width, height, cw, ch;
        XShapeSelectInput(c, w, ShapeNotifyMask);
        if (!XShapeQueryExtents(c, w, &shaped, &x, &y, &width, &height,
                                &clipped, &cx, &cy, &cw, &ch) || shaped || clipped)
            break;
        int j = 1 - found++;
        layers.pixmap[j] = XCompositeNameWindowPixmap(c, w);
        layers.watch[j] = XDamageCreate(c, w, XDamageReportNonEmpty);
    }
    XFree(children);
    XSync(c, False);
    return found == 2 && !layers.failed;
}

static int read_layers(unsigned char *pixels) {
    int dirty = layers.display ? 0 : 3;
    if (!layers.display && !open_layers())
        return 0;
    Display *c = layers.display;
    while (XPending(c)) {
        XEvent event;
        XNextEvent(c, &event);
        if (event.type != layers.notify)
            return 0; /* shape, map, restack, movement or removal */
        const XDamageNotifyEvent *change = (const XDamageNotifyEvent *)&event;
        dirty |= change->damage == layers.watch[0] ? 1 : 2;
    }
    /* Clear before reading via the bridge's existing private SHM segment.
     * Order the two connections so we cannot lose a racing redraw. */
    for (int i = 0; i < 2; ++i)
        if (dirty & (1 << i))
            XDamageSubtract(c, layers.watch[i], None, None);
    if (dirty && shared_surface)
        XSync(c, False);
    for (int i = 0; i < 2; ++i) {
        if (!(dirty & (1 << i)))
            continue;
        int shared = !layers.failed && shared_image(layers.pixmap[i]);
        XImage *im = shared ? shared_surface :
                     XGetImage(c, layers.pixmap[i], 0, 0, WIDTH, HEIGHT, AllPlanes, ZPixmap);
        if (!im)
            return 0;
        int ok = !layers.failed && im->bits_per_pixel == 32 && im->byte_order == LSBFirst &&
                 im->bytes_per_line == WIDTH*4;
        if (ok)
            memcpy(pixels + i * WIDTH * HEIGHT * 4, im->data, WIDTH * HEIGHT * 4);
        release_image(im);
        if (!ok)
            return 0;
        ++layers.captures;
        layers.shared += shared;
    }
    if (dirty && !++layers.serial)
        ++layers.serial;
    return !layers.failed;
}

/* The main loop still resolves every release, interruption, quick-launch
 * hold and unlock with real X requests. A changed stack is also materialized
 * immediately, then handled by the normal X path for the rest of this drag. */
static int layer_frame(unsigned char *pixels, int enabled) {
    if (layers.owner && layers.owner != sliding)
        close_layers();
    layers.enabled = enabled;
    if (!layers.owner || layers.failed)
        return 0;
    if (enabled && read_layers(pixels))
        return 1;
    Window w = layers.owner;
    close_layers();
    layers.owner = w;
    layers.failed = 1;
    ++layers.bypasses;
    XWindowAttributes a;
    if (XGetWindowAttributes(d, w, &a) && a.map_state == IsViewable)
        XMoveWindow(d, w, layers.x, layers.y);
    return 0;
}
