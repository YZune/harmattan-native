/* Read-only diagnostic of the original Maliit surface before tapping it. */
#include <X11/extensions/shape.h>
static int key_hit(int x, int y) {
    if (!keyboard)
        return 0;
    XTestFakeMotionEvent(d, 0, x, y, 0);
    Window base, child;
    int rx, ry, cx, cy;
    unsigned buttons;
    return XQueryPointer(d, root, &base, &child, &rx, &ry, &cx, &cy, &buttons) &&
           child == keyboard && rx == x && ry == y && !(buttons & Button1Mask);
}
static void inspect_keyboard(void) {
    if (!keyboard)
        return;
    Window parent = None;
    XGetTransientForHint(d, keyboard, &parent);
    printf("IME_TRANSIENT owner=%lx\n", parent);
    int revert;
    Window active = None, base, *children = NULL;
    unsigned count = 0;
    XGetInputFocus(d, &active, &revert);
    if (XQueryTree(d, keyboard, &base, &parent, &children, &count)) {
        printf("IME_FOCUS active=%lx children=%u\n", active, count);
        for (unsigned i = 0; i < count && i < 8; ++i) {
            XWindowAttributes attr;
            if (XGetWindowAttributes(d, children[i], &attr))
                printf("IME_CHILD %lx state=%d xy=%d,%d wh=%dx%d\n", children[i], attr.map_state,
                       attr.x, attr.y, attr.width, attr.height);
        }
        if (children)
            XFree(children);
    }
    for (int part = ShapeBounding; part <= ShapeInput; part++) {
        int n = 0, order;
        XRectangle *rect = XShapeGetRectangles(d, keyboard, part, &n, &order);
        if (rect) {
            printf("IME_SHAPE part=%d n=%d\n", part, n);
            for (int i = 0; i < n && i < 4; ++i)
                printf("IME_RECT %d,%d %dx%d\n", rect[i].x, rect[i].y, rect[i].width,
                       rect[i].height);
            XFree(rect);
        } else
            printf("IME_SHAPE part=%d n=0\n", part);
    }
    Atom type = None;
    int format;
    unsigned long n = 0, remaining = 0;
    unsigned char *bytes = NULL;
    Atom key = XInternAtom(d, "_MEEGOTOUCH_CUSTOM_REGION", True);
    if (key &&
        XGetWindowProperty(d, keyboard, key, 0, 16, False, AnyPropertyType, &type, &format, &n,
                           &remaining, &bytes) == Success &&
        bytes && format == 32) {
        printf("IME_REGION");
        for (unsigned long i = 0; i < n; ++i)
            printf(" %ld", ((long *)bytes)[i]);
        printf("\n");
    }
    if (bytes)
        XFree(bytes);
    Pixmap pixmap = XCompositeNameWindowPixmap(d, keyboard);
    XImage *im = XGetImage(d, pixmap, 0, 0, WIDTH, HEIGHT, AllPlanes, ZPixmap);
    if (im) {
        int different = 0;
        unsigned hash = rgbhash(im, &different);
        printf("IME_PIXMAP fnv=%08x display=%08x first=%06lx bottom=%06lx diff=%d\n", hash,
               last_hash, XGetPixel(im, 5, 12) & 0xffffff, XGetPixel(im, 30, 590) & 0xffffff,
               different);
        XDestroyImage(im);
    }
    XFreePixmap(d, pixmap);
}
