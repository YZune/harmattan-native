/* The EGLImage path sees changes to a live pixmap. The software upload
 * takes a snapshot. With XDamageReportNonEmpty, subtracting after the
 * snapshot can discard the very last repaint of an animation or a keycap.
 *
 * Scope the change to a real upload in PR1.3's updateWindowPixmap. Leave
 * its animation throttle, deferred timer, direct rendering and unrelated
 * damage handling alone. The window manager has a single Qt GL thread.
 * Nested calls restore the parent's pending acknowledgment. */
#include <X11/extensions/XShm.h>

struct window_upload {
    void *cache, *texture;
    int subtracted;
};
static struct window_upload *active_upload;
/* glTexImage2D also needs to distinguish the sysuid pixmap conversion
 * from ordinary texture data with the same dimensions. */
__attribute__((visibility("hidden"))) unsigned in_pixmap_copy;

/* The ARM32 update() code reads the pixmap XID and texture name after the
 * vtable. Only the two full-size, 32-bpp Xvfb formats have the same pitch
 * as the EGL staging image. Preserve the original Qt path for the rest. */
extern XImage *egl_upload_buffer(Display **);
extern int upload_xrgb(unsigned, const uint32_t *, int);

static int upload_window(const void *texture) {
    Display *display;
    XImage *buffer = egl_upload_buffer(&display);
    if (!buffer || !texture)
        return 0;
    uint32_t ids[2];
    memcpy(ids, (const char *)texture + 4, sizeof ids);
    Window root;
    int x, y;
    unsigned w, h, border, depth;
    if (!ids[0] || !ids[1] ||
        !XGetGeometry(display, ids[0], &root, &x, &y, &w, &h, &border, &depth) ||
        w != GL_WIDTH || h != GL_HEIGHT || (depth != 24 && depth != 32))
        return 0;
    XImage input = *buffer;
    input.depth = depth;
    if (!XShmGetImage(display, ids[0], &input, 0, 0, AllPlanes) ||
        !upload_xrgb(ids[1], (const uint32_t *)input.data, depth == 24))
        return 0;
    static int seen[2];
    if (!seen[depth == 32]) {
        seen[depth == 32] = 1;
        fprintf(stderr, "EGL transfer=%u\n", depth);
    }
    return 1;
}

static void subtract_window(void *cache) {
    static void (*subtract)(void *);
    if (!subtract)
        subtract = next("_ZN20MWindowPropertyCache14damageSubtractEv");
    subtract(cache);
}

void _ZN20MWindowPropertyCache14damageSubtractEv(void *cache) {
    if (!active_upload || !active_upload->subtracted || active_upload->cache != cache)
        subtract_window(cache);
}

void _ZN18MTextureFromPixmap6updateEv(void *texture) {
    static void (*copy)(void *);
    if (!copy)
        copy = next("_ZN18MTextureFromPixmap6updateEv");
    struct window_upload *pending = active_upload;
    if (pending && pending->cache && pending->texture == texture && !pending->subtracted) {
        /* Same X connection. The reply to the pixmap read orders the
         * preceding subtract, without a second X round trip. */
        subtract_window(pending->cache);
        pending->subtracted = 1;
        static int recorded;
        if (!recorded) {
            recorded = 1;
            fprintf(stderr, "EGL damage_before_copy=1\n");
        }
    }
    ++in_pixmap_copy;
    if (!upload_window(texture))
        copy(texture);
    --in_pixmap_copy;
}

void _ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim(
        void *item, XRectangle *rectangles, int count, unsigned long timestamp) {
    static void (*update)(void *, XRectangle *, int, unsigned long);
    if (!update)
        update = next("_ZN18MTexturePixmapItem18updateWindowPixmapEP10XRectangleim");
    struct window_upload call = {0};
    /* Pinned ARM32 ABI. These are the two members the original method
     * uses for damageSubtract() and MTextureFromPixmap::update(). */
    void *renderer;
    memcpy(&call.cache, (char *)item + 16, sizeof call.cache);
    memcpy(&renderer, (char *)item + 104, sizeof renderer);
    if (renderer)
        call.texture = (char *)renderer + 12;
    struct window_upload *parent = active_upload;
    active_upload = &call;
    update(item, rectangles, count, timestamp);
    active_upload = parent;
}
