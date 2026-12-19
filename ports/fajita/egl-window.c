/* X11 side of the PR1.3 EGL adapter. Qt 4.7 uses one ES2 share
 * group and one full-screen drawing surface. Native pixmap images stay
 * linked to their X11 contents until their last texture is released. */
#define _GNU_SOURCE
#define USE_X11
#include <EGL/egl.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/extensions/XShm.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include "gles_wire.h"
#include "egl_client.h"
#include "startup_signal.h"

extern int gles_init(void);
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
#include "motion_tag.h"
#endif
static Display *display;
static int initialized;
static int terminate_pending;
static int swap_segment = -1;
static int swap_validated;
#ifndef FAJITA_APP_GL
static Window swap_listener;
static Atom swap_atom;
static int handoff_pending;
#endif
static char config;
enum { SURFACES = 16, CONTEXTS = 16, HANDLE_SURF = 0x11, HANDLE_CTX = 0x12 };

struct surface {
    int live, valid, pending, window;
    unsigned gen;
    uintptr_t handle;
    unsigned token;
    Drawable id;
    unsigned width, height, depth;
    GC gc;
    XImage *image;
    XShmSegmentInfo shm;
    int attached;
};
struct context {
    int live, valid, pending;
    unsigned gen;
    uintptr_t handle;
    unsigned token, group;
};
static struct surface surfaces[SURFACES];
static struct context contexts[CONTEXTS];

static struct gl_thread *egl_thread(void) {
    return gles_thread_state();
}

static void egl_error(EGLint code) {
    egl_thread()->error = code;
}

static uintptr_t make_handle(unsigned tag, unsigned index, unsigned gen) {
    /* tag occupies bits 24..31, the 19-bit generation bits 5..23 and the
     * 1-based slot index bits 0..4, so recycled slots never alias. */
    return ((uintptr_t)tag << 24) | ((uintptr_t)(gen & 0x7ffffu) << 5) | (index + 1);
}

static struct surface *surface_any(EGLSurface handle) {
    uintptr_t h = (uintptr_t)handle;
    if ((h >> 24) != HANDLE_SURF)
        return NULL;
    unsigned index = (unsigned)(h & 0x1fu);
    if (!index || index > SURFACES)
        return NULL;
    struct surface *s = &surfaces[index - 1];
    return s->live && s->handle == h ? s : NULL;
}

static struct surface *surface_of(EGLSurface handle) {
    struct surface *s = surface_any(handle);
    return s && s->valid ? s : NULL;
}

static struct context *context_any(EGLContext handle) {
    uintptr_t h = (uintptr_t)handle;
    if ((h >> 24) != HANDLE_CTX)
        return NULL;
    unsigned index = (unsigned)(h & 0x1fu);
    if (!index || index > CONTEXTS)
        return NULL;
    struct context *c = &contexts[index - 1];
    return c->live && c->handle == h ? c : NULL;
}

static struct context *context_of(EGLContext handle) {
    struct context *c = context_any(handle);
    return c && c->valid ? c : NULL;
}

static int display_valid(EGLDisplay d) {
    return d && d == display;
}

static void release_surface(struct surface *s) {
    if (!s)
        return;
    if (s->image) {
        if (s->shm.shmaddr) {
            if (s->attached && display) {
                XShmDetach(display, &s->shm);
                XSync(display, False);
            }
            shmdt(s->shm.shmaddr);
            s->image->data = NULL;
        }
        XDestroyImage(s->image);
        s->image = NULL;
    }
    if (s->gc && display) {
        XFreeGC(display, s->gc);
        s->gc = NULL;
    }
    s->attached = 0;
    s->shm.shmaddr = NULL;
    s->shm.shmid = -1;
}

static int surface_bound_any(struct surface *s);
static int context_bound_any(struct context *c);

static void surface_destroy_now(struct surface *s) {
    unsigned token = s->token;
    release_surface(s);
    s->live = 0;
    s->valid = 0;
    s->pending = 0;
    s->window = 0;
    s->token = 0;
    s->id = 0;
    if (token)
        gles_egl_destroy_surface(token);
}

static int context_destroy_now(struct context *c, unsigned *failure) {
    unsigned token = c->token;
    if (token && !gles_egl_destroy_context(token, failure))
        return 0;
    c->live = 0;
    c->valid = 0;
    c->pending = 0;
    c->token = 0;
    return 1;
}

