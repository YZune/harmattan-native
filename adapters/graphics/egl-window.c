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
#include "egl_objects.h"
#include "startup_signal.h"

extern int gles_init(void);
#if defined(MOTION_CHECK) || defined(SETTINGS_CHECK) || defined(UI_TRACE)
#include "motion_grid.h"
#endif
static Display *display;
static struct fegl_display objects;
static const struct fegl_driver driver = {
    gles_egl_create_context, gles_egl_destroy_context,
    gles_egl_create_surface, gles_egl_destroy_surface, gles_egl_make_current,
};
static int swap_segment = -1;
static int swap_validated;
#ifdef SHARED_SCREEN
#include "screen_x11.h"
#endif
#ifndef FAJITA_APP_GL
static Window swap_listener;
static Atom swap_atom;
static int handoff_pending;
#endif
static char config;

/* Rust owns the handles and chooses a slot. Only the platform resources
 * stay here, so Xlib never borrows a pointer into Rust state. */
struct surface {
    Drawable id;
    unsigned width, height, depth;
    GC gc;
    XImage *image;
    XShmSegmentInfo shm;
    int attached;
};
static struct surface surfaces[FEGL_SLOTS];

static struct gl_thread *egl_thread(void) {
    return gles_thread_state();
}

static void egl_error(EGLint code) {
    egl_thread()->error = code;
}

static struct surface *surface_of(EGLSurface handle, bool current) {
    unsigned i = 0;
    return fegl_surface_token(&objects, (uintptr_t)handle, current, &i) ? &surfaces[i] : NULL;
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

#ifndef FAJITA_APP_GL
static void release_display_images(void);
static void release_unowned_images(void);
#endif

/* The driver has acknowledged these releases. X11 calls happen outside
 * the Rust borrow and under the same recursive GL lock as the transition. */
static EGLBoolean apply_changes(struct fegl_changes changes) {
    if (changes.error) {
        egl_error(changes.error);
        return EGL_FALSE;
    }
    for (unsigned i = 0; i < FEGL_SLOTS; ++i)
        if (changes.surfaces & (1u << i)) {
            release_surface(&surfaces[i]);
            surfaces[i] = (struct surface){0};
        }
#ifndef FAJITA_APP_GL
    if (changes.contexts && !changes.finish)
        release_unowned_images();
#endif
    if (!changes.finish)
        return EGL_TRUE;
#ifdef FAJITA_APP_GL
    int ok = gles_egl_terminate(1);
    swap_segment = -1;
    swap_validated = 0;
#else
    release_display_images();
    int ok = gles_egl_terminate(0);
#endif
    if (!ok)
        egl_error(EGL_BAD_ACCESS);
    return ok ? EGL_TRUE : EGL_FALSE;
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
    if (!fegl_initialized(&objects)) {
        if (fegl_closing(&objects)) {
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
        fegl_initialize(&objects);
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

EGLBoolean eglTerminate(EGLDisplay d) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    return apply_changes(fegl_terminate(&objects, &driver));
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
    if (!fegl_initialized(&objects)) {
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
    if (!fegl_initialized(&objects)) {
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
    if (!fegl_initialized(&objects)) {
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
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_CONTEXT;
    }
    if (cfg != &config) {
        egl_error(EGL_BAD_CONFIG);
        return EGL_NO_CONTEXT;
    }
    unsigned error = 0;
    unsigned handle = fegl_create_context(&objects, &driver, (uintptr_t)share, &error);
    if (!handle)
        egl_error(error);
    return (EGLContext)(uintptr_t)handle;
}

EGLBoolean eglDestroyContext(EGLDisplay d, EGLContext ctx) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    return apply_changes(fegl_destroy(&objects, &driver, (uintptr_t)ctx, true));
}

static EGLSurface create_surface(Drawable id, unsigned width, unsigned height, unsigned depth) {
    unsigned index = 0, error = 0;
    unsigned handle = fegl_create_surface(&objects, &driver, width, height, id != 0, &index, &error);
    if (!handle) {
        egl_error(error);
        return EGL_NO_SURFACE;
    }
    struct surface *s = &surfaces[index];
    *s = (struct surface){.id = id, .width = width, .height = height, .depth = depth};
    s->shm.shmid = -1;
    if (id)
        fprintf(stderr, "EGL surface=%ux%u depth=%u\n", width, height, depth);
    return (EGLSurface)(uintptr_t)handle;
}

EGLSurface eglCreateWindowSurface(EGLDisplay d, EGLConfig cfg, EGLNativeWindowType window,
                                  const EGLint *attrs) {
    GL_GUARD;
    (void)attrs;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_SURFACE;
    }
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_SURFACE;
    }
    if (cfg != &config || !window || !fegl_has_surface_slot(&objects)) {
        egl_error(cfg != &config ? EGL_BAD_CONFIG : EGL_BAD_NATIVE_WINDOW);
        return EGL_NO_SURFACE;
    }
    Window root;
    int x, y;
    unsigned border, width = 0, height = 0, depth = 0;
    if (!XGetGeometry(display, window, &root, &x, &y, &width, &height, &border, &depth) ||
#ifdef FAJITA_APP_GL
        (depth != 32 && depth != 24))
#else
        (depth != 32 && !(depth == 24 && getenv("FAJITA_MPI"))))
#endif
        width = 0;
    return create_surface(window, width, height, depth);
}

EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig cfg, const EGLint *attrs) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_NO_SURFACE;
    }
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_NO_SURFACE;
    }
    if (cfg != &config) {
        egl_error(EGL_BAD_CONFIG);
        return EGL_NO_SURFACE;
    }
    unsigned width = 0, height = 0;
    for (const EGLint *p = attrs; p && *p != EGL_NONE; p += 2) {
        if (p[0] == EGL_WIDTH)
            width = p[1];
        if (p[0] == EGL_HEIGHT)
            height = p[1];
    }
    return create_surface(0, width, height, 0);
}

