/* ARM32 compositor-adapter EGLImage source-context test.
 * Compiled ONLY for --probe appgl and linked against usr/lib/fajita-gl/libGLESv2.so
 * (never usr/lib/fajita-app-gl). Uses offscreen pbuffers and a private gles-worker. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <X11/Xlib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

typedef EGLImageKHR (*pfn_create_image)(EGLDisplay, EGLContext, EGLenum, EGLClientBuffer, const EGLint *);
typedef EGLBoolean (*pfn_destroy_image)(EGLDisplay, EGLImageKHR);
typedef void (*pfn_target_tex2d)(GLenum, void *);

static pfn_create_image create_img;
static pfn_destroy_image destroy_img;
static pfn_target_tex2d target_tex2d;

static int pixel_eq(const unsigned char *p, unsigned r, unsigned g, unsigned b, unsigned a) {
    return p[0] == r && p[1] == g && p[2] == b && p[3] == a;
}

static EGLContext make_ctx(EGLDisplay d, EGLConfig cfg, EGLContext share) {
    static const EGLint attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    return eglCreateContext(d, cfg, share, attrs);
}

static EGLSurface make_pb(EGLDisplay d, EGLConfig cfg, int w, int h) {
    const EGLint attrs[] = {EGL_WIDTH, w, EGL_HEIGHT, h, EGL_NONE};
    return eglCreatePbufferSurface(d, cfg, attrs);
}

static GLuint make_solid_tex(GLuint name, unsigned char r, unsigned char g, unsigned char b, unsigned char a) {
    unsigned char pixels[4 * 4 * 4];
    for (int i = 0; i < 16; ++i) {
        pixels[i * 4 + 0] = r;
        pixels[i * 4 + 1] = g;
        pixels[i * 4 + 2] = b;
        pixels[i * 4 + 3] = a;
    }
    glBindTexture(GL_TEXTURE_2D, name);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 4, 4, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    return name;
}

static int read_texture_pixel(GLuint dst, unsigned char out[4]) {
    GLuint fbo = 0;
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, dst, 0);
    GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    memset(out, 0, 4);
    if (status == GL_FRAMEBUFFER_COMPLETE)
        glReadPixels(1, 1, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, out);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fbo);
    return status == GL_FRAMEBUFFER_COMPLETE && glGetError() == GL_NO_ERROR;
}

static int read_image_pixel(EGLImageKHR img, unsigned char out[4]) {
    GLuint dst = 0;
    glGenTextures(1, &dst);
    glBindTexture(GL_TEXTURE_2D, dst);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    target_tex2d(GL_TEXTURE_2D, img);
    int ok = read_texture_pixel(dst, out);
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteTextures(1, &dst);
    return ok && glGetError() == GL_NO_ERROR;
}

static int alignment_is(GLint value) {
    GLint pack = 0, unpack = 0;
    glGetIntegerv(GL_PACK_ALIGNMENT, &pack);
    glGetIntegerv(GL_UNPACK_ALIGNMENT, &unpack);
    return pack == value && unpack == value && glGetError() == GL_NO_ERROR;
}

/* A native pixmap is tightly packed even when the caller has requested
 * eight-byte rows. A distinct point on row two detects a stride error. */