static int context_bound_any(struct context *c) {
    for (struct gl_thread *t = gles_thread_list; t; t = t->next)
        if (t->context == c->handle)
            return 1;
    return 0;
}

static int surface_bound_any(struct surface *s) {
    for (struct gl_thread *t = gles_thread_list; t; t = t->next)
        if (t->context && (t->draw == s->handle || t->read == s->handle))
            return 1;
    return 0;
}

static int context_bound_other(struct context *c, struct gl_thread *self) {
    for (struct gl_thread *t = gles_thread_list; t; t = t->next)
        if (t != self && t->context == c->handle)
            return 1;
    return 0;
}

static int surface_bound_other(struct surface *s, struct gl_thread *self) {
    for (struct gl_thread *t = gles_thread_list; t; t = t->next)
        if (t != self && t->context && (t->draw == s->handle || t->read == s->handle))
            return 1;
    return 0;
}

static void destroy_pending_resources(void) {
    for (unsigned i = 0; i < SURFACES; ++i)
        if (surfaces[i].live && surfaces[i].pending && !surface_bound_any(&surfaces[i]))
            surface_destroy_now(&surfaces[i]);
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (contexts[i].live && contexts[i].pending && !context_bound_any(&contexts[i])) {
            unsigned failure = 0;
            context_destroy_now(&contexts[i], &failure);
        }
}

static void maybe_finish_terminate(void) {
    if (!terminate_pending)
        return;
    for (unsigned i = 0; i < SURFACES; ++i)
        if (surfaces[i].live)
            return;
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (contexts[i].live)
            return;
    terminate_pending = 0;
#ifdef FAJITA_APP_GL
    gles_egl_terminate(1);
    swap_segment = -1;
    swap_validated = 0;
#else
    gles_egl_terminate(0);
#endif
}

static struct surface *new_surface(void) {
    for (unsigned i = 0; i < SURFACES; ++i)
        if (!surfaces[i].live) {
            unsigned gen = surfaces[i].gen;
            memset(&surfaces[i], 0, sizeof surfaces[i]);
            gen = (gen + 1) & 0x7ffffu;
            if (!gen)
                gen = 1;
            surfaces[i].gen = gen;
            surfaces[i].live = 1;
            surfaces[i].valid = 1;
            surfaces[i].pending = 0;
            surfaces[i].handle = make_handle(HANDLE_SURF, i, gen);
            surfaces[i].shm.shmid = -1;
            return &surfaces[i];
        }
    return NULL;
}

EGLDisplay eglGetDisplay(EGLNativeDisplayType d) {
    GL_GUARD;
    if (!display)
        display = d;
    if (!display && getenv("FAJITA_MPI"))
        display = XOpenDisplay(NULL);
    if (!display) {
        Display *(*qt_display)(void) = dlsym(RTLD_DEFAULT, "_ZN8QX11Info7displayEv");
        if (qt_display)
            display = qt_display();
    }
    if (!display)
        display = XOpenDisplay(NULL);
    return display;
}

EGLBoolean eglInitialize(EGLDisplay d, EGLint *major, EGLint *minor) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        if (terminate_pending) {
            egl_error(EGL_NOT_INITIALIZED);
            return EGL_FALSE;
        }
        int segment = gles_init();
        if (segment < 0) {
            egl_error(EGL_NOT_INITIALIZED);
            return EGL_FALSE;
        }
        swap_segment = segment;
        swap_validated = 0;
        initialized = 1;
    }
    if (major)
        *major = 1;
    if (minor)
        *minor = 4;
    return EGL_TRUE;
}

EGLint eglGetError(void) {
    GL_GUARD;
    struct gl_thread *t = egl_thread();
    EGLint result = t->error;
    t->error = EGL_SUCCESS;
    return result;
}

#ifdef FAJITA_APP_GL
extern void gles_close(void);
#endif
EGLBoolean eglTerminate(EGLDisplay d) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized)
        return EGL_TRUE;
    initialized = 0;
    for (unsigned i = 0; i < SURFACES; ++i)
        if (surfaces[i].live) {
            surfaces[i].valid = 0;
            surfaces[i].pending = 1;
        }
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (contexts[i].live) {
            contexts[i].valid = 0;
            contexts[i].pending = 1;
        }
    destroy_pending_resources();
    for (unsigned i = 0; i < SURFACES; ++i)
        if (surfaces[i].live) {
            terminate_pending = 1;
            break;
        }
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (contexts[i].live) {
            terminate_pending = 1;
            break;
        }
    if (terminate_pending)
        return EGL_TRUE;
