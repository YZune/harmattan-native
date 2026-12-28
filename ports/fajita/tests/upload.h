/* Exercise the EGL image lifetime and pixel reader on real X11.
 * Stub just the GL calls and EGL types to run without a host GPU. */
#include "../../../adapters/graphics/gles_wire.h"
#include "../../../adapters/graphics/egl_client.h"

typedef unsigned GLenum, EGLenum;
typedef int EGLBoolean, EGLint;
typedef Display *EGLDisplay;
typedef void *EGLClientBuffer, *EGLImageKHR, *EGLContext;
enum {
    EGL_FALSE, EGL_TRUE, EGL_NONE, EGL_BAD_PARAMETER, EGL_BAD_ATTRIBUTE, EGL_BAD_NATIVE_PIXMAP,
    EGL_BAD_ALLOC, EGL_BAD_ACCESS, EGL_BAD_DISPLAY, EGL_BAD_CONTEXT, EGL_NOT_INITIALIZED,
    EGL_GL_TEXTURE_2D_KHR, EGL_GL_TEXTURE_LEVEL_KHR,
    EGL_NATIVE_PIXMAP_KHR, EGL_IMAGE_PRESERVED_KHR, GL_TEXTURE_2D, GL_TEXTURE0
};
#define EGL_NO_IMAGE_KHR NULL
/* Exercise the client guard, including cleanup on every error return.
 * Only the EGLImage entry points run in this fixture. They do not nest. */
static pthread_mutex_t image_mutex = PTHREAD_MUTEX_INITIALIZER;
static _Thread_local int image_locked, error;
void gles_lock(void) {
    assert(!image_locked && !pthread_mutex_lock(&image_mutex));
    image_locked = 1;
}
void gles_unlock(void) {
    assert(image_locked);
    image_locked = 0;
    assert(!pthread_mutex_unlock(&image_mutex));
}
static void egl_error(EGLint code) {
    assert(image_locked);
    error = code;
}
#include "egl_driver.h"
static unsigned serial;
static Display *display;
static XImage *egl_upload_buffer(Display **out) { *out = d; return shared_surface; }
static void glActiveTexture(unsigned slot);
#include "../../../adapters/graphics/egl_pixmap.h"

static void glActiveTexture(unsigned slot) { pixmap_unit(slot); }
static int gl_slot, fail_destroy, bad_target;
static unsigned last_img_ctx, fail_img_err;
unsigned texture_image_create(unsigned context, unsigned name, unsigned level,
                              unsigned preserve, unsigned *failure) {
    last_img_ctx = context;
    if (fail_img_err) {
        if (failure) *failure = fail_img_err;
        return 0;
    }
    assert(context == fegl_context_token(&objects, current_context()) && name == 30 && !level && preserve && !gl_slot);
    if (failure) *failure = 0;
    return gl_slot = 1;
}
void texture_image_target(unsigned id) {
    assert(image_locked);
    if (!id)
        ++bad_target;
    else
        assert(gl_slot == 1 && id == 1);
}
int texture_image_destroy(unsigned id) {
    assert(image_locked && gl_slot && id == 1);
    if (fail_destroy)
        return 0;
    gl_slot = 0;
    return 1;
}

static Pixmap source_image;
static GC source_gc;
static unsigned copies, first_pixel, last_pixel;
static int repaint;

static void write_source(unsigned pixel) {
    XSetForeground(client, source_gc, pixel);
    XDrawPoint(client, source_image, source_gc, 0, 0);
    XSync(client, False);
}
void native_pixels(const uint32_t *data, unsigned width, unsigned height, int opaque) {
    assert(active_unit() == 2 || active_unit() == 3);
    unsigned corners[] = {data[0], data[width*height-1]}, rgba[2];
    assert(fgl_texture(rgba, corners, 2, 1, opaque));
    first_pixel = rgba[0];
    last_pixel = rgba[1];
    ++copies;
    /* Damage after the snapshot but before the transfer completes. */
    if (repaint) {
        repaint = 0;
        write_source(0xffabcdef);
    }
}

