// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_OBJECTS_H
#define FAJITA_GLES_OBJECTS_H
#include <stdbool.h>
#include <stdint.h>

/* Private ABI between gles-worker.c and gles/lib.rs. The worker owns one
 * non-null store on its dispatch thread. Calls are synchronous, non-reentrant
 * and never expose a pointer to an entry. The two Mesa callbacks must not
 * re-enter the store and execute only with the corresponding EGL context. */
struct gles_store;
enum { OBJ_TEXTURE, OBJ_RENDERBUFFER, OBJ_FRAMEBUFFER, OBJ_BUFFER };
enum { SLOT_ARRAY = 16, SLOT_ELEMENT = 17 };
typedef void (*release_buffer_fn)(uint32_t);
typedef uint32_t (*submit_buffer_fn)(uint32_t, uint32_t, const uint8_t *, uint32_t);
struct mapped_object { uint32_t real, error; };
struct bound_fbo { uint32_t name, real; };

struct gles_store *gles_store_new(void);
void gles_store_free(struct gles_store *);
bool gles_context_open(struct gles_store *, uint32_t context, uint32_t share);
bool gles_context_close(struct gles_store *, uint32_t context, release_buffer_fn);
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
void gles_buffer_stats(const struct gles_store *, uint32_t out[3]);
bool gles_stats(const struct gles_store *, uint32_t context, uint32_t kind, uint32_t out[6]);
#endif
#endif