#ifdef FAJITA_APP_GL
    gles_egl_terminate(1);
    swap_segment = -1;
    swap_validated = 0;
#else
    gles_egl_terminate(0);
#endif
    return EGL_TRUE;
}

EGLBoolean eglBindAPI(EGLenum api) {
    GL_GUARD;
    if (api != EGL_OPENGL_ES_API) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    egl_thread()->api = api;
    return EGL_TRUE;
}

EGLenum eglQueryAPI(void) {
    GL_GUARD;
    return egl_thread()->api;
}

EGLBoolean eglWaitClient(void) { return EGL_TRUE; }
EGLBoolean eglWaitGL(void) { return EGL_TRUE; }
EGLBoolean eglWaitNative(EGLint engine) {
    GL_GUARD;
    if (display)
        XSync(display, False);
    if (engine != EGL_CORE_NATIVE_ENGINE) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    return EGL_TRUE;
}

const char *eglQueryString(EGLDisplay d, EGLint key) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return NULL;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return NULL;
    }
    switch (key) {
    case EGL_VERSION: return "1.4";
    case EGL_VENDOR: return "Harmattan Native";
    case EGL_CLIENT_APIS: return "OpenGL_ES";
    case EGL_EXTENSIONS:
#ifdef FAJITA_APP_GL
        /* The application adapter has no EGLImage entry points. */
        return "";
#else
        return "EGL_KHR_image EGL_KHR_image_base EGL_KHR_image_pixmap EGL_KHR_gl_texture_2D_image";
#endif
    default: egl_error(EGL_BAD_PARAMETER); return NULL;
    }
}

EGLBoolean eglGetConfigs(EGLDisplay d, EGLConfig *out, EGLint capacity, EGLint *count) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!count || capacity < 0) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    *count = !out || capacity > 0;
    if (out && capacity)
        out[0] = &config;
    return EGL_TRUE;
}

EGLBoolean eglChooseConfig(EGLDisplay d, const EGLint *attrs, EGLConfig *out,
                           EGLint capacity, EGLint *count) {
    GL_GUARD;
    if (!eglGetConfigs(d, out, capacity, count))
        return EGL_FALSE;
    for (const EGLint *p = attrs; p && *p != EGL_NONE; p += 2) {
        if (p[1] == EGL_DONT_CARE)
            continue;
        if ((p[0] == EGL_RENDERABLE_TYPE && !(p[1] & EGL_OPENGL_ES2_BIT)) ||
            (p[0] == EGL_SAMPLES && p[1] > 0) || (p[0] == EGL_SAMPLE_BUFFERS && p[1] > 0))
            *count = 0;
    }
    return EGL_TRUE;
}

EGLBoolean eglGetConfigAttrib(EGLDisplay d, EGLConfig cfg, EGLint key, EGLint *out) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (cfg != &config) {
        egl_error(EGL_BAD_CONFIG);
        return EGL_FALSE;
    }
    if (!out) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    switch (key) {
    case EGL_CONFIG_ID: *out = 1; break;
    case EGL_BUFFER_SIZE: *out = 32; break;
    case EGL_RED_SIZE: case EGL_GREEN_SIZE: case EGL_BLUE_SIZE: case EGL_ALPHA_SIZE:
    case EGL_STENCIL_SIZE: *out = 8; break;
    case EGL_DEPTH_SIZE: *out = 24; break;
    case EGL_RENDERABLE_TYPE: case EGL_CONFORMANT: *out = EGL_OPENGL_ES2_BIT; break;
    case EGL_SURFACE_TYPE: *out = EGL_WINDOW_BIT | EGL_PBUFFER_BIT; break;
    case EGL_COLOR_BUFFER_TYPE: *out = EGL_RGB_BUFFER; break;
    case EGL_NATIVE_VISUAL_ID: *out = XVisualIDFromVisual(DefaultVisual(display, DefaultScreen(display))); break;
    case EGL_NATIVE_VISUAL_TYPE: *out = TrueColor; break;
    case EGL_CONFIG_CAVEAT: case EGL_TRANSPARENT_TYPE: *out = EGL_NONE; break;
    case EGL_MAX_PBUFFER_WIDTH: *out = GL_WIDTH; break;
    case EGL_MAX_PBUFFER_HEIGHT: *out = GL_HEIGHT; break;
    case EGL_MAX_PBUFFER_PIXELS: *out = GL_WIDTH * GL_HEIGHT; break;
    case EGL_MAX_SWAP_INTERVAL: *out = 1; break;
    default: *out = 0; break;
    }
    return EGL_TRUE;
}

