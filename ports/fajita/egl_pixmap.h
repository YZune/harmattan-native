/* X11 native pixmaps for the compositor adapter. An image
 * handle and every texture sibling independently retain the backing.
 * Xorg tracks writes to its own window backing. All other pixmaps may
 * have shared writers that do not issue X requests. Check their live
 * bytes on first use in each frame, even without an XDamage event. */
#include "gles_transfer.h"
extern unsigned texture_image_create(unsigned, unsigned, unsigned, unsigned, unsigned *);
extern void texture_image_target(unsigned);
extern int texture_image_destroy(unsigned);
extern void native_pixels(const uint32_t *, unsigned, unsigned, int);

enum pixmap_source { ORDINARY, REDIRECTED, DIRECT_BACKING, FINAL_BACKING };
struct native_image {
    struct native_image *next;
    Pixmap pixmap;
    unsigned width, height, depth, gl_slot;
    struct fegl_image life;
    enum pixmap_source source;
};
struct sibling {
    struct sibling *next;
    struct native_image *image;
    XID damage;
    unsigned char *pixels;
    struct fegl_texture texture;
    unsigned checked;
    int ready, resample;
};
static struct native_image *images;
/* Keep this namespace separate from the surface and context tags. Never
 * recycle an address as an EGLImage handle, even across reinitialization. */
static uint32_t next_image = 0x80000000u;
static struct sibling *siblings;
static XID changes, named;
static enum pixmap_source named_source;

/* Cache one name until EGL consumes it or Xlib releases it. A missed
 * or interleaved name simply takes the unconditional read path. */
static void named_pixmap(Pixmap id, enum pixmap_source source) {
    XLockDisplay(display);
    named = id;
    named_source = source;
    XUnlockDisplay(display);
}

static enum pixmap_source forget_pixmap(Pixmap id) {
    XLockDisplay(display);
    enum pixmap_source source = ORDINARY;
    if (id && id == named) {
        source = named_source;
        named = None;
    }
    XUnlockDisplay(display);
    return source;
}

/* The compositor can free the same name both on unredirect and on
 * saveBackingStore. X11 cannot drop it while EGL still needs to read it.
 * Only the GL thread adds/removes images. Serialise the Xlib release
 * hook's list walk with those two operations, including texture imports. */
static int defer_window_free(Pixmap id) {
    int held = 0;
    XLockDisplay(display);
    if (id && id == named)
        named = None;
    for (struct native_image *i = images; i; i = i->next)
        if (i->source != ORDINARY && i->pixmap == id) {
            fegl_image_defer(&i->life);
            held = 1;
            break;
        }
    XUnlockDisplay(display);
    return held;
}

/* Only opaque fullscreen windows can switch to direct rendering.
 * Xorg can keep their actual storage current across a manual unredirect.
 * Never keep a snapshot from the last compositor swap in its place. */
static enum pixmap_source fullscreen_backing(Display *d, Window w) {
    XWindowAttributes a;
    /* The server has already confirmed the pixmap. A window that closed
     * since then has no more writers, and its name holds its final paint. */
    if (!XGetWindowAttributes(d, w, &a) || a.map_state == IsUnmapped)
        return FINAL_BACKING;
    if (a.class != InputOutput || a.map_state != IsViewable || DoesBackingStore(a.screen) == NotUseful)
        return REDIRECTED;
    if (a.backing_store == NotUseful) {
        XSetWindowAttributes request = {.backing_store = WhenMapped};
        XChangeWindowAttributes(d, w, CWBackingStore, &request);
        if (!XGetWindowAttributes(d, w, &a) || a.map_state == IsUnmapped)
            return FINAL_BACKING;
        if (a.backing_store == NotUseful)
            return REDIRECTED;
    }
    static int reported;
    if (!reported) {
        reported = 1;
        fprintf(stderr, "EGL backed_window=1\n");
    }
    return DIRECT_BACKING;
}

