// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_OBJECTS_H
#define FAJITA_GLES_OBJECTS_H
#include <stdbool.h>
#include <stdint.h>

/* Private ABI between gles-worker.c and gles/lib.rs. The worker owns one
 * non-null store on its dispatch thread. Calls are synchronous, non-reentrant
 * and never expose a pointer to an entry. Mesa callbacks must not re-enter
 * the store. They execute only with the corresponding EGL context. */
struct gles_store;
enum { OBJ_TEXTURE, OBJ_RENDERBUFFER, OBJ_FRAMEBUFFER, OBJ_BUFFER };
enum { SLOT_ARRAY = 16, SLOT_ELEMENT = 17 };
typedef void (*release_buffer_fn)(uint32_t);
typedef uint32_t (*submit_buffer_fn)(uint32_t, uint32_t, const uint8_t *, uint32_t);
struct mapped_object { uint32_t real, error; };
struct bound_fbo { uint32_t name, real; };

/* A temporary FBO is local to capture. Both planes are width*height*4 bytes.
 * Capture writes both, load borrows both or neither. No pointer is retained.
 * Rust releases newly reserved names if load fails. Release skips zero names. */
struct pbuffer_target {
    uint32_t context, width, height, color, depth, fbo;
};
struct pbuffer_ops {
    bool (*fail_allocation)(bool depth);
    uint32_t (*capture)(struct pbuffer_target, bool temporary, uint8_t *color, uint8_t *depth);
    uint32_t (*load)(struct pbuffer_target, bool new_backing, bool new_fbo,
                     const uint8_t *color, const uint8_t *depth);
    void (*release)(uint32_t context, uint32_t fbo, uint32_t color, uint32_t depth);
};

struct gles_store *gles_store_new(void);
void gles_store_free(struct gles_store *);
/* Open returns the nonzero share group ID, or zero on failure.
 * Close, retire and the two native transfer callbacks return EGL status. */
uint32_t gles_context_open(struct gles_store *, uint32_t context, uint32_t share);
uint32_t gles_context_close(struct gles_store *, uint32_t context, bool terminate,
                            const struct pbuffer_ops *, release_buffer_fn);
bool gles_pbuffer_create(struct gles_store *, uint32_t surface, uint32_t width, uint32_t height);
bool gles_pbuffer_destroy(struct gles_store *, uint32_t surface, const struct pbuffer_ops *);
uint32_t gles_pbuffer_retire(struct gles_store *, uint32_t context, uint32_t surface,
                             const struct pbuffer_ops *);
/* A private FBO with zero error, or zero with the EGL failure. */
struct mapped_object gles_pbuffer_target(struct gles_store *, uint32_t context, uint32_t surface,
                                         const struct pbuffer_ops *);
bool gles_generate(struct gles_store *, uint32_t context, uint32_t kind,
                   uint32_t count, uint32_t *out);
struct mapped_object gles_bind(struct gles_store *, uint32_t context, uint32_t kind,
                               uint32_t name, uint32_t target, uint32_t unit,
                               bool fail_object, bool fail_slot);
uint32_t gles_delete(struct gles_store *, uint32_t context, uint32_t kind, uint32_t name);
struct mapped_object gles_attach(struct gles_store *, uint32_t context, uint32_t kind,
                                 uint32_t name, uint32_t slot, uint32_t target, int32_t level);
struct bound_fbo gles_current_fbo(const struct gles_store *, uint32_t context);
uint32_t gles_real(const struct gles_store *, uint32_t context, uint32_t kind, uint32_t name);
uint32_t gles_visible(const struct gles_store *, uint32_t context, uint32_t kind, uint32_t real);

uint32_t gles_bound_buffer(const struct gles_store *, uint32_t context, uint32_t slot);
uint32_t gles_bound_name(const struct gles_store *, uint32_t context, uint32_t slot);
bool gles_bind_buffer(struct gles_store *, uint32_t context, uint32_t slot, uint32_t name, uint32_t real);
uint32_t gles_delete_buffer(struct gles_store *, uint32_t context, uint32_t name);
bool gles_reap_buffers(struct gles_store *, uint32_t context, release_buffer_fn);
uint32_t gles_vertices(const struct gles_store *, uint32_t context, uint32_t offset, uint32_t count,
                       uint32_t width);
uint32_t gles_upload(struct gles_store *, uint32_t context, uint32_t slot, uint32_t target,
                     uint32_t size, const uint8_t *data, uint32_t usage, submit_buffer_fn);
void gles_sub_data(struct gles_store *, uint32_t context, uint32_t slot, uint32_t offset,
                   uint32_t size, const uint8_t *data);
#ifdef PROBE_APPGL
uint32_t gles_private_cursor(const struct gles_store *);
void gles_buffer_stats(const struct gles_store *, uint32_t out[3]);
bool gles_stats(const struct gles_store *, uint32_t context, uint32_t kind, uint32_t out[6]);
#endif
#endif