EGLContext eglCreateContext(EGLDisplay d, EGLConfig cfg, EGLContext share, const EGLint *attrs) {
    GL_GUARD;
    (void)attrs;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_CONTEXT;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_CONTEXT;
    }
    if (cfg != &config) {
        egl_error(EGL_BAD_CONFIG);
        return EGL_NO_CONTEXT;
    }
    struct context *shared = NULL;
    if (share != EGL_NO_CONTEXT) {
        shared = context_of(share);
        if (!shared) {
            egl_error(EGL_BAD_CONTEXT);
            return EGL_NO_CONTEXT;
        }
    }
    struct context *slot = NULL;
    unsigned index = 0;
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (!contexts[i].live) {
            slot = &contexts[i];
            index = i;
            break;
        }
    if (!slot) {
        egl_error(EGL_BAD_ALLOC);
        return EGL_NO_CONTEXT;
    }
    unsigned token = 0, group = 0, failure = 0;
    if (!gles_egl_create_context(shared ? shared->token : 0, &token, &group, &failure)) {
        egl_error(failure ? (EGLint)failure : EGL_BAD_ALLOC);
        return EGL_NO_CONTEXT;
    }
    unsigned gen = (slot->gen + 1) & 0x7ffffu;
    if (!gen)
        gen = 1;
    memset(slot, 0, sizeof *slot);
    slot->live = 1;
    slot->valid = 1;
    slot->gen = gen;
    slot->handle = make_handle(HANDLE_CTX, index, gen);
    slot->token = token;
    slot->group = group;
    return (EGLContext)(uintptr_t)slot->handle;
}

EGLBoolean eglDestroyContext(EGLDisplay d, EGLContext ctx) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    struct context *c = context_of(ctx);
    if (!c) {
        egl_error(EGL_BAD_CONTEXT);
        return EGL_FALSE;
    }
    c->valid = 0;
    c->pending = 1;
    if (!context_bound_any(c)) {
        unsigned failure = 0;
        if (!context_destroy_now(c, &failure)) {
            c->valid = 1;
            c->pending = 0;
            egl_error(failure ? (EGLint)failure : EGL_BAD_ALLOC);
            return EGL_FALSE;
        }
    }
    return EGL_TRUE;
}

EGLSurface eglCreateWindowSurface(EGLDisplay d, EGLConfig cfg, EGLNativeWindowType window,
                                  const EGLint *attrs) {
    GL_GUARD;
    (void)attrs;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_SURFACE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_SURFACE;
    }
    struct surface *s = cfg == &config && window ? new_surface() : NULL;
    Window root;
    int x, y;
    unsigned border;
    if (!s || !XGetGeometry(display, window, &root, &x, &y, &s->width, &s->height, &border, &s->depth) ||
        s->width != GL_WIDTH || s->height != GL_HEIGHT ||
#ifdef FAJITA_APP_GL
        (s->depth != 32 && s->depth != 24)) {
#else
        (s->depth != 32 && !(s->depth == 24 && getenv("FAJITA_MPI")))) {
#endif
        if (s) {
            s->live = 0;
            s->valid = 0;
        }
        egl_error(cfg != &config ? EGL_BAD_CONFIG : EGL_BAD_NATIVE_WINDOW);
        return EGL_NO_SURFACE;
    }
    unsigned failure = 0;
    if (!gles_egl_create_surface(s->width, s->height, 1, &s->token, &failure)) {
        s->live = 0;
        s->valid = 0;
        egl_error(failure ? (EGLint)failure : EGL_BAD_ALLOC);
        return EGL_NO_SURFACE;
    }
    s->id = window;
    s->window = 1;
    fprintf(stderr, "EGL surface=%ux%u depth=%u\n", s->width, s->height, s->depth);
    return (EGLSurface)(uintptr_t)s->handle;
}

EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig cfg, const EGLint *attrs) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_SURFACE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_SURFACE;
    }
    if (cfg != &config) {
        egl_error(EGL_BAD_CONFIG);
        return EGL_NO_SURFACE;
    }
    struct surface *s = new_surface();
    if (!s) {
        egl_error(EGL_BAD_ALLOC);
        return EGL_NO_SURFACE;
    }
    for (const EGLint *p = attrs; p && *p != EGL_NONE; p += 2) {
        if (p[0] == EGL_WIDTH)
            s->width = p[1];
        if (p[0] == EGL_HEIGHT)
            s->height = p[1];
    }
    if (!s->width || !s->height || s->width > GL_WIDTH || s->height > GL_HEIGHT) {
        s->live = 0;
        s->valid = 0;
        egl_error(EGL_BAD_ALLOC);
        return EGL_NO_SURFACE;
    }
    unsigned failure = 0;
    if (!gles_egl_create_surface(s->width, s->height, 0, &s->token, &failure)) {
        s->live = 0;
        s->valid = 0;
        egl_error(failure ? (EGLint)failure : EGL_BAD_ALLOC);
        return EGL_NO_SURFACE;
    }
    return (EGLSurface)(uintptr_t)s->handle;
}

EGLSurface eglCreatePixmapSurface(EGLDisplay d, EGLConfig cfg, EGLNativePixmapType pixmap,
                                  const EGLint *attrs) {
    GL_GUARD;
    (void)cfg; (void)pixmap; (void)attrs;
    if (!display_valid(d))
        egl_error(EGL_BAD_DISPLAY);
    else if (!initialized)
        egl_error(EGL_NOT_INITIALIZED);
    else
        egl_error(EGL_BAD_MATCH);
    return EGL_NO_SURFACE;
}

EGLBoolean eglDestroySurface(EGLDisplay d, EGLSurface handle) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    s->valid = 0;
    s->pending = 1;
    if (!surface_bound_any(s))
        surface_destroy_now(s);
    return EGL_TRUE;
}

EGLBoolean eglQuerySurface(EGLDisplay d, EGLSurface handle, EGLint key, EGLint *value) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!value) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    switch (key) {
    case EGL_WIDTH: *value = s->width; break;
    case EGL_HEIGHT: *value = s->height; break;
    case EGL_RENDER_BUFFER: *value = EGL_BACK_BUFFER; break;
    case EGL_SWAP_BEHAVIOR: *value = EGL_BUFFER_PRESERVED; break;
    case EGL_CONFIG_ID: *value = 1; break;
    default: *value = 0; break;
    }
    return EGL_TRUE;
}

EGLBoolean eglMakeCurrent(EGLDisplay d, EGLSurface draw, EGLSurface read, EGLContext ctx) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    struct gl_thread *t = egl_thread();
    if (ctx == EGL_NO_CONTEXT) {
        if (draw != EGL_NO_SURFACE || read != EGL_NO_SURFACE) {
            egl_error(EGL_BAD_MATCH);
            return EGL_FALSE;
        }
        unsigned failure = 0;
        if (gles_connected() && gles_egl_make_current(0, 0, 0, &failure) != 1) {
            egl_error(failure ? (EGLint)failure : EGL_BAD_ACCESS);
            return EGL_FALSE;
        }
        t->context = t->draw = t->read = 0;
        destroy_pending_resources();
        maybe_finish_terminate();
        return EGL_TRUE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (draw == EGL_NO_SURFACE || read == EGL_NO_SURFACE) {
        egl_error(EGL_BAD_MATCH);
        return EGL_FALSE;
    }
    struct context *c = context_of(ctx);
    if (!c) {
        egl_error(EGL_BAD_CONTEXT);
        return EGL_FALSE;
    }
    struct surface *dp = surface_of(draw);
    struct surface *rp = surface_of(read);
    if (!dp || !rp) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    if (context_bound_other(c, t) || surface_bound_other(dp, t) || surface_bound_other(rp, t)) {
        egl_error(EGL_BAD_ACCESS);
        return EGL_FALSE;
    }
    unsigned failure = 0;
    if (gles_egl_make_current(c->token, dp->token, rp->token, &failure) != 1) {
        egl_error(failure ? (EGLint)failure : EGL_BAD_ACCESS);
        return EGL_FALSE;
    }
    t->context = (uintptr_t)ctx;
    t->draw = (uintptr_t)draw;
    t->read = (uintptr_t)read;
    destroy_pending_resources();
    maybe_finish_terminate();
    return EGL_TRUE;
}

