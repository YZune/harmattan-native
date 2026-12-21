// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_EGL_OBJECTS_H
#define FAJITA_EGL_OBJECTS_H
#include <stdbool.h>
#include <stdint.h>

/* Private ARMv7 ABI of egl/lib.rs. Static zero initialization creates a
 * closed display. The GL mutex covers every call. Callbacks may use the
 * worker channel and TLS, never re-enter this store or retain output pointers.
 * Apply the returned release masks after Rust returns, before unlocking. */
enum { FEGL_SLOTS = 16, FEGL_UNITS = 32 };
struct fegl_display { uint32_t words[2 + FEGL_SLOTS * (10 + 2 * FEGL_UNITS)]; };
struct fegl_driver {
    int (*create_context)(unsigned, unsigned *, unsigned *, unsigned *);
    int (*destroy_context)(unsigned, bool, unsigned *);
    int (*create_surface)(unsigned, unsigned, unsigned, unsigned *, unsigned *);
    int (*destroy_surface)(unsigned, unsigned *);
    int (*make_current)(unsigned, unsigned, unsigned, unsigned *);
};
struct fegl_binding { uint32_t context, draw, read; };
struct fegl_changes { uint32_t error, surfaces, contexts, finish; };
bool fegl_initialized(const struct fegl_display *);
bool fegl_closing(const struct fegl_display *);
void fegl_initialize(struct fegl_display *);
struct fegl_changes fegl_terminate(struct fegl_display *, const struct fegl_driver *);
uint32_t fegl_create_context(struct fegl_display *, const struct fegl_driver *, uint32_t share,
                             uint32_t *error);
uint32_t fegl_context_token(const struct fegl_display *, uint32_t handle);
bool fegl_has_surface_slot(const struct fegl_display *);
uint32_t fegl_create_surface(struct fegl_display *, const struct fegl_driver *, uint32_t width,
                             uint32_t height, bool window, uint32_t *index, uint32_t *error);
uint32_t fegl_surface_token(const struct fegl_display *, uint32_t handle, bool current, uint32_t *index);
struct fegl_changes fegl_destroy(struct fegl_display *, const struct fegl_driver *, uint32_t, bool context);
struct fegl_changes fegl_bind(struct fegl_display *, const struct fegl_driver *, uint32_t previous,
                              struct fegl_binding next);
struct fegl_binding fegl_binding(const struct fegl_display *, uint32_t current);
struct fegl_changes fegl_drain(struct fegl_display *, const struct fegl_driver *);

/* A deleted name can still have peers bound to the old texture instance. */
struct fegl_texture { uint32_t group, name, orphan; };
void fegl_select(struct fegl_display *, uint32_t current, uint32_t unit);
uint32_t fegl_unit(const struct fegl_display *, uint32_t current);
struct fegl_texture fegl_texture(const struct fegl_display *, uint32_t current);
struct fegl_texture fegl_bind_texture(struct fegl_display *, uint32_t current, uint32_t name);
struct fegl_texture fegl_delete_texture(struct fegl_display *, uint32_t current, uint32_t name);
uint32_t fegl_bound_unit(const struct fegl_display *, uint32_t current, struct fegl_texture);
bool fegl_retained(const struct fegl_display *, struct fegl_texture);

/* The Xlib free hook and GL thread also serialize image lifetime with
 * XLockDisplay. A deferred window free follows the last surviving import. */
enum { FEGL_KEEP, FEGL_DROP, FEGL_FREE_PIXMAP };
struct fegl_image { uint32_t handle, siblings, deferred; };
uint32_t fegl_image_publish(struct fegl_image *, uint32_t *next);
bool fegl_image_retain(struct fegl_image *);
void fegl_image_defer(struct fegl_image *);
uint32_t fegl_image_release(struct fegl_image *, bool handle);

_Static_assert(sizeof(unsigned) == 4 && _Alignof(struct fegl_display) == 4 &&
               sizeof(struct fegl_display) == 4744 && sizeof(struct fegl_binding) == 12 &&
               sizeof(struct fegl_changes) == 16 && sizeof(struct fegl_texture) == 12 &&
               sizeof(struct fegl_image) == 12, "ARM32 EGL ownership ABI");
#endif
