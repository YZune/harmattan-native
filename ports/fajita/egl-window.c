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
static EGLint error = EGL_SUCCESS;
static EGLSurface current, reading;
static EGLContext context;
static Display *display;
static int swap_segment = -1;
static int swap_validated;
#ifndef FAJITA_APP_GL
static Window swap_listener;
static Atom swap_atom;
static int handoff_pending;
#endif
static char config;
enum { SURFACES = 16, CONTEXTS = 16 };

struct surface {
    int live, window;
    unsigned token;
    Drawable id;
    unsigned width, height, depth;
    GC gc;
    XImage *image;
    XShmSegmentInfo shm;
    int attached;
};
struct context {
    int live;
    unsigned token, group;
};
static struct surface surfaces[SURFACES];
static struct context contexts[CONTEXTS];

static struct surface *surface_of(EGLSurface handle) {
    for (unsigned i = 0; i < SURFACES; ++i)
        if (handle == (EGLSurface)&surfaces[i])
            return surfaces[i].live ? &surfaces[i] : NULL;
    return NULL;
}

static struct context *context_of(EGLContext handle) {
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (handle == (EGLContext)&contexts[i])
            return contexts[i].live ? &contexts[i] : NULL;
    return NULL;
}

static void release_surface(struct surface *s, Display *dpy) {
    if (!s)
        return;
    if (s->image) {
        if (s->shm.shmaddr) {
            if (s->attached && dpy) {
                XShmDetach(dpy, &s->shm);
                XSync(dpy, False);
            }
            shmdt(s->shm.shmaddr);
            s->image->data = NULL;
        }
        XDestroyImage(s->image);
        s->image = NULL;
    }
    if (s->gc && dpy) {
        XFreeGC(dpy, s->gc);
        s->gc = NULL;
    }
    s->attached = 0;
    s->shm.shmaddr = NULL;
    s->shm.shmid = -1;
    s->live = 0;
    s->token = 0;
}

EGLDisplay eglGetDisplay(EGLNativeDisplayType d) {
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
    if (!d || (swap_segment = gles_init()) < 0) {
        error = EGL_NOT_INITIALIZED;
        return EGL_FALSE;
    }
    if (major)
        *major = 1;
    if (minor)
        *minor = 4;
    return EGL_TRUE;
}

EGLint eglGetError(void) {
    EGLint result = error;
    error = EGL_SUCCESS;
    return result;
}

#ifdef FAJITA_APP_GL
extern void gles_close(void);
#endif
EGLBoolean eglTerminate(EGLDisplay d) {
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    for (unsigned i = 0; i < SURFACES; ++i)
        if (surfaces[i].live)
            release_surface(&surfaces[i], display);
    for (unsigned i = 0; i < CONTEXTS; ++i)
        contexts[i].live = 0;
    current = reading = EGL_NO_SURFACE;
    context = EGL_NO_CONTEXT;
#ifdef FAJITA_APP_GL
    gles_egl_terminate(1);
    swap_validated = 0;
    display = NULL;
#else
    gles_egl_terminate(0);
#endif
    return EGL_TRUE;
}
EGLBoolean eglBindAPI(EGLenum api) { return api == EGL_OPENGL_ES_API; }
EGLenum eglQueryAPI(void) { return EGL_OPENGL_ES_API; }
EGLBoolean eglWaitClient(void) { return EGL_TRUE; }
EGLBoolean eglWaitGL(void) { return EGL_TRUE; }
EGLBoolean eglWaitNative(EGLint engine) {
    if (display)
        XSync(display, False);
    return engine == EGL_CORE_NATIVE_ENGINE;
}

const char *eglQueryString(EGLDisplay d, EGLint key) {
    (void)d;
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
    default: error = EGL_BAD_PARAMETER; return NULL;
    }
}

EGLBoolean eglGetConfigs(EGLDisplay d, EGLConfig *out, EGLint capacity, EGLint *count) {
    if (!d || !count || capacity < 0)
        return EGL_FALSE;
    *count = !out || capacity > 0;
    if (out && capacity)
        out[0] = &config;
    return EGL_TRUE;
}