EGLSurface eglCreatePixmapSurface(EGLDisplay d, EGLConfig cfg, EGLNativePixmapType pixmap,
                                  const EGLint *attrs) {
    GL_GUARD;
    (void)cfg; (void)pixmap; (void)attrs;
    if (!display_valid(d))
        egl_error(EGL_BAD_DISPLAY);
    else if (!fegl_initialized(&objects))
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
    return apply_changes(fegl_destroy(&objects, &driver, (uintptr_t)handle, false));
}

EGLBoolean eglQuerySurface(EGLDisplay d, EGLSurface handle, EGLint key, EGLint *value) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!value) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle, false);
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
    struct fegl_binding next = {(uintptr_t)ctx, (uintptr_t)draw, (uintptr_t)read};
    struct fegl_changes changes = fegl_bind(&objects, &driver, t->current, next);
    if (!changes.error)
        t->current = next.context;
    return apply_changes(changes);
}

EGLContext eglGetCurrentContext(void) {
    GL_GUARD;
    return (EGLContext)(uintptr_t)egl_thread()->current;
}

EGLDisplay eglGetCurrentDisplay(void) {
    GL_GUARD;
    return egl_thread()->current ? display : EGL_NO_DISPLAY;
}

EGLSurface eglGetCurrentSurface(EGLint kind) {
    GL_GUARD;
    struct fegl_binding b = fegl_binding(&objects, egl_thread()->current);
    if (!b.context)
        return EGL_NO_SURFACE;
    if (kind == EGL_DRAW)
        return (EGLSurface)(uintptr_t)b.draw;
    if (kind == EGL_READ)
        return (EGLSurface)(uintptr_t)b.read;
    egl_error(EGL_BAD_PARAMETER);
    return EGL_NO_SURFACE;
}