EGLContext eglGetCurrentContext(void) {
    GL_GUARD;
    return (EGLContext)(uintptr_t)egl_thread()->context;
}

EGLDisplay eglGetCurrentDisplay(void) {
    GL_GUARD;
    return egl_thread()->context ? display : EGL_NO_DISPLAY;
}

EGLSurface eglGetCurrentSurface(EGLint kind) {
    GL_GUARD;
    struct gl_thread *t = egl_thread();
    if (!t->context)
        return EGL_NO_SURFACE;
    if (kind == EGL_DRAW)
        return (EGLSurface)(uintptr_t)t->draw;
    if (kind == EGL_READ)
        return (EGLSurface)(uintptr_t)t->read;
    egl_error(EGL_BAD_PARAMETER);
    return EGL_NO_SURFACE;
}

EGLBoolean eglSwapInterval(EGLDisplay d, EGLint n) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (n < 0) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    return EGL_TRUE;
}

EGLBoolean eglReleaseThread(void) {
    GL_GUARD;
    struct gl_thread *t = egl_thread();
    if (gles_connected() && (t->context || t->draw || t->read || t->active))
        gles_egl_release_thread();
    t->context = t->draw = t->read = 0;
    t->error = EGL_SUCCESS;
    t->api = EGL_OPENGL_ES_API;
    destroy_pending_resources();
    maybe_finish_terminate();
    return EGL_TRUE;
}

EGLBoolean eglCopyBuffers(EGLDisplay d, EGLSurface s, EGLNativePixmapType target) {
    GL_GUARD;
    (void)d; (void)s; (void)target;
    egl_error(EGL_BAD_NATIVE_PIXMAP);
    return EGL_FALSE;
}

EGLSurface eglCreatePbufferFromClientBuffer(EGLDisplay d, EGLenum type, EGLClientBuffer buffer,
                                            EGLConfig cfg, const EGLint *attrs) {
    GL_GUARD;
    (void)d; (void)type; (void)buffer; (void)cfg; (void)attrs;
    egl_error(EGL_BAD_PARAMETER);
    return EGL_NO_SURFACE;
}

EGLBoolean eglQueryContext(EGLDisplay d, EGLContext ctx, EGLint key, EGLint *value) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!value) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    if (!context_of(ctx)) {
        egl_error(EGL_BAD_CONTEXT);
        return EGL_FALSE;
    }
    switch (key) {
    case EGL_CONFIG_ID: *value = 1; break;
    case EGL_CONTEXT_CLIENT_VERSION: *value = 2; break;
    default: *value = 0; break;
    }
    return EGL_TRUE;
}

EGLBoolean eglSurfaceAttrib(EGLDisplay d, EGLSurface handle, EGLint key, EGLint value) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!surface_of(handle)) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    if (value < 0) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    (void)key;
    return EGL_TRUE;
}

void egl_thread_exit_hook(struct gl_thread *t) {
    if (!t)
        return;
    if (gles_connected() && (t->context || t->draw || t->read || t->active))
        gles_egl_release_thread();
    t->context = t->draw = t->read = 0;
    t->error = EGL_SUCCESS;
    t->api = EGL_OPENGL_ES_API;
    destroy_pending_resources();
    maybe_finish_terminate();
}