static void check_one_image(int depth, unsigned w, unsigned h) {
    int saved = shared_surface ? shared_surface->depth : 0;
    source_image = XCreatePixmap(client, root, w, h, depth);
    source_gc = XCreateGC(client, source_image, 0, NULL);
    XSetForeground(client, source_gc, 0xffffffff);
    XFillRectangle(client, source_image, source_gc, 0, 0, w, h);
    XSync(client, False);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    void *image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)source_image, NULL);
    assert(image && !siblings);
    copies = 0;
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(!retain_window_image() && !defer_window_free(source_image));
    assert(eglDestroyImageKHR(d, image) && !eglDestroyImageKHR(d, image));
    assert(copies == 1 && first_pixel == 0xffffffff && last_pixel == 0xffffffff);
    glActiveTexture(GL_TEXTURE0);
    /* Like a splash handoff, the first real paint arrives after bind.
     * No compositor upload or second bind occurs here. */
    write_source(0x800d2040);
    ++serial;
    repaint = 1;
    prepare_pixmaps();
    assert(copies == 2 && last_pixel == 0xffffffff && !active_unit());
    assert(first_pixel == (depth == 24 ? 0xff40200d : 0x8040200d));
    ++serial;
    prepare_pixmaps();
    assert(copies == 3 && first_pixel == 0xffefcdab);
    ++serial;
    prepare_pixmaps();
    assert(copies == 3 && (!shared_surface || saved == shared_surface->depth));
    /* A second texture can keep the same source alive. Each binding
     * must see the new pixels even after the other one was updated. */
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_bind(GL_TEXTURE_2D, 8);
    image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)source_image, NULL);
    assert(image);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image));
    glActiveTexture(GL_TEXTURE0);
    write_source(0xff112233);
    ++serial;
    prepare_pixmaps();
    assert(copies == 6 && first_pixel == 0xff332211 && !active_unit());
    pixmap_deleted(1, (unsigned[]){7});
    glActiveTexture(GL_TEXTURE0+2);
    assert(siblings && !active_texture().name);
    glActiveTexture(GL_TEXTURE0+3);
    assert(active_texture().name == 8);
    pixmap_replace(GL_TEXTURE_2D);
    assert(!images && !siblings);
    pixmap_deleted(1, (unsigned[]){8});
    glActiveTexture(GL_TEXTURE0);
    XSync(d, False);
    XFreeGC(client, source_gc);
    XFreePixmap(client, source_image);
}

/* Count the original X server errors. The adapter must not intercept them. */
static int composite_opcode, name_mismatch, name_gone, missing_drawable;
static int name_error(Display *connection, XErrorEvent *e) {
    if (connection == d && e->request_code == composite_opcode && e->minor_code == 6 &&
        e->resourceid == source_image && (e->error_code == BadMatch || e->error_code == BadWindow)) {
        name_mismatch += e->error_code == BadMatch;
        name_gone += e->error_code == BadWindow;
        return 0;
    }
    if (connection == d && e->request_code == X_GetGeometry && e->error_code == BadDrawable) {
        ++missing_drawable;
        return 0;
    }
    return xerror(connection, e);
}

static Pixmap close_before_name(Display *connection, Window w) {
    XUnmapWindow(client, w);
    XSync(client, False);
    return XCompositeNameWindowPixmap(connection, w);
}

static Pixmap close_after_name(Display *connection, Window w) {
    Pixmap id = XCompositeNameWindowPixmap(connection, w);
    XSync(connection, False);
    XUnmapWindow(client, w);
    XSync(client, False);
    return id;
}

static struct fegl_sample sample_at(unsigned index) {
    return fegl_sibling(&siblings, index);
}

