// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the real surface ABI, with stand-ins only for native handles and driver calls. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "../../../adapters/graphics/gles_wire.h"

#define GLES_PBUFFER 1
#define GLES_RENDERER "softpipe"
typedef void *EGLDisplay, *EGLConfig, *EGLSurface, *EGLContext;
typedef int EGLint;
enum { EGL_SUCCESS = 0x3000, EGL_BAD_ALLOC = 0x3003, EGL_BAD_SURFACE = 0x300d,
       EGL_PLATFORM_SURFACELESS_MESA = 1, EGL_PBUFFER_BIT, EGL_WIDTH, EGL_HEIGHT, EGL_NONE,
       GL_RGBA, GL_UNSIGNED_BYTE, GL_NO_ERROR = 0 };
#define EGL_DEFAULT_DISPLAY NULL

static EGLDisplay dpy;
static EGLConfig config;
static int backing, surface, failure;
static uint32_t pixels[GL_WIDTH * GL_HEIGHT];
static unsigned char *swap_pixels = (unsigned char *)pixels;
static char calls[24];
static size_t count;

static void record(char kind) {
    assert(count + 1 < sizeof calls);
    calls[count++] = kind;
    calls[count] = 0;
}

static void expect(const char *sequence) {
    assert(strcmp(calls, sequence) == 0);
    count = 0;
    calls[0] = 0;
}

static EGLDisplay eglGetPlatformDisplay(int platform, void *device, void *attrs) {
    assert(platform == EGL_PLATFORM_SURFACELESS_MESA && !device && !attrs);
    return &dpy;
}

static EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig c, const EGLint *attrs) {
    assert(d == &dpy && c == &config);
    assert(attrs[0] == EGL_WIDTH && attrs[1] == 854 && attrs[2] == EGL_HEIGHT &&
           attrs[3] == 480 && attrs[4] == EGL_NONE);
    record('p');
    return failure == 1 ? NULL : &surface;
}

static void eglDestroySurface(EGLDisplay d, EGLSurface s) {
    assert(d == &dpy && s == &surface);
    record('d');
}

static int eglSwapBuffers(EGLDisplay d, EGLSurface s) {
    assert(d == &dpy && s == &surface);
    record('s');
    return failure != 3;
}

static EGLint eglGetError(void) {
    record('e');
    return EGL_BAD_SURFACE;
}

static uint32_t native_error(void) {
    return eglGetError();
}

static void glReadPixels(int x, int y, int w, int h, int fmt, int type, void *data) {
    assert(!x && !y && w == 854 && h == 480 && fmt == GL_RGBA && type == GL_UNSIGNED_BYTE);
    record('r');
    ((uint32_t *)data)[0] = 0x77224488;
    ((uint32_t *)data)[w*h-1] = 0xaa113355;
}

static int glGetError(void) { return failure == 4; }

#include "../../../adapters/graphics/backend.h"

static void *allocate(bool boot) {
    assert(!boot);
    record('a');
    return failure == 1 ? NULL : &backing;
}

static EGLSurface attach(void *native, bool boot) {
    assert(native == &backing && !boot);
    record('w');
    return failure == 2 ? NULL : &surface;
}

static void retire(void *native) { assert(native == &backing); record('t'); }
static void release(void *native) { assert(native == &backing); record('f'); }

static int context;

static bool bind_boot(EGLSurface s, EGLContext ctx) {
    if (!s) {
        assert(!ctx);
        record('u');
        return failure != 7;
    }
    assert(s == &surface && ctx == &context);
    record('b');
    return failure != 5;
}

static int check_frame(const struct w_window *w) {
    assert(w->egl == &surface && !w->backing);
    record('c');
    return failure == 6 ? 7 : 0;
}

static void destroy_context(EGLContext ctx) {
    assert(ctx == &context);
    record('x');
}

int main(void) {
    struct w_window w = {0};
    const struct surface_ops ops = {allocate, attach, native_error, retire, native_destroy, release};
    EGLConfig choices[] = {&config, &surface};
    assert(!native_display() && NATIVE_SURFACE_TYPE == EGL_PBUFFER_BIT);
    assert(!native_config(choices, 0));
    config = native_config(choices, 2);
    failure = 1;
    assert(gles_open_window(&w, &ops, false) == EGL_BAD_ALLOC);
    assert(!w.egl && !w.backing);
    expect("a");
    failure = 2;
    assert(gles_open_window(&w, &ops, false) == EGL_BAD_SURFACE);
    assert(!w.egl && !w.backing);
    expect("awef");
    failure = 0;
    assert(gles_open_window(&w, &ops, false) == EGL_SUCCESS);
    assert(gles_open_window(&w, &ops, false) == EGL_BAD_SURFACE);
    assert(w.backing == &backing && w.egl == &surface);
    gles_close_window(&w, &ops);
    gles_close_window(&w, &ops);
    assert(!w.egl && !w.backing);
    expect("awtdf");
    failure = 1;
    assert(gles_open_window(&w, &native_ops, true) == EGL_BAD_SURFACE);
    expect("pe");
    failure = 0;
    assert(gles_open_window(&w, &native_ops, true) == EGL_SUCCESS && !w.backing);
    expect("p");
    failure = 3;
    EGLint error = EGL_SUCCESS;
    assert(!native_present(&w, &error, NULL) && error == EGL_BAD_SURFACE);
    expect("se");
    failure = 4;
    assert(!native_present(&w, NULL, NULL) && !pixels[GL_WIDTH - 1]);
    expect("sr");
    failure = 0;
    assert(native_present(&w, NULL, NULL));
    assert(pixels[GL_WIDTH - 1] == 0xaa553311 && pixels[GL_WIDTH * (GL_HEIGHT - 1)] == 0x77884422);
    gles_close_window(&w, &native_ops);
    expect("srd");
    const struct startup_ops startup = {bind_boot, check_frame, destroy_context};
    failure = 1;
    assert(gles_start_window(&w, &native_ops, &startup, &context) == 6);
    expect("pex");
    failure = 5;
    assert(gles_start_window(&w, &native_ops, &startup, &context) == 6);
    gles_close_window(&w, &native_ops);
    expect("pbxd");
    failure = 6;
    assert(gles_start_window(&w, &native_ops, &startup, &context) == 7);
    gles_close_window(&w, &native_ops);
    expect("pbcuxd");
    failure = 0;
    assert(gles_start_window(&w, &native_ops, &startup, &context) == 0);
    gles_close_window(&w, &native_ops);
    expect("pbcuxd");
    failure = 7;
    assert(gles_start_window(&w, &native_ops, &startup, &context) == 6);
    assert(w.egl == &surface);
    expect("pbcux");
    assert(gles_linear_frame(854, 480, true, 1, 0));
    assert(!gles_linear_frame(480, 854, true, 1, 0));
    assert(!gles_linear_frame(854, 480, false, 1, 0));
    assert(!gles_linear_frame(854, 480, true, 2, 0));
    assert(!gles_linear_frame(854, 480, true, 1, 1));
    return 0;
}