/* Xlib allocates the ID before Xorg checks the window. Check the actual
 * name, since the window can close even after a successful attribute
 * query. A valid name survives unmapping until the client releases it.
 * Keep only recent window IDs, never their pixels or backing pixmaps. */
static Pixmap window_pixmap(Display *d, Window w, Pixmap (*name)(Display *, Window)) {
    enum { HISTORY = 16 };
    static Window recent[HISTORY];
    static unsigned cursor;
    Pixmap id = name(d, w);
    Window root;
    int x, y;
    unsigned width, height, border, depth;
    if (id && XGetGeometry(d, id, &root, &x, &y, &width, &height, &border, &depth)) {
        unsigned i = __atomic_fetch_add(&cursor, 1, __ATOMIC_RELAXED) % HISTORY;
        __atomic_store_n(&recent[i], w, __ATOMIC_RELAXED);
        int fullscreen = width == GL_WIDTH && height == GL_HEIGHT && depth == 24;
        named_pixmap(id, fullscreen ? fullscreen_backing(d, w) : REDIRECTED);
        return id;
    }
    /* Do not hide a failure on a live window or an unknown XID. Leave
     * Xlib error delivery and EGL's independent import checks intact. */
    XWindowAttributes a;
    int found = XGetWindowAttributes(d, w, &a);
    if (id && w && (!found || (a.class == InputOutput && a.map_state == IsUnmapped))) {
        for (unsigned i = 0; i < HISTORY; ++i)
            if (__atomic_load_n(&recent[i], __ATOMIC_RELAXED) == w) {
                fprintf(stderr, "EGL retired=%s window=%lu\n", found ? "unmapped" : "absent", (unsigned long)w);
                return None;
            }
    }
    fprintf(stderr, "EGL invalid=204\n");
    return None;
}

static XID watch_window(Pixmap id) {
    if (!changes) {
        int major, minor;
        if (!XDamageQueryVersion(display, &major, &minor) || major < 1 ||
            !XFixesQueryVersion(display, &major, &minor) || major < 2 ||
            !(changes = XFixesCreateRegion(display, NULL, 0)))
            return None;
    }
    return XDamageCreate(display, id, 3 /* NonEmpty */);
}

static EGLImageKHR image_add(struct native_image *image) {
    XLockDisplay(display);
    if (image->pixmap) {
        image->source = forget_pixmap(image->pixmap);
        /* Multiple EGL handles can import a single live name. */
        for (struct native_image *i = images; i; i = i->next)
            if (i->pixmap == image->pixmap) {
                image->source = i->source;
                break;
            }
    }
    unsigned handle = fegl_image_publish(&image->life, &next_image);
    image->next = images;
    images = image;
    XUnlockDisplay(display);
    return (EGLImageKHR)(uintptr_t)handle;
}

static void image_put(struct native_image *image, bool handle) {
    XLockDisplay(display);
    unsigned action = fegl_image_release(&image->life, handle);
    if (action == FEGL_KEEP) {
        XUnlockDisplay(display);
        return;
    }
    struct native_image **p = &images;
    while (*p != image)
        p = &(*p)->next;
    *p = image->next;
    if (action == FEGL_FREE_PIXMAP && !defer_window_free(image->pixmap))
        XFreePixmap(display, image->pixmap);
    XUnlockDisplay(display);
    free(image);
}

