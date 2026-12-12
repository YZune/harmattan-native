/* Keep damage traffic off the window manager's X11 event queue. The
 * compositor must still process key, focus and shape changes independently
 * of whether the next desktop image will be needed. */
#include <X11/extensions/Xdamage.h>
static Display *watch;
static Damage damage;
static int damage_type, idle_skips, display_reads;
static long resync;

static void stop_damage(void) {
    if (damage)
        XDamageDestroy(watch, damage);
    damage = None;
    if (watch)
        XCloseDisplay(watch);
    watch = NULL;
}

static int start_damage(void) {
    int base, error, major, minor;
    watch = XOpenDisplay(DisplayString(d));
    if (!watch || !XDamageQueryExtension(watch, &base, &error) ||
        !XDamageQueryVersion(watch, &major, &minor) || major < 1) {
        stop_damage();
        return 0;
    }
    damage_type = base + XDamageNotify;
    damage = XDamageCreate(watch, root, XDamageReportNonEmpty);
    XSync(watch, False);
    return damage != None;
}

static int need_frame(long now, int forced) {
    if (damage) {
        int dirty = 0;
        while (XPending(watch)) {
            XEvent e;
            XNextEvent(watch, &e);
            if (e.type != damage_type)
                continue;
            const XDamageNotifyEvent *event = (const XDamageNotifyEvent *)&e;
            if (event->damage == damage && event->drawable == root)
                dirty = 1;
        }
        if (!forced && !dirty && now < resync) {
            ++idle_skips;
            return 0;
        }
        /* Clear the old region before XGetImage on the other connection.
         * A change after this round trip must trigger another frame. */
        XDamageSubtract(watch, damage, None, None);
        XSync(watch, False);
        resync = now + 1000;
    }
    ++display_reads;
    return 1;
}
