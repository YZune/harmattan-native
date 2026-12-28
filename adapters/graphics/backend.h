// SPDX-License-Identifier: GPL-2.0-or-later
/* Synchronous ABI with backend.rs. Keep Mesa and GBM handles opaque to Rust. */
#include "screen_wire.h"

struct w_window {
    EGLSurface egl;
    void *backing;
};
struct surface_ops {
    void *(*allocate)(bool);
    EGLSurface (*attach)(void *, bool);
    uint32_t (*error)(void);
    void (*retire)(void *);
    void (*destroy)(EGLSurface);
    void (*release)(void *);
};
struct startup_ops {
    bool (*bind)(EGLSurface, EGLContext);
    int (*check)(const struct w_window *);
    void (*destroy)(EGLContext);
};
int gles_start_window(struct w_window *, const struct surface_ops *, const struct startup_ops *, EGLContext);
_Static_assert(sizeof(struct startup_ops) == 3 * sizeof(void *) &&
               sizeof(struct w_window) == 2 * sizeof(void *) &&
               sizeof(struct surface_ops) == 6 * sizeof(void *), "Rust surface ABI");
_Static_assert(GL_WIDTH == 854 && GL_HEIGHT == 480, "Rust worker page size");
uint32_t gles_open_window(struct w_window *, const struct surface_ops *, bool);
void gles_close_window(struct w_window *, const struct surface_ops *);
bool gles_linear_frame(uint32_t, uint32_t, bool, int32_t, uint32_t);
void gles_readback(uint32_t *, const uint32_t *);

static void native_destroy(EGLSurface egl) {
    eglDestroySurface(dpy, egl);
}

#if defined(GLES_GBM) == defined(GLES_PBUFFER) || !defined(GLES_RENDERER)
#error Select exactly one native surface and its expected renderer
#elif defined(GLES_GBM)
#include "gbm_surface.h"
#elif defined(SHARED_SCREEN)
#error A pbuffer cannot export DMA-BUFs
#else
#include "pbuffer_surface.h"
#endif

#ifdef SHARED_SCREEN
enum { NATIVE_SHARED = 1 };

static inline void native_connect(bool app) {
    if (!app)
        publish_fd = screen_endpoint(SCREEN_RENDER_FD);
}

static inline int native_collect(const struct w_window *recover) {
    return collect_front(recover ? recover->backing : NULL);
}
#else
enum { NATIVE_SHARED = 0 };
static inline void native_connect(bool app) { (void)app; }
static inline int native_collect(const struct w_window *recover) { return !recover; }
#endif

static int native_present(const struct w_window *window, EGLint *out_error, struct screen_offer *offer) {
    /* Collect the previous receipt after glFinish, inside the swap timer. */
    if (!native_collect(NULL))
        return 0;
    if (!eglSwapBuffers(dpy, window->egl)) {
        if (out_error)
            *out_error = eglGetError();
        return 0;
    }
    return native_read(window, offer);
}