static int attach(struct surface *s) {
    s->gc = XCreateGC(display, s->id, 0, NULL);
    if (!s->gc)
        return 0;
    XShmSegmentInfo *shm = &s->shm;
    s->image = XShmCreateImage(display, DefaultVisual(display, DefaultScreen(display)), s->depth,
                               ZPixmap, NULL, shm, GL_WIDTH, GL_HEIGHT);
    if (!s->image || s->image->bits_per_pixel != 32 ||
        s->image->bytes_per_line != GL_WIDTH * 4 || s->image->byte_order != LSBFirst) {
#ifdef FAJITA_APP_GL
        fprintf(stderr, "EGL attach_image bpp=%d line=%d order=%d depth=%u\n",
                s->image ? s->image->bits_per_pixel : -1,
                s->image ? s->image->bytes_per_line : -1,
                s->image ? s->image->byte_order : -1, s->depth);
#endif
        return 0;
    }
    shm->shmid = swap_segment;
    struct shmid_ds info;
    if (shm->shmid < 0 || shmctl(shm->shmid, IPC_STAT, &info) ||
        info.shm_segsz != GL_BYTES || info.shm_perm.uid != getuid() ||
        info.shm_perm.cuid != getuid() || (info.shm_perm.mode & 0777) != 0600) {
#ifdef FAJITA_APP_GL
        fprintf(stderr, "EGL attach_shm id=%d size=%zu uid=%u cuid=%u mode=%o\n",
                shm->shmid, (size_t)info.shm_segsz, (unsigned)info.shm_perm.uid,
                (unsigned)info.shm_perm.cuid, (unsigned)info.shm_perm.mode);
#endif
        return 0;
    }
    char *data = shmat(shm->shmid, NULL, 0);
    if (data != (char *)-1) {
        /* Check the startup pattern once per render channel. Later window
         * surfaces reuse the same segment after real swaps overwrite it. */
        if (!swap_validated && !gl_swap_pattern((const unsigned char *)data)) {
#ifdef FAJITA_APP_GL
            fprintf(stderr, "EGL attach_pattern=0\n");
#endif
            shmdt(data);
            return 0;
        }
        swap_validated = 1;
        /* Xorg also fills this private segment with input pixmaps. */
        shm->readOnly = False;
        s->image->data = shm->shmaddr = data;
        s->attached = XShmAttach(display, shm);
        XSync(display, False);
    }
    if (s->attached)
        fprintf(stderr, "EGL shared_swap=1\n");
#ifdef FAJITA_APP_GL
    else
        fprintf(stderr, "EGL attach_xshm=0 shmid=%d\n", shm->shmid);
#endif
    return s->attached;
}

/* Single-threaded GL. XSync finishes the last put before this buffer
 * can receive another pixmap. The next swap replaces it in full. */
__attribute__((visibility("hidden")))
XImage *egl_upload_buffer(Display **d) {
    GL_GUARD;
    struct gl_thread *t = egl_thread();
    struct surface *s = surface_any((EGLSurface)(uintptr_t)t->draw);
    *d = display;
    return s && s->attached ? s->image : NULL;
}

#ifndef FAJITA_APP_GL
/* Use the same connection as Qt's redirect requests and the fullscreen
 * put. An empty property on the bridge's private input-only window marks
 * the interval in which the contents of the X root are not a frame. */
__attribute__((visibility("hidden")))
void egl_handoff(int entering) {
    if (!swap_listener || handoff_pending == entering)
        return;
    handoff_pending = entering;
    if (entering)
        XChangeProperty(display, swap_listener, swap_atom, XA_CARDINAL, 32, PropModeReplace, NULL, 0);
    else
        XDeleteProperty(display, swap_listener, swap_atom);
}
#endif

static unsigned serial;
#ifndef FAJITA_APP_GL
/* The locked Harmattan SDK has Xlib but omits the Damage and
 * Fixes declarations. Their shared libraries come from PR1.3. */
#include <EGL/eglext.h>
#include <GLES2/gl2.h>

extern int XDamageQueryVersion(Display *, int *, int *);
extern XID XDamageCreate(Display *, Drawable, int);
extern void XDamageDestroy(Display *, XID);
extern void XDamageSubtract(Display *, XID, XID, XID);
extern int XFixesQueryVersion(Display *, int *, int *);
extern XID XFixesCreateRegion(Display *, XRectangle *, int);
extern XRectangle *XFixesFetchRegion(Display *, XID, int *);
static unsigned context_token_for(EGLContext ctx) {
    struct context *c = context_of(ctx);
    return c ? c->token : 0;
}
#define FAJITA_EGL_CONTEXT_TOKEN(ctx) context_token_for(ctx)
#include "egl_pixmap.h"

/* The X server and mcompositor still own redirection and its lifetime. */
Pixmap XCompositeNameWindowPixmap(Display *d, Window w) {
    Pixmap (*name)(Display *, Window) = dlsym(RTLD_NEXT, "XCompositeNameWindowPixmap");
    if (!name)
        _exit(74);
    return d == display ? window_pixmap(d, w, name) : name(d, w);
}

