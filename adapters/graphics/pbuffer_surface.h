// SPDX-License-Identifier: GPL-2.0-or-later
/* The native Mesa target for an X window, independent of guest EGL pbuffers. */
enum { NATIVE_SURFACE_TYPE = EGL_PBUFFER_BIT };

static int native_display(void) {
    dpy = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL);
    return 0;
}

static EGLConfig native_config(EGLConfig *configs, EGLint n) {
    return n > 0 ? configs[0] : NULL;
}

static EGLSurface pbuffer_attach(void *backing, bool boot) {
    (void)backing;
    (void)boot;
    const EGLint size[] = {EGL_WIDTH, GL_WIDTH, EGL_HEIGHT, GL_HEIGHT, EGL_NONE};
    return eglCreatePbufferSurface(dpy, config, size);
}

static const struct surface_ops native_ops = {
    .attach = pbuffer_attach, .error = native_error, .destroy = native_destroy,
};

static int native_read(const struct w_window *window, struct screen_offer *offer) {
    (void)window;
    (void)offer;
    static uint32_t rgba[GL_WIDTH * GL_HEIGHT];
    glReadPixels(0, 0, GL_WIDTH, GL_HEIGHT, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    if (glGetError() != GL_NO_ERROR)
        return 0;
    gles_readback((uint32_t *)swap_pixels, rgba);
    return 1;
}
