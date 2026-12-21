// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_OBJECTS_H
#define FAJITA_GLES_OBJECTS_H
#include <stdbool.h>
#include <stdint.h>

/* Private ABI between gles-worker.c and gles/lib.rs. The worker owns one
 * non-null store on its dispatch thread. Calls are synchronous, non-reentrant
 * and never expose a pointer to an entry. Mesa callbacks must not re-enter
 * the store. GL operations use the corresponding context. EGL image
 * creation names its source explicitly and release needs only the display. */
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
/* Mesa owns the opaque native image. Only its token crosses the wire.
 * A failed create returns a null pointer and the vendor EGL status.
 * Release all images before freeing the store, even after disconnection. */
struct created_image { void *native; uint32_t error; };
typedef struct created_image (*create_image_fn)(uint32_t context, uint32_t real,
                                                 uint32_t level, uint32_t preserve);
typedef bool (*release_image_fn)(void *);
struct mapped_object gles_image_create(struct gles_store *, uint32_t context, uint32_t texture,
                                       uint32_t level, uint32_t preserve, create_image_fn);
void *gles_image(const struct gles_store *, uint32_t token);
bool gles_image_destroy(struct gles_store *, uint32_t token, release_image_fn);
bool gles_image_release_all(struct gles_store *, release_image_fn);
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
/* Worker-side transfers use the current context's pixel alignment. The
 * payload is the inline packet length. ReadPixels returns the reply size.
 * A negative result rejects the packet before passing a pointer to Mesa. */
enum { PIXEL_IMAGE, PIXEL_SUB_IMAGE, PIXEL_READ };
struct pixel_rect { uint32_t width, height, format, type; };
bool gles_pixel_store(struct gles_store *, uint32_t context, uint32_t name, uint32_t value);
int32_t gles_pixel_bytes(const struct gles_store *, uint32_t context, uint32_t op,
                         struct pixel_rect, uint32_t payload);
/* The upload callback may only read the RGBA pixels during this call. */
typedef void (*upload_rgba_fn)(uint32_t width, const uint8_t *pixels);
uint32_t gles_pvrtc_upload(uint32_t width, uint32_t bytes, bool rgba,
                           const uint8_t *data, upload_rgba_fn);
/* Active writes at most capacity bytes, resolve borrows a terminated name.
 * Neither callback may retain the buffer. Return one element's word count,
 * zero for an unknown location, or a distinct failure below. */
enum { UNIFORM_INVALID = -1, UNIFORM_NO_MEMORY = -2 };
struct active_uniform { int32_t length, size; uint32_t kind; };
typedef struct active_uniform (*active_uniform_fn)(uint32_t, uint32_t, uint32_t, char *);
typedef int32_t (*resolve_uniform_fn)(uint32_t, const char *);
int32_t gles_uniform_words(uint32_t program, int32_t location, int32_t count, int32_t max_length,
                           active_uniform_fn, resolve_uniform_fn, bool fail_candidate);
/* The worker passes copied packet fields, never an ARM32 pointer. For client
 * arrays Mesa reads data only until the next update to that attribute or
 * context destruction. Never retain pointers into the channel. */
struct vertex_format { uint32_t size, type, normalized, stride; };
struct vertex_input {
    uint32_t index;
    struct vertex_format format;
    uint32_t mode, offset;
};
struct vertex_binding { const uint32_t *data; uint32_t buffer, error; };
struct element_input { uint32_t count, type, offset, expected; };
enum { DRAW_INVALID, DRAW_DIRECT, DRAW_INDEXED_BUFFER, DRAW_NO_MEMORY, DRAW_OUT_OF_RANGE };
bool gles_enable_array(struct gles_store *, uint32_t context, uint32_t index, bool enabled);
struct vertex_format gles_vertex_format(const struct gles_store *, uint32_t context, uint32_t index);
struct vertex_binding gles_vertex_pointer(struct gles_store *, uint32_t context, struct vertex_input,
                                          uint32_t bytes, const uint8_t *data, bool fail);
uint32_t gles_draw_arrays(const struct gles_store *, uint32_t context, uint32_t first, uint32_t count);
uint32_t gles_draw_elements(const struct gles_store *, uint32_t context, struct element_input,
                            uint32_t bytes, const uint8_t *data);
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
