// SPDX-License-Identifier: GPL-2.0-or-later
/* Linear ARGB8888 window. The render descriptor is supplied by the launcher. */
#include <gbm.h>
#include <linux/dma-buf.h>
#include <sys/ioctl.h>
#include <arm_neon.h>

static struct gbm_device *gbm_device;
enum { NATIVE_SURFACE_TYPE = EGL_WINDOW_BIT };

static int native_display(void) {
    int fd = channel_fd("FAJITA_RENDER_FD");
    if (fd < 0)
        return 1;
    gbm_device = gbm_create_device(fd);
    if (!gbm_device)
        return 2;
    dpy = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, gbm_device, NULL);
    return 0;
}

static EGLConfig native_config(EGLConfig *configs, EGLint n) {
    for (int i = 0; i < n; ++i) {
        EGLint format;
        if (eglGetConfigAttrib(dpy, configs[i], EGL_NATIVE_VISUAL_ID, &format) &&
            format == GBM_FORMAT_ARGB8888)
            return configs[i];
    }
    return NULL;
}

static void *gbm_allocate(bool boot) {
    if (!gbm_device || (!boot && fault_point("window-gbm")))
        return NULL;
    return gbm_surface_create(gbm_device, GL_WIDTH, GL_HEIGHT,
                              GBM_FORMAT_ARGB8888, GBM_BO_USE_RENDERING | GBM_BO_USE_LINEAR);
}

static EGLSurface gbm_attach(void *backing, bool boot) {
    return !boot && fault_point("window-egl") ? EGL_NO_SURFACE :
        eglCreatePlatformWindowSurface(dpy, config, backing, NULL);
}

static void gbm_release(void *backing) {
    gbm_surface_destroy(backing);
}

static void copy_row(unsigned char *restrict dst, const unsigned char *restrict src) {
    unsigned x = 0;
    for (; x + 192 <= GL_WIDTH * 4; x += 192) {
        uint8x16x4_t a = vld1q_u8_x4(src + x);
        uint8x16x4_t b = vld1q_u8_x4(src + x + 64);
        uint8x16x4_t c = vld1q_u8_x4(src + x + 128);
        vst1q_u8_x4(dst + x, a);
        vst1q_u8_x4(dst + x + 64, b);
        vst1q_u8_x4(dst + x + 128, c);
    }
    memcpy(dst + x, src + x, GL_WIDTH * 4 - x);
}

#include "frame_map.h"
#ifdef SHARED_SCREEN
/* The port provides its Xorg hand-off bindings only for shared builds. */
#include "screen_gbm.h"

static void gbm_retire(void *backing) {
    destroy_front(backing);
}
#endif

static const struct surface_ops native_ops = {
    .allocate = gbm_allocate, .attach = gbm_attach, .error = native_error,
    .destroy = native_destroy, .release = gbm_release,
#ifdef SHARED_SCREEN
    .retire = gbm_retire,
#endif
};

static int native_read(const struct w_window *window, struct screen_offer *offer) {
    struct gbm_surface *gbm = window->backing;
    struct gbm_bo *bo = gbm_surface_lock_front_buffer(gbm);
    if (!bo)
        return 0;
    unsigned pitch = gbm_bo_get_stride(bo);
    int ok = 0;
    int planes = gbm_bo_get_plane_count(bo);
    if (gles_linear_frame(gbm_bo_get_width(bo), gbm_bo_get_height(bo),
                          gbm_bo_get_format(bo) == GBM_FORMAT_ARGB8888, planes,
                          planes == 1 ? gbm_bo_get_offset(bo, 0) : 0)) {
#ifdef SHARED_SCREEN
        if (offer && publish_front(gbm, bo, pitch, offer))
            return 1;
#else
        (void)offer;
#endif
        ok = read_frame(bo, pitch, swap_pixels);
    }
    gbm_surface_release_buffer(gbm, bo);
    return ok;
}
