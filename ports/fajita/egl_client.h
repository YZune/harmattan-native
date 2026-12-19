/* Client side EGL lifecycle helpers implemented in gles-client.c. */
#ifndef FAJITA_EGL_CLIENT_H
#define FAJITA_EGL_CLIENT_H
#include <stdint.h>
struct client_context;
struct gl_thread {
    int error;
    unsigned api;
    uintptr_t context, draw, read;
    unsigned context_token, draw_token, read_token;
    struct client_context *active;
    struct gl_thread *next;
    int in_list;
};
extern struct gl_thread *gles_thread_list;
int gles_connected(void);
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
void gles_thread_exit_hook(struct gl_thread *thread);
void egl_thread_exit_hook(struct gl_thread *thread);
void gles_thread_flush(struct gl_thread *thread);
int gles_egl_create_context(unsigned share, unsigned *context, unsigned *group, unsigned *failure);
int gles_egl_destroy_context(unsigned context, unsigned *failure);
int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *surface,
                            unsigned *failure);
void gles_egl_destroy_surface(unsigned surface);
int gles_egl_make_current(unsigned context, unsigned draw, unsigned read, unsigned *failure);
void gles_egl_release_thread(void);
void gles_egl_terminate(int close_channel);
int gles_swap_surface(unsigned surface, long *dx, unsigned *stamp, unsigned *failure);
#endif