EGLBoolean eglChooseConfig(EGLDisplay d, const EGLint *attrs, EGLConfig *out,
                           EGLint capacity, EGLint *count) {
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
    if (!d || cfg != &config || !out)
        return EGL_FALSE;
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

static struct surface *new_surface(void) {
    for (unsigned i = 0; i < SURFACES; ++i)
        if (!surfaces[i].live) {
            memset(&surfaces[i], 0, sizeof surfaces[i]);
            surfaces[i].live = 1;
            return &surfaces[i];
        }
    return NULL;
}

EGLContext eglCreateContext(EGLDisplay d, EGLConfig cfg, EGLContext share, const EGLint *attrs) {
    (void)attrs;
    if (!d || d != display || cfg != &config) {
        error = EGL_BAD_MATCH;
        return EGL_NO_CONTEXT;
    }
    struct context *shared = NULL;
    if (share != EGL_NO_CONTEXT) {
        shared = context_of(share);
        if (!shared) {
            error = EGL_BAD_CONTEXT;
            return EGL_NO_CONTEXT;
        }
    }
    struct context *slot = NULL;
    for (unsigned i = 0; i < CONTEXTS; ++i)
        if (!contexts[i].live) {
            slot = &contexts[i];
            break;
        }
    if (!slot) {
        error = EGL_BAD_ALLOC;
        return EGL_NO_CONTEXT;
    }
    unsigned token = 0, group = 0;
    if (!gles_egl_create_context(shared ? shared->token : 0, &token, &group)) {
        error = EGL_BAD_ALLOC;
        return EGL_NO_CONTEXT;
    }
    memset(slot, 0, sizeof *slot);
    slot->live = 1;
    slot->token = token;
    slot->group = group;
    return slot;
}

EGLBoolean eglDestroyContext(EGLDisplay d, EGLContext ctx) {
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    struct context *c = context_of(ctx);
    if (!c) {
        error = EGL_BAD_CONTEXT;
        return EGL_FALSE;
    }
    if (context == ctx) {
        context = EGL_NO_CONTEXT;
        current = reading = EGL_NO_SURFACE;
    }
    gles_egl_destroy_context(c->token);
    c->live = 0;
    return EGL_TRUE;
}

EGLSurface eglCreateWindowSurface(EGLDisplay d, EGLConfig cfg, EGLNativeWindowType window,
                                  const EGLint *attrs) {
    (void)attrs;
    struct surface *s = d && d == display && cfg == &config ? new_surface() : NULL;
    Window root;
    int x, y;
    unsigned border;
    if (!s || !window ||
        !XGetGeometry(d, window, &root, &x, &y, &s->width, &s->height, &border, &s->depth) ||
        s->width != GL_WIDTH || s->height != GL_HEIGHT ||
#ifdef FAJITA_APP_GL
        (s->depth != 32 && s->depth != 24)) {
#else
        (s->depth != 32 && !(s->depth == 24 && getenv("FAJITA_MPI")))) {
#endif
        if (s)
            s->live = 0;
        error = !d || d != display || cfg != &config || !window ? EGL_BAD_NATIVE_WINDOW :
                EGL_BAD_NATIVE_WINDOW;
        return EGL_NO_SURFACE;
    }
    if (!gles_egl_create_surface(s->width, s->height, 1, &s->token)) {
        s->live = 0;
        error = EGL_BAD_ALLOC;
        return EGL_NO_SURFACE;
    }
    s->id = window;
    s->window = 1;
    fprintf(stderr, "EGL surface=%ux%u depth=%u\n", s->width, s->height, s->depth);
    return s;
}

EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig cfg, const EGLint *attrs) {
    if (!d || d != display || cfg != &config) {
        error = EGL_BAD_MATCH;
        return EGL_NO_SURFACE;
    }
    struct surface *s = new_surface();
    if (!s) {
        error = EGL_BAD_ALLOC;
        return EGL_NO_SURFACE;
    }
    for (const EGLint *p = attrs; p && *p != EGL_NONE; p += 2) {
        if (p[0] == EGL_WIDTH)
            s->width = p[1];
        if (p[0] == EGL_HEIGHT)
            s->height = p[1];
    }
    if (!s->width || !s->height || s->width > GL_WIDTH || s->height > GL_HEIGHT ||
        !gles_egl_create_surface(s->width, s->height, 0, &s->token)) {
        s->live = 0;
        error = EGL_BAD_ALLOC;
        return EGL_NO_SURFACE;
    }
    return s;
}

EGLSurface eglCreatePixmapSurface(EGLDisplay d, EGLConfig cfg, EGLNativePixmapType pixmap,
                                  const EGLint *attrs) {
    (void)d; (void)cfg; (void)pixmap; (void)attrs;
    error = EGL_BAD_MATCH;
    return EGL_NO_SURFACE;
}

