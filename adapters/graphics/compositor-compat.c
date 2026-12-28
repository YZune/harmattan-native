/* SPDX-License-Identifier: GPL-2.0-or-later
 * Process-local fixes for the pinned PR1.3 renderer. Matrix handling adapted
 * from Harmattan QEMU's compositor-matrices-guest.c, with a portrait target. */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <GLES2/gl2.h>
#include <stdio.h>
#include <stdlib.h>
#include <dlfcn.h>
#include <string.h>
#include <unistd.h>
#include "gles_wire.h"

__attribute__((constructor)) static void local_only(void) {
    unsetenv("LD_PRELOAD");
    unsetenv("LD_LIBRARY_PATH");
}

static void *next(const char *name) {
    void *p = dlsym(RTLD_NEXT, name);
    if (!p)
        _exit(74);
    return p;
}

/* PR1.3 uses exactly the same zero-sized RGBA upload for a temporary
 * unbind and for final texture pool cleanup. Identify only the former
 * to the EGL driver. Like the binding table, this belongs to the single
 * compositor GL thread. Always run the original method, including its bind. */
static unsigned unbinding;
int unbinding_pixmap(void) { return unbinding != 0; }

void _ZN18MTextureFromPixmap6unbindEv(void *self) {
    void (*original)(void *) = next("_ZN18MTextureFromPixmap6unbindEv");
    ++unbinding;
    original(self);
    --unbinding;
}

/* PR1.3 redirects the fullscreen client before expanding the two overlay
 * shapes. A software X server exposes the backing desktop in between.
 * Bracket just the return from direct rendering. The native manager still
 * owns the overlay, redirection, input shape and the whole Swipe animation. */
extern void egl_handoff(int);

void _ZN24MCompositeManagerPrivate17showOverlayWindowEb(void *manager, _Bool show) {
    static void (*original)(void *, _Bool);
    static int hidden;
    if (!original)
        original = next("_ZN24MCompositeManagerPrivate17showOverlayWindowEb");
    if (show && hidden)
        egl_handoff(1);
    original(manager, show);
    hidden = !show;
    if (!show)
        egl_handoff(0); /* Cancelled before the first swap. */
}

/* The world-matrix cache in this release is shared by multiple programs.
 * Invalidate it at a program boundary so the stock setter can upload the
 * actual transform even when it matches the preceding program. */
_Bool _ZN16QGLShaderProgram4bindEv(void *self) {
    static _Bool (*bind_shader)(void *);
    static unsigned char *init;
    if (!bind_shader) {
        bind_shader = next("_ZN16QGLShaderProgram4bindEv");
        init = next("_ZZN14MShaderProgram14setWorldMatrixEPA4_fE4init");
    }
    _Bool ok = bind_shader(self);
    if (ok)
        *init = 1;
    return ok;
}

/* Swipe supplies custom fragment shaders. Their vertex shader needs the
 * same pixel-space projection as MTexturePixmapPrivate::initVertices. */
GLuint _ZN21MTexturePixmapPrivate18installPixelShaderERK10QByteArray(const void *code) {
    GLuint (*install)(const void *) = next("_ZN21MTexturePixmapPrivate18installPixelShaderERK10QByteArray");
    GLuint program = install(code);
    if (program) {
        GLint old = 0, viewport[4] = {0};
        glGetIntegerv(GL_CURRENT_PROGRAM, &old);
        glGetIntegerv(GL_VIEWPORT, viewport);
        GLint location = glGetUniformLocation(program, "matProj");
        fprintf(stderr, "EGL projection=%dx%d location=%d\n", viewport[2], viewport[3], location);
        if (location >= 0) {
            const float projection[] = {
                2.f / GL_WIDTH, 0, 0, 0, 0, -2.f / GL_HEIGHT, 0, 0,
                0, 0, -1, 0, -1, 1, 0, 1
            };
            glUseProgram(program);
            glUniformMatrix4fv(location, 1, 0, projection);
            glUseProgram(old);
        }
    }
    return program;
}

#ifdef MOTION_CHECK
extern unsigned egl_last_swap(void);

/* Observe the stock splash constructor and actual app match independently
 * of invoker and the M booster. Leave every argument and result unchanged. */
void *_ZN13MSplashScreenC1EjRK7QStringS2_j(void *self, unsigned pid, const void *portrait,
                                           const void *landscape, unsigned pixmap) {
    void *(*original)(void *, unsigned, const void *, const void *, unsigned) =
        next("_ZN13MSplashScreenC1EjRK7QStringS2_j");
    void *result = original(self, pid, portrait, landscape, pixmap);
    unsigned long (*window_pixmap)(const void *) = next("_ZNK13MSplashScreen12windowPixmapEv");
    Display *(*display)(void) = next("_ZN8QX11Info7displayEv");
    Pixmap source = window_pixmap(self);
    Window root;
    int x, y;
    unsigned width = 0, height = 0, border, depth;
    if (source && !XGetGeometry(display(), source, &root, &x, &y, &width, &height, &border, &depth))
        width = height = 0;
    fprintf(stderr, "EGL splash=%u source=%ux%u swap=%u\n", pid, width, height, egl_last_swap());
    return result;
}

_Bool _ZNK13MSplashScreen7matchesEP20MWindowPropertyCache(void *self, void *properties) {
    _Bool (*original)(void *, void *) = next("_ZNK13MSplashScreen7matchesEP20MWindowPropertyCache");
    _Bool matched = original(self, properties);
    fprintf(stderr, "EGL splash_match=%d swap=%u\n", (int)matched, egl_last_swap());
    return matched;
}

/* On first damage the original crossFadeTo ends a running Swipe group
 * at its duration, then fades in the application. Record the exact last
 * swap before that call, never touch the group or its current time. */
void _ZN25MCompositeWindowAnimation11crossFadeToEP16MCompositeWindow(void *self, void *app) {
    void (*original)(void *, void *) = next("_ZN25MCompositeWindowAnimation11crossFadeToEP16MCompositeWindow");
    unsigned long (*window)(const void *) = next("_ZNK16MCompositeWindow6windowEv");
    void *(*group)(const void *) = next("_ZNK25MCompositeWindowAnimation14animationGroupEv");
    int (*state)(const void *) = next("_ZNK18QAbstractAnimation5stateEv");
    fprintf(stderr, "EGL splash_fade=%lu state=%d swap=%u\n", window(app), state(group(self)), egl_last_swap());
    original(self, app);
}
#endif