static int odd_pixmap(Display *dpy, EGLDisplay d, EGLContext owner, EGLSurface pb,
                      EGLContext other, EGLSurface spare) {
    Pixmap pix = XCreatePixmap(dpy, DefaultRootWindow(dpy), 3, 2, 24);
    GC gc = XCreateGC(dpy, pix, 0, NULL);
    XSetForeground(dpy, gc, 0);
    XFillRectangle(dpy, pix, gc, 0, 0, 3, 2);
    XSetForeground(dpy, gc, 0x123456);
    XDrawPoint(dpy, pix, gc, 1, 1);
    XFreeGC(dpy, gc);
    EGLImageKHR img = create_img(d, EGL_NO_CONTEXT, EGL_NATIVE_PIXMAP_KHR,
                                 (EGLClientBuffer)(uintptr_t)pix, NULL);
    unsigned char px[4];
    int ok = img != EGL_NO_IMAGE_KHR && read_image_pixel(img, px) &&
             pixel_eq(px, 0x12, 0x34, 0x56, 255) && alignment_is(8);
    /* Switch through an unrelated context with no texture bound.
     * Target the original unit without reissuing either binding. */
    GLuint dst = 0;
    glActiveTexture(GL_TEXTURE0+2);
    glGenTextures(1, &dst);
    glBindTexture(GL_TEXTURE_2D, dst);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    if (!ok || !eglMakeCurrent(d, spare, spare, other))
        return 0;
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, 0);
    if (!eglMakeCurrent(d, pb, pb, owner))
        return 0;
    target_tex2d(GL_TEXTURE_2D, img);
    ok = read_texture_pixel(dst, px) && pixel_eq(px, 0x12, 0x34, 0x56, 255) && alignment_is(8);
    glDeleteTextures(1, &dst);
    glActiveTexture(GL_TEXTURE0);
    if (img != EGL_NO_IMAGE_KHR && !destroy_img(d, img))
        ok = 0;
    XFreePixmap(dpy, pix);
    return ok;
}

static int pixel_rows(void) {
    unsigned char source[28], result[32], expected[32];
    for (unsigned i = 0; i < sizeof source; ++i)
        source[i] = i + 1;
    const unsigned char patch[] = {51,52,53,54, 0,0,0,0, 61,62,63,64};
    memset(expected, 0xa5, sizeof expected);
    for (unsigned row = 0; row < 2; ++row) {
        memcpy(expected + row*16, source + row*16, 12);
        memcpy(expected + row*16 + 4, patch + row*8, 4);
    }
    GLuint texture = 0, fbo = 0;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 3, 2, 0, GL_RGBA, GL_UNSIGNED_BYTE, source);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 1, 0, 1, 2, GL_RGBA, GL_UNSIGNED_BYTE, patch);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    int ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE &&
             glGetError() == GL_NO_ERROR;
    /* Neither oversized request can fit the channel. The old texture,
     * the read destination and the next ordinary transfer must survive. */
    unsigned char *large = calloc(2048 * 1024, 4);
    if (large) {
        large[0] = 123;
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 2048, 1024, 0, GL_RGBA, GL_UNSIGNED_BYTE, large);
        ok = ok && glGetError() == GL_OUT_OF_MEMORY;
        glReadPixels(0, 0, 1024, 1024, GL_RGBA, GL_UNSIGNED_BYTE, large);
        ok = ok && glGetError() == GL_OUT_OF_MEMORY && large[0] == 123;
        free(large);
    } else {
        ok = 0;
    }
    memset(result, 0xa5, sizeof result);
    glReadPixels(0, 0, 3, 2, GL_RGBA, GL_UNSIGNED_BYTE, result);
    ok = ok && !memcmp(result, expected, sizeof result) && glGetError() == GL_NO_ERROR;
    /* The same compressed blocks produce different alpha for RGBA and RGB. */
    unsigned char blocks[32];
    for (unsigned i = 0; i < sizeof blocks; i += 8)
        memcpy(blocks + i, (unsigned char[]){0xe4, 0xe4, 0xe4, 0xe4, 1, 0xfc, 31, 0x80}, 8);
    for (int alpha = 0; alpha <= 1; ++alpha) {
        glCompressedTexImage2D(GL_TEXTURE_2D, 0, alpha ? 0x8c02 : 0x8c00, 8, 8, 0, sizeof blocks, blocks);
        glReadPixels(0, 0, 4, 1, GL_RGBA, GL_UNSIGNED_BYTE, result);
        ok = ok && pixel_eq(result, 255, 0, 0, 255) && pixel_eq(result + 4, 127, 0, 127, 255) &&
             pixel_eq(result + 8, 127, 0, 127, alpha ? 0 : 255) && pixel_eq(result + 12, 0, 0, 255, 255) &&
             glGetError() == GL_NO_ERROR;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glDeleteFramebuffers(1, &fbo);
    glDeleteTextures(1, &texture);
    return ok && alignment_is(8);
}