EGLImageKHR eglCreateImageKHR(EGLDisplay d, EGLContext ctx, EGLenum target,
                              EGLClientBuffer buffer, const EGLint *attrs) {
    GL_GUARD;
    if (!d || d != display) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_IMAGE_KHR;
    }
    if (!fegl_initialized(&objects) || !next_image) {
        egl_error(fegl_initialized(&objects) ? EGL_BAD_ALLOC : EGL_NOT_INITIALIZED);
        return EGL_NO_IMAGE_KHR;
    }
    int texture = target == EGL_GL_TEXTURE_2D_KHR;
    if (!texture && target != EGL_NATIVE_PIXMAP_KHR) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_NO_IMAGE_KHR;
    }
    unsigned ctx_token = 0;
    if (texture) {
        ctx_token = fegl_context_token(&objects, (uintptr_t)ctx);
        if (!ctx_token) {
            egl_error(EGL_BAD_CONTEXT);
            return EGL_NO_IMAGE_KHR;
        }
    } else if (ctx) {
        egl_error(EGL_BAD_CONTEXT);
        return EGL_NO_IMAGE_KHR;
    }
    if (!buffer) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_NO_IMAGE_KHR;
    }
    unsigned level = 0, preserve = 0;
    for (; attrs && *attrs != EGL_NONE; attrs += 2) {
        if (attrs[0] == EGL_IMAGE_PRESERVED_KHR && (attrs[1] == EGL_TRUE || attrs[1] == EGL_FALSE))
            preserve = attrs[1];
        else if (texture && attrs[0] == EGL_GL_TEXTURE_LEVEL_KHR && attrs[1] >= 0)
            level = attrs[1];
        else {
            egl_error(EGL_BAD_ATTRIBUTE);
            return EGL_NO_IMAGE_KHR;
        }
    }
    if (texture) {
        struct native_image *image = calloc(1, sizeof *image);
        if (!image) {
            egl_error(EGL_BAD_ALLOC);
            return EGL_NO_IMAGE_KHR;
        }
        unsigned failure = 0;
        image->gl_slot = texture_image_create(ctx_token, (unsigned)(uintptr_t)buffer,
                                              level, preserve, &failure);
        if (!image->gl_slot) {
            free(image);
            egl_error(failure ? (EGLint)failure : EGL_BAD_PARAMETER);
            return EGL_NO_IMAGE_KHR;
        }
        return image_add(image);
    }
    Pixmap pixmap = (Pixmap)(uintptr_t)buffer;
    Window root;
    int x, y;
    unsigned w = 0, h = 0, border, depth = 0;
    int found = XGetGeometry(display, pixmap, &root, &x, &y, &w, &h, &border, &depth);
    /* The transfer has its own bound. A pixmap need not fit in the
     * swap surface, for example while rotating an application. */
    if (!found || !w || !h || w > 4096 || h > 4096 || !fgl_record(0, w*h*4).end ||
        (depth != 24 && depth != 32)) {
        fprintf(stderr, "EGL geometry=%d id=%lu size=%ux%u depth=%u\n", found, (unsigned long)pixmap, w, h, depth);
        fprintf(stderr, "EGL invalid=201\n");
        egl_error(EGL_BAD_NATIVE_PIXMAP);
        return EGL_NO_IMAGE_KHR;
    }
    struct native_image *image = calloc(1, sizeof *image);
    if (!image) {
        egl_error(EGL_BAD_ALLOC);
        return EGL_NO_IMAGE_KHR;
    }
    image->pixmap = pixmap;
    image->width = w;
    image->height = h;
    image->depth = depth;
    return image_add(image);
}

static struct native_image *live_handle(void *handle) {
    if (!fegl_initialized(&objects) || !handle)
        return NULL;
    XLockDisplay(display);
    struct native_image *i = images;
    while (i && i->life.handle != (uintptr_t)handle)
        i = i->next;
    XUnlockDisplay(display);
    return i;
}

EGLBoolean eglDestroyImageKHR(EGLDisplay d, EGLImageKHR handle) {
    GL_GUARD;
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    struct native_image *i = live_handle(handle);
    if (!d || d != display || !i || (i->gl_slot && !texture_image_destroy(i->gl_slot))) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    image_put(i, true);
    return EGL_TRUE;
}

static unsigned active_unit(void) {
    return fegl_unit(&objects, current_context());
}

static struct fegl_texture active_texture(void) {
    return fegl_texture(&objects, current_context());
}

static int same_texture(struct fegl_texture a, struct fegl_texture b) {
    return a.group == b.group && a.name == b.name && a.orphan == b.orphan;
}