EGLBoolean eglDestroySurface(EGLDisplay d, EGLSurface handle) {
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s) {
        error = EGL_BAD_SURFACE;
        return EGL_FALSE;
    }
    unsigned token = s->token;
    int was_current = current == handle || reading == handle;
    release_surface(s, d);
    if (was_current) {
        current = reading = EGL_NO_SURFACE;
        context = EGL_NO_CONTEXT;
    }
    gles_egl_destroy_surface(token);
    return EGL_TRUE;
}

EGLBoolean eglQuerySurface(EGLDisplay d, EGLSurface handle, EGLint key, EGLint *value) {
    if (!d || d != display || !value) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s) {
        error = EGL_BAD_SURFACE;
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
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    if (ctx == EGL_NO_CONTEXT) {
        if (draw != EGL_NO_SURFACE || read != EGL_NO_SURFACE) {
            error = EGL_BAD_MATCH;
            return EGL_FALSE;
        }
        if (!gles_egl_make_current(0, 0, 0)) {
            error = EGL_BAD_MATCH;
            return EGL_FALSE;
        }
        current = reading = EGL_NO_SURFACE;
        context = EGL_NO_CONTEXT;
        return EGL_TRUE;
    }
    struct context *c = context_of(ctx);
    struct surface *dp = surface_of(draw);
    struct surface *rp = surface_of(read);
    if (!c) {
        error = EGL_BAD_CONTEXT;
        return EGL_FALSE;
    }
    if (!dp || !rp) {
        error = EGL_BAD_SURFACE;
        return EGL_FALSE;
    }
    if (!gles_egl_make_current(c->token, dp->token, rp->token)) {
        error = EGL_BAD_MATCH;
        return EGL_FALSE;
    }
    current = draw;
    reading = read;
    context = ctx;
    return EGL_TRUE;
}

EGLContext eglGetCurrentContext(void) { return context; }
EGLDisplay eglGetCurrentDisplay(void) { return context != EGL_NO_CONTEXT ? display : EGL_NO_DISPLAY; }
EGLSurface eglGetCurrentSurface(EGLint kind) {
    if (context == EGL_NO_CONTEXT)
        return EGL_NO_SURFACE;
    return kind == EGL_DRAW ? current : kind == EGL_READ ? reading : EGL_NO_SURFACE;
}
EGLBoolean eglSwapInterval(EGLDisplay d, EGLint n) {
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    return n >= 0;
}
EGLBoolean eglReleaseThread(void) {
    gles_egl_release_thread();
    current = reading = EGL_NO_SURFACE;
    context = EGL_NO_CONTEXT;
    return EGL_TRUE;
}
EGLBoolean eglCopyBuffers(EGLDisplay d, EGLSurface s, EGLNativePixmapType target) {
    (void)d; (void)s; (void)target;
    error = EGL_BAD_NATIVE_PIXMAP;
    return EGL_FALSE;
}
EGLSurface eglCreatePbufferFromClientBuffer(EGLDisplay d, EGLenum type, EGLClientBuffer buffer,
                                            EGLConfig cfg, const EGLint *attrs) {
    (void)d; (void)type; (void)buffer; (void)cfg; (void)attrs;
    error = EGL_BAD_PARAMETER;
    return EGL_NO_SURFACE;
}
EGLBoolean eglQueryContext(EGLDisplay d, EGLContext ctx, EGLint key, EGLint *value) {
    if (!d || d != display || !value) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    if (!context_of(ctx)) {
        error = EGL_BAD_CONTEXT;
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
    if (!d || d != display || !surface_of(handle) || value < 0) {
        error = EGL_BAD_SURFACE;
        return EGL_FALSE;
    }
    (void)key;
    return EGL_TRUE;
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
    struct surface *s = current;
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
#define FAJITA_EGL_VALID_CONTEXT(ctx) context_of(ctx)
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
    if (!d || d != display) {
        error = EGL_BAD_DISPLAY;
        return EGL_FALSE;
    }
    struct surface *s = surface_of(handle);
    if (!s || !s->window || !s->id || (!s->attached && (s->gc || !attach(s)))) {
        error = EGL_BAD_SURFACE;
        return EGL_FALSE;
    }
    long dx;
    unsigned stamp;
    /* The reply transfers ownership of the worker's completed pixels.
     * XSync below finishes the read before the next swap may write. */
    gles_swap_surface(s->token, &dx, &stamp);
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
    (void)d; (void)s; (void)b;
    error = EGL_BAD_MATCH;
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