/* The compositor keeps its worker across display reinitialization. Fill
 * every slot after both immediate and deferred termination. */
static int reopen_images(EGLDisplay d, const EGLint *config, const EGLint *attrs,
                         EGLImageKHR stale, int defer) {
    EGLConfig cfg = NULL;
    EGLint n = 0;
    if (!eglInitialize(d, NULL, NULL) || !eglChooseConfig(d, config, &cfg, 1, &n) || n != 1)
        return 0;
    EGLContext ctx = make_ctx(d, cfg, EGL_NO_CONTEXT);
    EGLSurface pb = make_pb(d, cfg, 16, 16);
    if (!ctx || !pb || !eglMakeCurrent(d, pb, pb, ctx))
        return 0;
    GLuint name = 0;
    glGenTextures(1, &name);
    make_solid_tex(name, 11, 33, 55, 255);
    EGLClientBuffer tex = (EGLClientBuffer)(uintptr_t)name;
    EGLImageKHR held[63];
    for (unsigned i = 0; i < 63; ++i) {
        held[i] = create_img(d, ctx, EGL_GL_TEXTURE_2D_KHR, tex, attrs);
        if (!held[i] || held[i] == stale)
            return 0;
    }
    if (create_img(d, ctx, EGL_GL_TEXTURE_2D_KHR, tex, attrs) != EGL_NO_IMAGE_KHR ||
        eglGetError() != EGL_BAD_ALLOC || destroy_img(d, stale) || eglGetError() != EGL_BAD_PARAMETER)
        return 0;
    target_tex2d(GL_TEXTURE_2D, stale);
    if (glGetError() != GL_INVALID_VALUE || glGetError() != GL_NO_ERROR)
        return 0;
    EGLImageKHR old = held[0];
    if (!destroy_img(d, old))
        return 0;
    held[0] = create_img(d, ctx, EGL_GL_TEXTURE_2D_KHR, tex, attrs);
    unsigned char px[4];
    if (!held[0] || held[0] == old || destroy_img(d, old) || eglGetError() != EGL_BAD_PARAMETER ||
        !read_image_pixel(held[0], px) || !pixel_eq(px, 11, 33, 55, 255))
        return 0;
    if (defer) {
        if (!eglTerminate(d) || eglInitialize(d, NULL, NULL) || eglGetError() != EGL_NOT_INITIALIZED ||
            !eglReleaseThread())
            return 0;
        return reopen_images(d, config, attrs, held[0], 0);
    }
    for (unsigned i = 0; i < 63; ++i)
        if (!destroy_img(d, held[i]))
            return 0;
    return eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) &&
           eglDestroyContext(d, ctx) && eglDestroySurface(d, pb) && eglTerminate(d);
}

