/* A Contacts repaint can reach X11 while the compositor is still importing
 * the input surface. Use the same redraw deadline as asynchronous touch.
 * Do not inspect pixels or redirect the input window. */
#include <stdint.h>

static struct {
    Window window;
    Damage damage;
    int opcode, error_base;
    unsigned long request;
    XID resource;
    int gone, pending;
    Time changed;
    unsigned changes, waits;
    long budget_us, elapsed_us;
} ime;

/* Xorg releases Damage with the drawable. A window can disappear either
 * before registration or before our explicit release. Match only the exact
 * request on the display reader, including its drawable or Damage ID. */
static int ime_damage_error(Display *connection, XErrorEvent *e) {
    if (connection != watch || !ime.request || e->serial != ime.request ||
        e->resourceid != ime.resource || e->request_code != ime.opcode)
        return 0;
    if (e->minor_code == X_DamageDestroy && e->error_code == ime.error_base + BadDamage)
        return 1;
    if (e->minor_code == X_DamageCreate && e->error_code == BadDrawable) {
        ime.gone = 1;
        return 1;
    }
    return 0;
}

static void watch_ime(Window w) {
    if (!watch || !damage || w == ime.window)
        return;
    if (ime.damage) {
        ime.resource = ime.damage;
        ime.request = NextRequest(watch);
        XDamageDestroy(watch, ime.damage);
        XSync(watch, False);
    }
    ime.window = w;
    ime.pending = 0;
    ime.damage = None;
    if (w) {
        ime.gone = 0;
        ime.resource = w;
        ime.request = NextRequest(watch);
        ime.damage = XDamageCreate(watch, w, XDamageReportRawRectangles);
        XSync(watch, False);
        if (ime.gone)
            ime.window = ime.damage = None;
    }
    ime.request = 0;
}

static Bool ime_event(Display *connection, XEvent *e, XPointer unused) {
    (void)unused;
    const XDamageNotifyEvent *notice = (const XDamageNotifyEvent *)e;
    return connection == watch && ime.damage && e->type == damage_type && !e->xany.send_event &&
           notice->damage == ime.damage && notice->drawable == ime.window;
}

static void record_ime(const XEvent *e) {
    ime.changed = ((const XDamageNotifyEvent *)e)->timestamp;
    ime.pending = 1;
    ++ime.changes;
}

/* The writer may have blocked the reader since need_frame(). Leave the
 * root damage, swap notifications and overlay markers in their own order. */
static void collect_ime(void) {
    XEvent e;
    while (XCheckIfEvent(watch, &e, ime_event, NULL))
        record_ime(&e);
}

static long ime_budget(long now, long last) {
    if (!ime.pending)
        return 0;
    ime.pending = 0;
    /* Xorg timestamps use the low 32 bits of monotonic milliseconds.
     * Ignore an old or future event, including across a clock wrap. */
    uint32_t age = (uint32_t)(now / 1000) - (uint32_t)ime.changed;
    const long limit = ASYNC_REDRAW_MS * 1000;
    if (age >= ASYNC_REDRAW_MS || last <= 0 || now < last || now - last >= limit)
        return 0;
    long since_damage = age * 1000 + now % 1000;
    long since_write = now - last;
    return limit - (since_damage > since_write ? since_damage : since_write);
}
