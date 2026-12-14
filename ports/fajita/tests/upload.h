/* Exercise the EGL image lifetime and pixel reader on real X11.
 * Stub just the GL calls and EGL types to run without a host GPU. */
#include "../gles_wire.h"
#include "../texture_rows.h"

typedef unsigned GLenum, EGLenum;
typedef int EGLBoolean, EGLint;
typedef Display *EGLDisplay;
typedef void *EGLClientBuffer, *EGLImageKHR, *EGLContext;
enum {
    EGL_FALSE, EGL_TRUE, EGL_NONE, EGL_BAD_PARAMETER, EGL_BAD_ATTRIBUTE, EGL_BAD_NATIVE_PIXMAP,
    EGL_BAD_ALLOC, EGL_BAD_ACCESS, EGL_GL_TEXTURE_2D_KHR, EGL_GL_TEXTURE_LEVEL_KHR,
    EGL_NATIVE_PIXMAP_KHR, EGL_IMAGE_PRESERVED_KHR, GL_TEXTURE_2D, GL_TEXTURE0
};
#define EGL_NO_IMAGE_KHR NULL
static int error;
static char group;
static unsigned serial;
static Display *display;
static XImage *egl_upload_buffer(Display **out) { *out = d; return shared_surface; }
static void glActiveTexture(unsigned slot);
#include "../egl_pixmap.h"

static void glActiveTexture(unsigned slot) { pixmap_unit(slot); }
static int gl_slot;
unsigned texture_image_create(unsigned name, unsigned level, unsigned preserve) {
    assert(name == 30 && !level && preserve && !gl_slot);
    return gl_slot = 1;
}
void texture_image_target(unsigned id) { assert(gl_slot == 1 && id == 1); }
void texture_image_destroy(unsigned id) { assert(id == 1); gl_slot = 0; }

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
    assert(unit == 2 || unit == 3);
    unsigned corners[] = {data[0], data[width*height-1]}, rgba[2];
    texture_rows(rgba, corners, 2, 1, opaque);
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
    assert(eglDestroyImageKHR(d, image) && !eglDestroyImageKHR(d, image));
    assert(copies == 1 && first_pixel == 0xffffffff && last_pixel == 0xffffffff);
    glActiveTexture(GL_TEXTURE0);
    /* Like a splash handoff, the first real paint arrives after bind.
     * No compositor upload or second bind occurs here. */
    write_source(0x800d2040);
    ++serial;
    repaint = 1;
    prepare_pixmaps();
    assert(copies == 2 && last_pixel == 0xffffffff && !unit);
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
    assert(copies == 6 && first_pixel == 0xff332211 && !unit);
    pixmap_deleted(1, (unsigned[]){7});
    assert(siblings && !bound[2] && bound[3] == 8);
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_replace(GL_TEXTURE_2D);
    assert(!images && !siblings);
    pixmap_deleted(1, (unsigned[]){8});
    glActiveTexture(GL_TEXTURE0);
    XSync(d, False);
    XFreeGC(client, source_gc);
    XFreePixmap(client, source_image);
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
    Pixmap pm = XCompositeNameWindowPixmap(d, source_image);
    assert(pm && pm != source_image);
    named_pixmap(pm);
    assert(!forget_pixmap(pm+1));
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 7);
    void *image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)pm, NULL);
    assert(image && !forget_pixmap(pm));
    copies = 0;
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(siblings && siblings->damage && !siblings->pixels && copies == 1);
    /* Two distinct damage regions on the same source. */
    glActiveTexture(GL_TEXTURE0+3);
    pixmap_bind(GL_TEXTURE_2D, 8);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image) && copies == 2);
    assert(siblings->damage && siblings->damage != siblings->next->damage);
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
    XCompositeUnredirectWindow(d, source_image, CompositeRedirectManual);
    XSync(d, False);
    XFreeGC(client, source_gc);
    XDestroyWindow(client, source_image);
    XSync(client, False);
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
    named_pixmap(id);
    assert(forget_pixmap(id));
    named_pixmap(id);
    named_pixmap(id+1);
    glActiveTexture(GL_TEXTURE0+2);
    pixmap_bind(GL_TEXTURE_2D, 9);
    void *image = eglCreateImageKHR(d, NULL, EGL_NATIVE_PIXMAP_KHR, (void *)id, NULL);
    assert(image);
    copies = 0;
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image));
    assert(!siblings->damage && siblings->pixels && forget_pixmap(id+1));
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

static void check_upload(void) {
    display = d;
    uint32_t current[37] = {0}, other[37] = {0};
    for (unsigned words = 1; words <= 37; ++words) {
        assert(same_pixels(current, other, words));
        for (unsigned k = 0; k < words; ++k) {
            other[k] = 1u << (k % 32);
            assert(!same_pixels(current, other, words));
            other[k] = 0;
        }
    }
    check_one_image(24, 2, 1);
    check_one_image(32, 7, 3);
    if (attach_image(d, getuid())) {
        check_one_image(24, GL_WIDTH, GL_HEIGHT);
        check_one_image(32, GL_WIDTH, GL_HEIGHT);
        check_one_image(32, GL_WIDTH, 72);
        /* Fits the transfer, exceeds the size of the shared swap buffer. */
        check_one_image(24, GL_WIDTH, GL_WIDTH);
        check_window_source();
        check_shared_source();
        detach_surface();
    }
    EGLint attrs[] = {EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE};
    pixmap_bind(GL_TEXTURE_2D, 4);
    void *buf = (void *)(uintptr_t)30;
    assert(!eglCreateImageKHR(d, NULL, EGL_GL_TEXTURE_2D_KHR, buf, attrs));
    void *image = eglCreateImageKHR(d, &group, EGL_GL_TEXTURE_2D_KHR, buf, attrs);
    assert(image);
    glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
    assert(eglDestroyImageKHR(d, image) && !gl_slot && !images);
    XSync(d, False);
    assert(!errors);
    puts("PASS EGL live native pixmap, alpha and final repaint during EGL upload");
}