/* Direct paint must reach the next draw even if the original window
 * has disappeared and both of the compositor's releases have arrived. */
static void check_direct_paint(void) {
    source_image = XCreateSimpleWindow(client, root, 0, 0, GL_WIDTH, GL_HEIGHT, 0, 0, 0);
    XMapRaised(client, source_image);
    source_gc = XCreateGC(client, source_image, 0, NULL);
    write_source(0xff010203);
    XCompositeRedirectWindow(d, source_image, CompositeRedirectManual);
    Pixmap id = window_pixmap(d, source_image, XCompositeNameWindowPixmap);
    assert(id && id != source_image);
    void *a = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)id, NULL);
    void *b = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)id, NULL);
    assert(a && b && live_handle(b).source == DIRECT_BACKING);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, a);
    assert(eglDestroyImageKHR(d, a) && first_pixel == 0xff030201);
    prepare_pixmaps();
    assert(retain_window_image() && defer_window_free(id));
    XCompositeUnredirectWindow(d, source_image, CompositeRedirectManual);
    XSync(d, False);
    write_source(0xff456789);
    XFreeGC(client, source_gc);
    XDestroyWindow(client, source_image);
    XSync(client, False);
    assert(defer_window_free(id) && eglDestroyImageKHR(d, b));
    /* Drain damage before the draw. The GL swap number hasn't changed. */
    XDamageSubtract(d, sample_at(0).damage, None, None);
    copies = 0;
    prepare_pixmaps();
    prepare_pixmaps();
    assert(copies == 1 && first_pixel == 0xff896745 && !sample_at(0).resample);
    pixmap_replace(GL_TEXTURE_2D);
    assert(!images && !siblings && !retain_window_image());
    pixmap_deleted(1, (unsigned[]){7});
    glActiveTexture(GL_TEXTURE0);
    XErrorHandler prior = XSetErrorHandler(name_error);
    Window parent;
    int x, y, before = missing_drawable;
    unsigned width, height, border, depth;
    assert(!XGetGeometry(d, id, &parent, &x, &y, &width, &height, &border, &depth));
    assert(missing_drawable == before+1 && XSetErrorHandler(prior) == name_error);
    puts("PASS live direct paint, repeated release and final texture cleanup");
}

/* A named XComposite backing has server-side writes, even if the
 * client paints via its Window instead of the name we imported. */