static void release_sibling(struct sibling **at) {
    struct sibling *s = *at;
    *at = s->next;
    if (s->damage)
        XDamageDestroy(display, s->damage);
    free(s->pixels);
    image_put(s->image, false);
    free(s);
}

static void detach_image(struct fegl_texture texture) {
    for (struct sibling **at = &siblings; *at; at = &(*at)->next)
        if (same_texture((*at)->texture, texture)) {
            release_sibling(at);
            return;
        }
}

/* GL storage dies with the last context of its group. An independent
 * EGLImage handle can still be used to create a sibling in another group. */
static void release_unowned_images(void) {
    for (struct sibling **at = &siblings; *at;) {
        if (!fegl_retained(&objects, (*at)->texture))
            release_sibling(at);
        else
            at = &(*at)->next;
    }
}

/* Release texture siblings first. OP_Terminate releases any remaining
 * Mesa images on the worker. The image handle counter never resets. */
static void release_display_images(void) {
    while (siblings)
        release_sibling(&siblings);
    while (images)
        image_put(images, true);
    XLockDisplay(display);
    named = None;
    if (changes) {
        XFixesDestroyRegion(display, changes);
        changes = None;
    }
    XUnlockDisplay(display);
}

void pixmap_unit(unsigned slot) {
    if (slot >= GL_TEXTURE0)
        fegl_select(&objects, current_context(), slot - GL_TEXTURE0);
}

void pixmap_bind(unsigned target, unsigned texture) {
    if (target == GL_TEXTURE_2D) {
        struct fegl_texture old = fegl_bind_texture(&objects, current_context(), texture);
        if (old.name)
            detach_image(old);
    }
}

void pixmap_replace(unsigned target) {
    if (target == GL_TEXTURE_2D)
        detach_image(active_texture());
}

/* Only the temporary PR1.3 unbind may still be followed by a draw of
 * this window. The last direct paint can be newer than both the texture
 * and its damage event. Read the actual backing again before that draw. */
int retain_window_image(void) {
    struct fegl_texture texture = active_texture();
    for (struct sibling *s = siblings; s; s = s->next) {
        enum pixmap_source source = s->image->source;
        if (same_texture(s->texture, texture) && s->ready &&
            (source == DIRECT_BACKING || source == FINAL_BACKING)) {
            s->resample = 1;
            s->checked = 0;
            return 1;
        }
    }
    return 0;
}

void pixmap_deleted(unsigned n, const unsigned *names) {
    unsigned current = current_context();
    for (unsigned i = 0; i < n; ++i) {
        struct fegl_texture retired = fegl_delete_texture(&objects, current, names[i]);
        struct fegl_texture key = {.group = retired.group, .name = retired.name};
        for (struct sibling **at = &siblings; *at; at = &(*at)->next)
            if (same_texture((*at)->texture, key)) {
                if (retired.orphan)
                    (*at)->texture = retired;
                else
                    release_sibling(at);
                break;
            }
    }
}

/* Comparing 32-bit pixels does not need memcmp's byte ordering. Allow
 * the driver compiler to reduce whole vectors, including the tail. */
static int same_pixels(const uint32_t *a, const uint32_t *b, unsigned count) {
    uint32_t changed = 0;
    for (unsigned i = 0; i < count; ++i)
        changed |= a[i] ^ b[i];
    return !changed;
}

