/* Client side EGL lifecycle helpers implemented in gles-client.c. */
#ifndef FAJITA_EGL_CLIENT_H
#define FAJITA_EGL_CLIENT_H
#include <stdint.h>
#include <stdbool.h>
#include "screen_wire.h"
struct gl_thread {
    int error;
    unsigned api;
    unsigned current;
    unsigned context_token, draw_token, read_token;
};
void gles_lock(void);
void gles_unlock(void);
struct gl_guard { int active; };
static inline void gles_guard_cleanup(struct gl_guard *g) {
    (void)g;
    gles_unlock();
}
#define GL_GUARD struct gl_guard _gl_guard __attribute__((cleanup(gles_guard_cleanup), unused)) = {0}; \
    gles_lock();
struct gl_thread *gles_thread_state(void);
void egl_thread_exit_hook(struct gl_thread *thread);
void gles_thread_flush(struct gl_thread *thread);
/* Callbacks of the private, per-adapter EGL driver. */
#pragma GCC visibility push(hidden)
int gles_egl_create_context(unsigned share, unsigned *context, unsigned *group, unsigned *failure);
int gles_egl_destroy_context(unsigned context, bool last_group_member, unsigned *failure);
int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *surface,
                            unsigned *failure);
int gles_egl_destroy_surface(unsigned surface, unsigned *failure);
int gles_egl_make_current(unsigned context, unsigned draw, unsigned read, unsigned *failure);
#pragma GCC visibility pop
int gles_egl_terminate(int close_channel);
int gles_swap_surface(unsigned surface, long *dx, unsigned *stamp, unsigned *failure);
#ifdef SHARED_SCREEN
#pragma GCC visibility push(hidden)
int gles_offer_surface(unsigned surface, long *dx, unsigned *stamp, unsigned *failure,
                       struct screen_offer *offer);
int gles_recover_swap(unsigned surface);
#pragma GCC visibility pop
#endif
#endif