EGLBoolean eglSwapInterval(EGLDisplay d, EGLint n) {
    GL_GUARD;
    if (!display_valid(d)) {
        egl_error(EGL_BAD_DISPLAY);
        return EGL_FALSE;
    }
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (n < 0) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    return EGL_TRUE;
}

static EGLBoolean release_thread(struct gl_thread *t) {
    struct fegl_changes changes = t->current || t->context_token ?
        fegl_bind(&objects, &driver, t->current, (struct fegl_binding){0}) :
        fegl_drain(&objects, &driver);
    if (!changes.error) {
        t->current = 0;
        t->error = EGL_SUCCESS;
        t->api = EGL_OPENGL_ES_API;
    }
    return apply_changes(changes);
}

EGLBoolean eglReleaseThread(void) {
    GL_GUARD;
    return release_thread(egl_thread());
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
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!value) {
        egl_error(EGL_BAD_PARAMETER);
        return EGL_FALSE;
    }
    if (!fegl_context_token(&objects, (uintptr_t)ctx)) {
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
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    if (!surface_of(handle, false)) {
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
    /* A failed unbind cannot leave a worker batch pointing at dead TLS. */
    if (t && !release_thread(t) && t->current) {
        fprintf(stderr, "EGL invalid=205\n");
        _exit(71);
    }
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
    struct shmid_ds info = {0};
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
    struct fegl_binding b = fegl_binding(&objects, egl_thread()->current);
    struct surface *s = surface_of((EGLSurface)(uintptr_t)b.draw, true);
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
extern void XFixesDestroyRegion(Display *, XID);
extern XRectangle *XFixesFetchRegion(Display *, XID, int *);
static unsigned current_context(void) {
    return egl_thread()->current;
}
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
    if (!fegl_initialized(&objects)) {
        egl_error(EGL_NOT_INITIALIZED);
        return EGL_FALSE;
    }
    struct fegl_binding b = fegl_binding(&objects, egl_thread()->current);
    unsigned index = 0;
    unsigned token = fegl_surface_token(&objects, (uintptr_t)handle, false, &index);
    if (!token || !b.context || (uintptr_t)handle != b.draw || !surfaces[index].id) {
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    struct surface *s = &surfaces[index];
    if (!s->attached && !attach(s)) {
        release_surface(s);
        egl_error(EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    long dx;
    unsigned stamp, failure = 0;
#ifdef SHARED_SCREEN
    struct screen_offer *offer = NULL;
    static int opcode = -1;
    struct screen_offer frame = {0};
    if (!getenv("FAJITA_MPI")) {
        if (opcode < 0)
            opcode = screen_opcode(display);
        if (opcode)
            offer = &frame;
    }
    int swapped = gles_offer_surface(token, &dx, &stamp, &failure, offer);
#else
    int swapped = gles_swap_surface(token, &dx, &stamp, &failure);
#endif
    if (!swapped) {
        egl_error(failure ? (EGLint)failure : EGL_BAD_SURFACE);
        return EGL_FALSE;
    }
    int ok = 0;
#ifdef SHARED_SCREEN
    if (frame.ticket.low || frame.ticket.high) {
        ok = screen_request(display, opcode, SCREEN_PUBLISH, s->id, frame.ticket).success;
        /* Read back the same locked BO if Xorg needs clipping or a
         * redirected pixmap. Never issue a second native swap. */
        if (!ok && !gles_recover_swap(token)) {
            egl_error(EGL_BAD_SURFACE);
            return EGL_FALSE;
        }
    }
    if (!ok)
        offer = NULL;
#endif
    if (!ok)
        ok = XShmPutImage(display, s->id, s->gc, s->image, 0, 0, 0, 0, GL_WIDTH, GL_HEIGHT, False);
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
#ifdef SHARED_SCREEN
        if (offer) {
            e.xclient.data.l[3] = offer->tag;
            sum = offer->sum;
        } else
#endif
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