static void refresh_image(struct sibling *s, unsigned slot) {
    struct native_image *i = s->image;
    if (s->damage) {
        /* Clear only our private region before sampling. A repaint
         * during the upload will still be visible on the next draw. */
        int n = -1;
        XDamageSubtract(display, s->damage, None, changes);
        XRectangle *rects = XFixesFetchRegion(display, changes, &n);
        if (rects)
            XFree(rects);
        if (s->ready && !n && !s->resample) {
            static int reported;
            if (!reported) {
                reported = 1;
                fprintf(stderr, "EGL window_damage=1\n");
            }
            return;
        }
    }
    s->resample = 0;
    Display *d;
    XImage *buffer = egl_upload_buffer(&d), local, *pixels = NULL;
    if (buffer && i->width*i->height <= GL_WIDTH*GL_HEIGHT) {
        local = *buffer;
        local.width = i->width;
        local.height = i->height;
        local.bytes_per_line = i->width * 4;
        local.depth = i->depth;
        if (XShmGetImage(d, i->pixmap, &local, 0, 0, AllPlanes))
            pixels = &local;
    }
    if (!pixels)
        pixels = XGetImage(display, i->pixmap, 0, 0, i->width, i->height, AllPlanes, ZPixmap);
    if (!pixels || pixels->bits_per_pixel != 32 || pixels->byte_order != LSBFirst ||
        pixels->bytes_per_line != (int)i->width*4) {
        fprintf(stderr, "EGL invalid=202\n");
        _exit(74);
    }
    size_t bytes = (size_t)i->width*i->height*4;
    if (s->pixels && s->ready && same_pixels((uint32_t *)s->pixels, (uint32_t *)pixels->data, bytes / 4)) {
        if (pixels != &local)
            XDestroyImage(pixels);
        return;
    }
    if (s->pixels)
        memcpy(s->pixels, pixels->data, bytes);
    unsigned saved = active_unit();
    if (saved != slot)
        glActiveTexture(GL_TEXTURE0 + slot);
    native_pixels((const uint32_t *)pixels->data, i->width, i->height, i->depth == 24);
    if (pixels != &local)
        XDestroyImage(pixels);
    if (saved != slot)
        glActiveTexture(GL_TEXTURE0 + saved);
    static int transfers[2], bar, refresh, live;
    if (!live) {
        live = 1;
        fprintf(stderr, "EGL live_pixmap=1\n");
    }
    if (i->width == GL_WIDTH && i->height == GL_HEIGHT && !transfers[i->depth == 32]) {
        transfers[i->depth == 32] = 1;
        fprintf(stderr, "EGL transfer=%u\n", i->depth);
    }
    if (i->width == GL_WIDTH && i->height == 72) {
        if (!bar) {
            bar = 1;
            fprintf(stderr, "EGL bar_width=854\n");
        }
        if (s->ready && !refresh) {
            refresh = 1;
            fprintf(stderr, "EGL status_refresh=1\n");
        }
    }
    s->ready = 1;
}

void glEGLImageTargetTexture2DOES(GLenum target, void *handle) {
    GL_GUARD;
    struct native_image *image = live_handle(handle);
    struct fegl_texture texture = active_texture();
    if (!image) {
        /* Queue GL_INVALID_VALUE in order without detaching a live sibling. */
        texture_image_target(0);
        return;
    }
    if (target != GL_TEXTURE_2D || !texture.name) {
        fprintf(stderr, "EGL invalid=203\n");
        _exit(74);
    }
    detach_image(texture);
    if (image->gl_slot) {
        texture_image_target(image->gl_slot);
        return;
    }
    struct sibling *s = calloc(1, sizeof *s);
    if (!s)
        _exit(74);
    if (image->source != ORDINARY)
        s->damage = watch_window(image->pixmap);
    if (!s->damage && !(s->pixels = malloc((size_t)image->width*image->height*4)))
        _exit(74);
    XLockDisplay(display);
    bool held = fegl_image_retain(&image->life);
    XUnlockDisplay(display);
    if (!held)
        _exit(74);
    s->texture = texture;
    s->image = image;
    s->next = siblings;
    siblings = s;
    refresh_image(s, active_unit());
}

void prepare_pixmaps(void) {
    unsigned current = current_context();
    for (struct sibling *s = siblings; s; s = s->next) {
        if (s->checked == serial + 1)
            continue;
        unsigned slot = fegl_bound_unit(&objects, current, s->texture);
        if (slot < FEGL_UNITS) {
            refresh_image(s, slot);
            s->checked = serial + 1;
        }
    }
}
