/* Client side EGL lifecycle helpers implemented in gles-client.c. */
#ifndef FAJITA_EGL_CLIENT_H
#define FAJITA_EGL_CLIENT_H
int gles_egl_create_context(unsigned share, unsigned *context, unsigned *group);
void gles_egl_destroy_context(unsigned context);
int gles_egl_create_surface(unsigned width, unsigned height, unsigned window, unsigned *surface);
void gles_egl_destroy_surface(unsigned surface);
int gles_egl_make_current(unsigned context, unsigned draw, unsigned read);
void gles_egl_release_thread(void);
void gles_egl_terminate(int close_channel);
void gles_swap_surface(unsigned surface, long *dx, unsigned *stamp);
#endif