static void check_window_source(void) {
    int major, minor;
    assert(XCompositeQueryVersion(d, &major, &minor));
    source_image = XCreateSimpleWindow(client, root, 0, 0, GL_WIDTH, GL_HEIGHT, 0, 0, 0);
    XMapWindow(client, source_image);
    source_gc = XCreateGC(client, source_image, 0, NULL);
    write_source(0xff112233);
    XCompositeRedirectWindow(d, source_image, CompositeRedirectManual);
    Pixmap pm = window_pixmap(d, source_image, XCompositeNameWindowPixmap);
    assert(pm && pm != source_image);
    assert(!forget_pixmap(pm+1));
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    void *image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(image && !forget_pixmap(pm));
    copies = 0;
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(siblings && sample_at(0).damage && !sample_at(0).pixels && copies == 1);
    /* Two distinct damage regions on the same source. */
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_bind(GL_TEXTURE_2D, 8);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image) && copies == 2);
    assert(sample_at(0).damage && sample_at(0).damage != sample_at(1).damage);
    ++serial;
    prepare_pixmaps();
    assert(copies == 2);
    write_source(0xff445566);
    ++serial;
    prepare_pixmaps();
    assert(copies == 4 && first_pixel == 0xff665544);
    pixmap_deleted(1, (unsigned[]){7});
    write_source(0xff223344);
    repaint = 1;
    ++serial;
    prepare_pixmaps();
    assert(copies == 5 && first_pixel == 0xff443322);
    ++serial;
    prepare_pixmaps();
    assert(copies == 6 && first_pixel == 0xffefcdab);
    pixmap_deleted(1, (unsigned[]){8});
    glActiveTexture(GL_TEXTURE0);
    assert(!siblings && !images);
    XFreePixmap(d, pm);
    int event, failure;
    assert(XQueryExtension(d, "Composite", &composite_opcode, &event, &failure));
    XErrorHandler prior = XSetErrorHandler(name_error);
    assert(window_pixmap(d, source_image, close_before_name) == None);
    assert(window_pixmap(d, source_image, XCompositeNameWindowPixmap) == None);
    assert(name_mismatch == 2 && missing_drawable == 2 && !name_gone);
    XMapWindow(client, source_image);
    write_source(0xff112244);
    pm = window_pixmap(d, source_image, close_after_name);
    assert(pm);
    image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(image);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(copies == 7 && first_pixel == 0xff442211 && sample_at(0).damage && live_handle(image).source == FINAL_BACKING);
    assert(eglDestroyImageKHR(d, image));
    /* Xorg named this backing before the unmap, but the attribute
     * reply arrived after it. The closing draw still needs this image. */
    assert(retain_window_image());
    prepare_pixmaps();
    assert(copies == 8 && first_pixel == 0xff442211);
    pixmap_deleted(1, (unsigned[]){7});
    glActiveTexture(GL_TEXTURE0);
    assert(!siblings && !images);
    XFreePixmap(d, pm);
    XSetWindowAttributes off = {.backing_store = NotUseful};
    XChangeWindowAttributes(d, source_image, CWBackingStore, &off);
    XCompositeUnredirectWindow(d, source_image, CompositeRedirectManual);
    XSync(d, False);
    XMapWindow(client, source_image);
    XSync(client, False);
    /* Still viewable, but no longer redirected. This must stay an error. */
    assert(window_pixmap(d, source_image, XCompositeNameWindowPixmap) == None);
    assert(name_mismatch == 3 && missing_drawable == 3 && !name_gone);
    XFreeGC(client, source_gc);
    XDestroyWindow(client, source_image);
    XSync(client, False);
    assert(window_pixmap(d, source_image, XCompositeNameWindowPixmap) == None);
    assert(name_mismatch == 3 && missing_drawable == 4 && name_gone == 1);
    assert(XSetErrorHandler(prior) == name_error);
    pm = XCreatePixmap(d, root, 1, 1, 1);
    assert(!eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL));
    assert(error == EGL_BAD_NATIVE_PIXMAP && !images && !siblings);
    XFreePixmap(d, pm);
    puts("PASS XComposite unmap, remap, destruction and invalid EGL depth");
    puts("PASS redirected native EGL window, repaint during upload and independent bindings");
}

static void check_shared_source(void) {
    int major, minor;
    Bool supported;
    if (!XShmQueryVersion(d, &major, &minor, &supported) || !supported)
        return;
    /* Put the source at the end of the test segment. The driver reads
     * it into the start, without overlap. A shared-memory write can
     * change the time or the battery without issuing any X request. */
    uint32_t *data = (uint32_t *)segment.shmaddr + (GL_HEIGHT-72)*GL_WIDTH;
    memset(data, 0, 72*GL_WIDTH*4);
    Pixmap id = XShmCreatePixmap(d, root, (char *)data, &segment, GL_WIDTH, 72, 24);
    assert(id);
    /* A released or interleaved XID cannot classify a shared pixmap
     * as a window, even after Xlib reuses the number. */
    named_pixmap(id, DIRECT_BACKING);
    assert(!defer_window_free(id) && forget_pixmap(id) == ORDINARY);
    named_pixmap(id, REDIRECTED);
    named_pixmap(id+1, DIRECT_BACKING);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 9);
    void *image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)id, NULL);
    assert(image);
    copies = 0;
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image));
    assert(!sample_at(0).damage && sample_at(0).pixels && forget_pixmap(id+1) == DIRECT_BACKING);
    assert(!retain_window_image());
    assert(copies == 1 && first_pixel == 0xff000000 && last_pixel == 0xff000000);
    ++serial;
    prepare_pixmaps();
    assert(copies == 1);
    data[72*GL_WIDTH-1] = 0x00aa4400;
    ++serial;
    prepare_pixmaps();
    assert(copies == 2 && first_pixel == 0xff000000 && last_pixel == 0xff0044aa);
    pixmap_deleted(1, (unsigned[]){9});
    glActiveTexture(GL_TEXTURE0);
    XFreePixmap(d, id);
    XSync(d, False);
    puts("PASS live EGL pixmap changed without XDamage");
}