int main(void) {
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) {
        printf("EGLIMGTEST result=failed block=x11\n");
        return 1;
    }
    EGLDisplay d = eglGetDisplay((EGLNativeDisplayType)dpy);
    EGLint major = 0, minor = 0;
    static const EGLint cfg_attrs[] = {
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_DEPTH_SIZE, 16, EGL_NONE
    };
    EGLConfig cfg = NULL;
    EGLint n = 0;
    if (d == EGL_NO_DISPLAY || !eglInitialize(d, &major, &minor) ||
        !eglBindAPI(EGL_OPENGL_ES_API) || !eglChooseConfig(d, cfg_attrs, &cfg, 1, &n) ||
        n < 1 || !cfg) {
        printf("EGLIMGTEST result=failed block=init err=%x\n", (unsigned)eglGetError());
        return 1;
    }
    const char *ext = eglQueryString(d, EGL_EXTENSIONS);
    create_img = (pfn_create_image)eglGetProcAddress("eglCreateImageKHR");
    destroy_img = (pfn_destroy_image)eglGetProcAddress("eglDestroyImageKHR");
    target_tex2d = (pfn_target_tex2d)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    if (!ext || !strstr(ext, "EGL_KHR_gl_texture_2D_image") ||
        !create_img || !destroy_img || !target_tex2d) {
        printf("EGLIMGTEST result=failed block=ext\n");
        return 1;
    }

    static const EGLint attrs[] = {
        EGL_GL_TEXTURE_LEVEL_KHR, 0, EGL_IMAGE_PRESERVED_KHR, EGL_TRUE, EGL_NONE
    };
    EGLContext ctxA = make_ctx(d, cfg, EGL_NO_CONTEXT);
    EGLContext ctxA2 = ctxA != EGL_NO_CONTEXT ? make_ctx(d, cfg, ctxA) : EGL_NO_CONTEXT;
    EGLContext ctxB = make_ctx(d, cfg, EGL_NO_CONTEXT);
    EGLContext ctxDead = make_ctx(d, cfg, EGL_NO_CONTEXT);
    EGLSurface pbA = make_pb(d, cfg, 16, 16);
    EGLSurface pbA2 = make_pb(d, cfg, 16, 16);
    EGLSurface pbB = make_pb(d, cfg, 16, 16);
    if (ctxA == EGL_NO_CONTEXT || ctxA2 == EGL_NO_CONTEXT || ctxB == EGL_NO_CONTEXT ||
        ctxDead == EGL_NO_CONTEXT || pbA == EGL_NO_SURFACE || pbA2 == EGL_NO_SURFACE ||
        pbB == EGL_NO_SURFACE || !eglDestroyContext(d, ctxDead)) {
        printf("EGLIMGTEST result=failed block=setup\n");
        return 1;
    }

    unsigned char px[4];
    GLuint tA = 0, tB = 0;

    /* Prepare group A texture (red) and test ctx == current. */
    if (!eglMakeCurrent(d, pbA, pbA, ctxA)) {
        printf("EGLIMGTEST result=failed block=make_a\n");
        return 1;
    }
    glGenTextures(1, &tA);
    make_solid_tex(tA, 255, 0, 0, 255);
    EGLImageKHR img = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    if (img == EGL_NO_IMAGE_KHR || !read_image_pixel(img, px) || !pixel_eq(px, 255, 0, 0, 255) ||
        !destroy_img(d, img)) {
        printf("EGLIMGTEST result=failed block=same err=%x px=%u,%u,%u,%u\n",
               (unsigned)eglGetError(), px[0], px[1], px[2], px[3]);
        return 1;
    }

    /* Same share group, different context (ctxA2 current, ctxA passed). */
    if (!eglMakeCurrent(d, pbA2, pbA2, ctxA2)) {
        printf("EGLIMGTEST result=failed block=make_a2\n");
        return 1;
    }
    img = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    if (img == EGL_NO_IMAGE_KHR || !read_image_pixel(img, px) || !pixel_eq(px, 255, 0, 0, 255) ||
        !destroy_img(d, img)) {
        printf("EGLIMGTEST result=failed block=shared err=%x px=%u,%u,%u,%u\n",
               (unsigned)eglGetError(), px[0], px[1], px[2], px[3]);
        return 1;
    }

    /* Different share group, identical app texture name, distinct pixels. */
    if (!eglMakeCurrent(d, pbB, pbB, ctxB)) {
        printf("EGLIMGTEST result=failed block=make_b\n");
        return 1;
    }
    glGenTextures(1, &tB);
    if (tB != tA) {
        printf("EGLIMGTEST result=failed block=name_mismatch tA=%u tB=%u\n", tA, tB);
        return 1;
    }
    make_solid_tex(tB, 0, 255, 0, 255);
    /* ctxB is current, source context is ctxA -> must read RED, not green! */
    img = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    if (img == EGL_NO_IMAGE_KHR || !read_image_pixel(img, px) || !pixel_eq(px, 255, 0, 0, 255) ||
        !destroy_img(d, img)) {
        printf("EGLIMGTEST result=failed block=cross_ab err=%x px=%u,%u,%u,%u\n",
               (unsigned)eglGetError(), px[0], px[1], px[2], px[3]);
        return 1;
    }
    /* ctxA is current, source context is ctxB -> must read GREEN, not red! */
    if (!eglMakeCurrent(d, pbA, pbA, ctxA)) {
        printf("EGLIMGTEST result=failed block=make_a_back\n");
        return 1;
    }
    img = create_img(d, ctxB, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tB, attrs);
    if (img == EGL_NO_IMAGE_KHR || !read_image_pixel(img, px) || !pixel_eq(px, 0, 255, 0, 255) ||
        !destroy_img(d, img)) {
        printf("EGLIMGTEST result=failed block=cross_ba err=%x px=%u,%u,%u,%u\n",
               (unsigned)eglGetError(), px[0], px[1], px[2], px[3]);
        return 1;
    }

    /* Valid ctx while calling thread has EGL_NO_CONTEXT current. */
    if (!eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) ||
        eglGetCurrentContext() != EGL_NO_CONTEXT) {
        printf("EGLIMGTEST result=failed block=detach\n");
        return 1;
    }
    img = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    if (img == EGL_NO_IMAGE_KHR) {
        printf("EGLIMGTEST result=failed block=no_current_create err=%x\n", (unsigned)eglGetError());
        return 1;
    }
    if (!eglMakeCurrent(d, pbB, pbB, ctxB) || !read_image_pixel(img, px) ||
        !pixel_eq(px, 255, 0, 0, 255)) {
        printf("EGLIMGTEST result=failed block=no_current_read err=%x px=%u,%u,%u,%u\n",
               (unsigned)eglGetError(), px[0], px[1], px[2], px[3]);
        return 1;
    }
    if (!eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) ||
        !destroy_img(d, img)) {
        printf("EGLIMGTEST result=failed block=no_current_destroy err=%x\n", (unsigned)eglGetError());
        return 1;
    }

    /* Invalid, destroyed, and wrong-display contexts & bad texture/attr checks. */
    int bad_ok = 1;
    bad_ok = bad_ok && create_img(d, EGL_NO_CONTEXT, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_CONTEXT;
    bad_ok = bad_ok && create_img(d, (EGLContext)0xdead, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_CONTEXT;
    bad_ok = bad_ok && create_img(d, ctxDead, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_CONTEXT;
    bad_ok = bad_ok && create_img((EGLDisplay)0xdead, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_DISPLAY;
    bad_ok = bad_ok && create_img(d, ctxA, EGL_NATIVE_PIXMAP_KHR, (EGLClientBuffer)(uintptr_t)1, NULL) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_CONTEXT;
    bad_ok = bad_ok && create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)99999, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_PARAMETER;
    if (!bad_ok) {
        printf("EGLIMGTEST result=failed block=invalid\n");
        return 1;
    }

    /* Creation failure and slot exhaustion preserve current context, bindings and pixels. */
    if (!eglMakeCurrent(d, pbB, pbB, ctxB)) {
        printf("EGLIMGTEST result=failed block=make_b_restore\n");
        return 1;
    }
    glViewport(0, 0, 16, 16);
    glClearColor(0.0f, 0.0f, 1.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tB);
    static const EGLint bad_attrs[] = {0x9999, 1, EGL_NONE};
    int restore_ok = 1;
    restore_ok = restore_ok && create_img(d, ctxDead, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_CONTEXT;
    restore_ok = restore_ok && create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)99999, attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_PARAMETER;
    restore_ok = restore_ok && create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, bad_attrs) == EGL_NO_IMAGE_KHR && eglGetError() == EGL_BAD_ATTRIBUTE;
    EGLImageKHR held[63];
    int created = 0;
    for (int i = 0; i < 63; ++i) {
        held[i] = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
        if (held[i] == EGL_NO_IMAGE_KHR)
            break;
        ++created;
    }
    EGLImageKHR overflow = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    EGLint ov_err = eglGetError();
    GLint bound = 0;
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &bound);
    glReadPixels(4, 4, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
    restore_ok = restore_ok && created == 63 && overflow == EGL_NO_IMAGE_KHR &&
                 ov_err == EGL_BAD_ALLOC && eglGetCurrentContext() == ctxB &&
                 (GLuint)bound == tB && glGetError() == GL_NO_ERROR &&
                 pixel_eq(px, 0, 0, 255, 255);
    for (int i = 0; i < created; ++i)
        restore_ok = restore_ok && destroy_img(d, held[i]);
    EGLImageKHR after = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    restore_ok = restore_ok && after != EGL_NO_IMAGE_KHR && read_image_pixel(after, px) &&
                 pixel_eq(px, 255, 0, 0, 255) && destroy_img(d, after);
    if (!restore_ok) {
        printf("EGLIMGTEST result=failed block=restore created=%d ov_err=%x bound=%d px=%u,%u,%u,%u\n",
               created, (unsigned)ov_err, bound, px[0], px[1], px[2], px[3]);
        return 1;
    }

    glPixelStorei(GL_PACK_ALIGNMENT, 8);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 8);
    glPixelStorei(GL_PACK_ALIGNMENT, 0);
    int store_ok = glGetError() == GL_INVALID_VALUE;
    glPixelStorei(GL_UNPACK_ALIGNMENT, 3);
    if (!store_ok || glGetError() != GL_INVALID_VALUE || !alignment_is(8) ||
        !eglMakeCurrent(d, pbA2, pbA2, ctxA2) || !alignment_is(4) ||
        !eglMakeCurrent(d, pbB, pbB, ctxB) || !alignment_is(8)) {
        printf("EGLIMGTEST result=failed block=alignment\n");
        return 1;
    }
    if (!odd_pixmap(dpy, d, ctxB, pbB, ctxA, pbA) || !pixel_rows()) {
        printf("EGLIMGTEST result=failed block=pixels\n");
        return 1;
    }
    /* The image survives deletion of its source texture and the last
     * context in its share group, but not display termination. */
    img = create_img(d, ctxA, EGL_GL_TEXTURE_2D_KHR, (EGLClientBuffer)(uintptr_t)tA, attrs);
    if (!img || !eglMakeCurrent(d, pbA, pbA, ctxA)) {
        printf("EGLIMGTEST result=failed block=source\n");
        return 1;
    }
    glBindTexture(GL_TEXTURE_2D, 0);
    glDeleteTextures(1, &tA);
    if (!eglMakeCurrent(d, pbB, pbB, ctxB) || !eglDestroySurface(d, pbA) ||
        !eglDestroySurface(d, pbA2) || !eglDestroyContext(d, ctxA2) || !eglDestroyContext(d, ctxA) ||
        !read_image_pixel(img, px) || !pixel_eq(px, 255, 0, 0, 255)) {
        printf("EGLIMGTEST result=failed block=owner\n");
        return 1;
    }
    glDeleteTextures(1, &tB);
    if (!eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT) ||
        !eglDestroySurface(d, pbB) || !eglDestroyContext(d, ctxB) || !eglTerminate(d) ||
        !reopen_images(d, cfg_attrs, attrs, img, 1)) {
        printf("EGLIMGTEST result=failed block=lifetime err=%x\n", (unsigned)eglGetError());
        return 1;
    }
    XCloseDisplay(dpy);
    printf("EGLIMGTEST result=ok same=1 shared=1 cross=1 no_current=1 invalid=1 slots=63 restore=1 pixels=1 lifetime=1 units=1\n");
    fflush(stdout);
    return 0;
}