int XFreePixmap(Display *d, Pixmap id) {
    int (*release)(Display *, Pixmap) = dlsym(RTLD_NEXT, "XFreePixmap");
    if (!release)
        _exit(74);
    if (d == display && defer_window_free(id))
        return 1;
    return release(d, id);
}
#endif
#ifdef MOTION_CHECK
unsigned egl_last_swap(void) { return serial; }
#endif

EGLBoolean eglSwapBuffers(EGLDisplay d, EGLSurface handle) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!initialized) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    struct gl_thread *thread = egl_thread();
    if (!thread->context || (uintptr_t)handle != thread->draw) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s || !s->window || !s->id || (!s->attached && (s->gc || !attach(s)))) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    long dx;
    unsigned stamp, failure = 0;
    /* The reply transfers ownership of the worker's completed pixels.
     * XSync below finishes the read before the next swap may write. */
    if (!gles_swap_surface(s->token, &dx, &stamp, &failure)) {
        egl_error(failure ? (EGLint)failure : EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    int ok = XShmPutImage(display, s->id, s->gc, s->image, 0, 0, 0, 0, GL_WIDTH, GL_HEIGHT, False);
#ifdef FAJITA_APP_GL
    (void)dx;
    (void)stamp;
    if (ok)
        ++serial;
    XSync(display, False);
    return ok;
#else
    /* A normal redirected window reaches mcompositor through XDamage. */
    if (getenv("FAJITA_MPI")) {
        XSync(display, False);
        if (ok && ++serial == 1)
            fprintf(stderr, "MPI surface=%u depth=%u\n", s->width, s->depth);
        if (ok && wave_at_frame_boundary())
            fprintf(stderr, "MPI wave_frame=%u\n", serial);
        return ok;
    }
    /* A redirected overlay update need not damage the X root. Send the
     * display reader a wakeup on this connection, after the actual put. */
    if (!swap_atom)
        swap_atom = XInternAtom(display, "_FAJITA_SWAP", False);
    if (!swap_listener)
        swap_listener = XGetSelectionOwner(display, swap_atom);
    if (ok)
        ++serial;
    if (swap_listener && ok) {
        egl_handoff(0);
        XEvent e = {0};
        e.xclient.type = ClientMessage;
        e.xclient.window = swap_listener;
        e.xclient.message_type = swap_atom;
        e.xclient.format = 32;
        e.xclient.data.l[0] = serial;
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
        e.xclient.data.l[1] = dx;
        e.xclient.data.l[2] = stamp;
        unsigned sum;
        e.xclient.data.l[3] = motion_grid(s->image->data, s->image->bytes_per_line, TAG_X11, &sum);
        e.xclient.data.l[4] = sum;
#endif
        XSendEvent(display, swap_listener, False, NoEventMask, &e);
    }
    XSync(display, False);
    return ok;
#endif
}

EGLBoolean eglBindTexImage(EGLDisplay d, EGLSurface s, EGLint b) {
    GL_GUARD;
    (void)d; (void)s; (void)b;
    egl_error(EGL_BAD_MATCH);
    return EGL_FALSE;
}

EGLBoolean eglReleaseTexImage(EGLDisplay d, EGLSurface s, EGLint b) {
    return eglBindTexImage(d, s, b);
}

__eglMustCastToProperFunctionPointerType eglGetProcAddress(const char *name) {
    if (!name || (strncmp(name, "gl", 2) && strncmp(name, "egl", 3)))
        return NULL;
#ifdef FAJITA_APP_GL
    /* The application adapter does not declare EGLImage/KHR extensions.
     * Do not leak a symbol from another EGL library in the process. */
    static const char *const unsupported[] = {
        "eglCreateImageKHR", "eglDestroyImageKHR", "eglCreateImage", "eglDestroyImage",
        "glEGLImageTargetTexture2DOES", "glEGLImageTargetRenderbufferStorageOES",
    };
    for (unsigned i = 0; i < sizeof unsupported / sizeof *unsupported; ++i)
        if (!strcmp(name, unsupported[i]))
            return NULL;
#endif
    return (__eglMustCastToProperFunctionPointerType)dlsym(RTLD_DEFAULT, name);
}