static int same_texture(struct fegl_texture a, struct fegl_texture b) {
    return a.group == b.group && a.name == b.name && a.orphan == b.orphan;
}

/* Reusing a name in another group must not detach the original pixmap.
 * A shared peer still bound at deletion keeps the old storage, even
 * after the deleting context has installed a replacement with that name. */
static void check_pixmap_owners(unsigned main_ctx, unsigned surface) {
    unsigned a = test_context(0), b = test_context(a);
    Pixmap pm = XCreatePixmap(d, root, 2, 2, 24);
    void *handle = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(handle && !siblings);
    test_bind(a, surface);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, handle);
    struct fegl_sample original = sample_at(0);
    assert(original.pixels && !sample_at(1).image.id);
    test_bind(main_ctx, surface);
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_bind(GL_TEXTURE_2D, 7);
    pixmap_deleted(1, (unsigned[]){7});
    assert(sample_at(0).pixels == original.pixels && !active_texture().name);
    test_bind(b, surface);
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_bind(GL_TEXTURE_2D, 7);
    assert(same_texture(active_texture(), original.texture));
    test_bind(a, surface);
    assert(active_unit() == 2 && active_texture().name == 7);
    pixmap_deleted(1, (unsigned[]){7});
    struct fegl_sample retired = sample_at(0);
    assert(retired.pixels == original.pixels && retired.texture.orphan);
    pixmap_bind(GL_TEXTURE_2D, 7);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, handle);
    assert(eglDestroyImageKHR(d, handle) && sample_at(1).pixels == original.pixels);
    test_bind(b, surface);
    assert(active_unit() == 3 && same_texture(active_texture(), retired.texture));
    pixmap_bind(GL_TEXTURE_2D, 0);
    assert(siblings && !sample_at(1).image.id && !sample_at(0).texture.orphan);
    test_bind(main_ctx, surface);
    assert(fegl_destroy(&objects, &fixture, a, true).contexts);
    release_unowned_images();
    assert(siblings && images);
    assert(fegl_destroy(&objects, &fixture, b, true).contexts);
    release_unowned_images();
    assert(!siblings && !images);
    glActiveTexture(GL_TEXTURE0);
    XFreePixmap(d, pm);
}

