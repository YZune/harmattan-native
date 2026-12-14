/* Reproduce a final keycap paint between a real X pixmap read and the
 * original damage acknowledgment. Use the real X server for both the
 * software snapshot and the EGL staging image. Stub Qt and GLES calls. */
#include "../gles_wire.h"
#include "../texture_rows.h"
static void *next(const char *);
#include "../window_upload.h"

XImage *egl_upload_buffer(Display **display) {
    *display = d;
    return shared_surface;
}

int upload_xrgb(unsigned id, const uint32_t *pixels, int opaque) {
    assert(id == 12 && pixels == (const uint32_t *)shared_surface->data);
    if (!opaque && !binary_alpha(pixels, GL_WIDTH*GL_HEIGHT))
        return 0;
    static uint32_t rgba[GL_WIDTH*GL_HEIGHT];
    texture_rows(rgba, pixels, GL_WIDTH, GL_HEIGHT, opaque);
    for (int i = 0; i < GL_WIDTH*GL_HEIGHT; ++i)
        assert(rgba[i] == (i == GL_WIDTH-1 ? 0xffefcdab : i == GL_WIDTH*(GL_HEIGHT-1) && !opaque ?
                           0 : 0xff563412));
    return 1;
}

static void check_pixmaps(void) {
    if (!attach_image(d, getuid())) {
        puts("SKIP pixmap transfer without MIT-SHM");
        return;
    }
    int saved = shared_surface->depth;
    for (int depth = 24; depth <= 32; depth += 8) {
        Pixmap pixmap = XCreatePixmap(client, root, GL_WIDTH, GL_HEIGHT, depth);
        GC gc = XCreateGC(client, pixmap, 0, NULL);
        XSetForeground(client, gc, 0xff123456);
        XFillRectangle(client, pixmap, gc, 0, 0, GL_WIDTH, GL_HEIGHT);
        XSetForeground(client, gc, 0xffabcdef);
        XDrawPoint(client, pixmap, gc, GL_WIDTH-1, GL_HEIGHT-1);
        if (depth == 32) {
            XSetForeground(client, gc, 0);
            XDrawPoint(client, pixmap, gc, 0, 0);
        }
        XSync(client, False);
        uint32_t texture[] = {0, pixmap, 12};
        assert(upload_window(texture) && shared_surface->depth == saved);
        if (depth == 32) {
            XSetForeground(client, gc, 0x800d2040);
            XDrawPoint(client, pixmap, gc, 445, 261);
            XSync(client, False);
            assert(!upload_window(texture));
        }
        XFreeGC(client, gc);
        XFreePixmap(client, pixmap);
    }
    uint32_t small[] = {0, XCreatePixmap(client, root, GL_WIDTH, 72, 24), 12};
    XSync(client, False);
    assert(!upload_window(small));
    XFreePixmap(client, small[1]);
    detach_surface();
    assert(!errors);
    puts("PASS XShm window upload, 24/32 bit colour, pitch, alpha and Qt fallback");
}

static struct {
    Display *reader;
    Pixmap image;
    GC gc;
    Damage monitor;
    unsigned char item[120], renderer[32];
    int first, copies, acks;
} upload;

static void fill_image(unsigned long color) {
    XSetForeground(client, upload.gc, color);
    XFillRectangle(client, upload.image, upload.gc, 0, 0, 8, 8);
    XSync(client, False);
}

static int is_dirty(void) {
    XEvent event;
    XSync(upload.reader, False);
    return XCheckTypedEvent(upload.reader, upload.first + XDamageNotify, &event);
}

static void ack_image(void *cache) {
    assert(cache == &upload);
    ++upload.acks;
    XDamageSubtract(upload.reader, upload.monitor, None, None);
}

static void copy_image(void *texture) {
    assert(texture == upload.renderer + 12 && in_pixmap_copy == (unsigned)(upload.copies != 0));
    XImage *pixels = XGetImage(upload.reader, upload.image, 0, 0, 8, 8, AllPlanes, ZPixmap);
    assert(pixels && XGetPixel(pixels, 3, 4) == 0x123456);
    XDestroyImage(pixels);
    ++upload.copies;
    fill_image(0xabcdef);
}

static void refresh_image(void *item, XRectangle *rects, int n, unsigned long when) {
    assert(item == upload.item && !rects && n == 0);
    if (when == 0)
        return; /* Deferred by the animation timer. */
    if (when == 1)
        _ZN18MTextureFromPixmap6updateEv(upload.renderer + 12);
    _ZN20MWindowPropertyCache14damageSubtractEv(&upload);
}

static void *next(const char *symbol) {
    if (!strcmp(symbol, "_ZN18MTextureFromPixmap6updateEv"))
        return copy_image;
    if (!strcmp(symbol, "_ZN20MWindowPropertyCache14damageSubtractEv"))
        return ack_image;
    assert(!strcmp(symbol, "_ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim"));
    return refresh_image;
}

static void check_upload(void) {
    check_pixmaps();
    Display *reader = upload.reader = XOpenDisplay(DisplayString(d));
    int error, major, minor;
    assert(reader && XDamageQueryExtension(reader, &upload.first, &error) &&
           XDamageQueryVersion(reader, &major, &minor));
    upload.image = XCreatePixmap(client, root, 8, 8, 24);
    upload.gc = XCreateGC(client, upload.image, 0, NULL);
    XSync(client, False);
    upload.monitor = XDamageCreate(reader, upload.image, XDamageReportNonEmpty);
    XDamageSubtract(reader, upload.monitor, None, None);
    XSync(reader, True);
    void *cache = &upload, *renderer = upload.renderer;
    memcpy(upload.item + 16, &cache, sizeof cache);
    memcpy(upload.item + 104, &renderer, sizeof renderer);
    /* Late subtraction drops the second change. */
    fill_image(0x123456);
    assert(is_dirty());
    copy_image(upload.renderer + 12);
    ack_image(cache);
    assert(!is_dirty());
    /* With the adapter the exact same paint schedules a second frame. */
    fill_image(0x123456);
    assert(is_dirty());
    _ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim(upload.item, NULL, 0, 0);
    assert(!active_upload && upload.acks == 1 && upload.copies == 1);
    _ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim(upload.item, NULL, 0, 1);
    assert(!in_pixmap_copy && !active_upload && upload.acks == 2 && upload.copies == 2 && is_dirty());
    _ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim(upload.item, NULL, 0, 2);
    assert(!active_upload && upload.acks == 3 && upload.copies == 2 && !is_dirty());
    XDamageDestroy(reader, upload.monitor);
    XCloseDisplay(reader);
    XFreeGC(client, upload.gc);
    XFreePixmap(client, upload.image);
    assert(!errors);
    puts("PASS XDamage final repaint during texture upload");
}
