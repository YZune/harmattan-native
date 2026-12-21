/* Exercise the guest adapter's wire layout against Xvfb and real libxcb.
 * Xlib owns the pixmaps. The observer must not consume its events. */
#include "../pixmap_damage.h"
#include <X11/Xlib.h>
#include <cassert>
#include <cstdio>

int main() {
    Display *display = XOpenDisplay(0);
    assert(display);
    Window root = DefaultRootWindow(display);
    int depth = DefaultDepth(display, DefaultScreen(display));
    Pixmap a = XCreatePixmap(display, root, 32, 32, depth);
    Pixmap b = XCreatePixmap(display, root, 16, 16, depth);
    GC gc = XCreateGC(display, root, 0, 0);
    XSync(display, False);
    for (unsigned i = 0; i < 32; ++i) {
        PixmapDamage::Watch watch;
        assert(watch.open());
        uint32_t first = watch.track(a), second = watch.track(b), notice;
        assert(first && second && first != second);
        assert(watch.sync() && watch.next(notice) && !notice);
        XSetForeground(display, gc, i + 1);
        XFillRectangle(display, a, gc, 0, 0, 32, 32);
        XSync(display, False);
        assert(watch.sync() && watch.next(notice) && notice == first);
        assert(watch.next(notice) && !notice);

        // NonEmpty stays set on a. Only b should generate a new event.
        XSetForeground(display, gc, i + 2);
        XFillRectangle(display, a, gc, 0, 0, 32, 32);
        XFillRectangle(display, b, gc, 0, 0, 16, 16);
        XSync(display, False);
        assert(watch.sync() && watch.next(notice) && notice == second);
        assert(watch.next(notice) && !notice);

        Pixmap gone = XCreatePixmap(display, root, 16, 16, depth);
        XFreePixmap(display, gone);
        XSync(display, False);
        assert(!watch.track(gone));
        assert(watch.sync() && watch.next(notice) && !notice);
    }
    XFreeGC(display, gc);
    XFreePixmap(display, a);
    XFreePixmap(display, b);
    XCloseDisplay(display);
    puts("PASS independent X pixmap damage and stale drawable rejection");
}