static void check_upload(void) {
    display = d;
    fegl_initialize(&objects);
    unsigned ctx = test_context(0), surface = test_surface();
    test_bind(ctx, surface);
    uint32_t current[37] = {0}, other[37] = {0};
    for (unsigned words = 1; words <= 37; ++words) {
        assert(same_pixels(current, other, words));
        for (unsigned k = 0; k < words; ++k) {
            other[k] = 1u << (k % 32);
            assert(!same_pixels(current, other, words));
            other[k] = 0;
        }
    }
    check_pixmap_owners(ctx, surface);
    check_one_image(24, 2, 1);
    check_one_image(32, 7, 3);
    if (attach_image(d, getuid())) {
        check_one_image(24, GL_WIDTH, GL_HEIGHT);
        check_one_image(32, GL_WIDTH, GL_HEIGHT);
        check_one_image(32, GL_WIDTH, 72);
        /* Fits the transfer, exceeds the size of the shared swap buffer. */
        check_one_image(24, GL_WIDTH, GL_WIDTH);
        check_window_source();
        check_direct_paint();
        check_shared_source();
        detach_surface();
    }
    EGLint attrs[] = {EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE};
    pixmap_bind(GL_TEXTURE_2D, 4);
    void *buf = (void *)(uintptr_t)30;
    EGLContext owner = (EGLContext)(uintptr_t)ctx;
    assert(!eglCreateImageKHR(NULL, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs) &&
           error == EGL_BAD_DISPLAY);
    assert(!eglCreateImageKHR(d, NULL, EGL_GL_TEXTURE_2D_KHR, buf, attrs) &&
           error == EGL_BAD_CONTEXT);
    assert(!eglCreateImageKHR(d, (EGLContext)0xdead, EGL_GL_TEXTURE_2D_KHR, buf, attrs) &&
           error == EGL_BAD_CONTEXT);
    assert(!eglCreateImageKHR(d, owner, EGL_NATIVE_PIXMAP_KHR, buf, NULL) &&
           error == EGL_BAD_CONTEXT);
    fail_img_err = EGL_BAD_ALLOC;
    assert(!eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs) &&
           error == EGL_BAD_ALLOC && !images);
    fail_img_err = 0;
    void *image = eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs);
    assert(image && last_img_ctx == 1);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    fail_destroy = 1;
    assert(!eglDestroyImageKHR(d, image) && error == EGL_BAD_PARAMETER && gl_slot);
    assert(live_handle(image).id);
    fail_destroy = 0;
    assert(eglDestroyImageKHR(d, image) && !gl_slot && !images);
    void *replacement = eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs);
    assert(replacement && replacement != image && !eglDestroyImageKHR(d, image));
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(bad_target == 1 && live_handle(replacement).id);
    /* Keep both a bound sibling and a separate pixmap handle until
     * termination. The underlying X pixmap still belongs to the caller. */
    Pixmap pm = XCreatePixmap(d, root, 3, 2, 24);
    void *px = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(px && px != replacement);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, px);
    assert(siblings && eglDestroyImageKHR(d, px) && siblings && !live_handle(px).id);
    struct fegl_sample before = sample_at(0);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, px);
    assert(bad_target == 2 && sample_at(0).pixels == before.pixels);
    px = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(px);
    assert(!fegl_terminate(&objects, &fixture).finish && fegl_closing(&objects));
    assert(!eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL));
    assert(error == EGL_NOT_INITIALIZED && !live_handle(replacement).id);
    assert(!eglDestroyImageKHR(d, px) && error == EGL_NOT_INITIALIZED);
    gles_lock();
    assert(test_bind(0, 0).finish);
    release_display_images();
    gles_unlock();
    assert(!images && !siblings && !active_unit() && !active_texture().name && !changes && !named);
    assert(gl_slot); /* The worker drains native images with OP_Terminate. */
    gl_slot = 0;
    fegl_initialize(&objects);
    test_bind(test_context(0), test_surface());
    assert(!eglDestroyImageKHR(d, replacement) && !eglDestroyImageKHR(d, px));
    XFreePixmap(d, pm);
    assert(!eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs) && error == EGL_BAD_CONTEXT);
    owner = (EGLContext)(uintptr_t)current_context();
    next_image = UINT32_MAX;
    image = eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs);
    assert((uintptr_t)image == UINT32_MAX && eglDestroyImageKHR(d, image));
    assert(!eglCreateImageKHR(d, owner, EGL_GL_TEXTURE_2D_KHR, buf, attrs));
    assert(error == EGL_BAD_ALLOC && !gl_slot && !images);
    assert(test_bind(0, 0).error == 0 && fegl_terminate(&objects, &fixture).finish);
    assert(!image_locked);
    XSync(d, False);
    assert(!errors);
    puts("PASS EGL live native pixmap, alpha and final repaint during EGL upload");
}
