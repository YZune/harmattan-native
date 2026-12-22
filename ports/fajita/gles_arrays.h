// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_ARRAYS_H
#define FAJITA_GLES_ARRAYS_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "gles_wire.h"

/* Private ARMv7 interface. One store per adapter, serialized by GL_GUARD.
 * Callbacks may record and submit packets but cannot re-enter the store.
 * Only the application owns client pointer storage, through the draw.
 * No callback retains a packet, shadow or other Rust-owned pointer. */
struct fgl_client;
struct fgl_format { uint32_t size, type, normalized, stride; };
struct fgl_vertex { uint32_t arg[7], bytes; const void *data; };
struct fgl_draw { uint32_t required, bytes, offset; };
_Static_assert(sizeof(struct fgl_format) == 16 && sizeof(struct fgl_draw) == 12 &&
               offsetof(struct fgl_vertex, data) == 32 && sizeof(struct gl_packet) == 48 &&
               GL_CONTEXTS == 32 && GL_ATTRS == 16 && GL_VECTOR == 65536 &&
               GL_BATCH == 8 * 1024 * 1024 &&
               GL_ATTRIB_DATA == 0 && GL_ATTRIB_VBO == 1 && GL_ATTRIB_CLIENT_META == 2,
               "ARM32 GLES client layout");

struct fgl_client *fgl_new(void);
void fgl_free(struct fgl_client *);
bool fgl_attach(struct fgl_client *, unsigned token, unsigned group);
void fgl_detach(struct fgl_client *, unsigned token, bool last);
bool fgl_has_context(const struct fgl_client *, unsigned token);
void fgl_pixel_store(struct fgl_client *, unsigned token, unsigned name, unsigned value);
unsigned fgl_pixel_alignment(const struct fgl_client *, unsigned token, unsigned name);

/* A miss submits the original bounded name. Zero bytes reports an invalid
 * name to the existing packet writer. Only nonnegative replies are cached. */
typedef int (*fgl_query)(unsigned op, unsigned program, const char *name, unsigned bytes);
int fgl_location(struct fgl_client *, unsigned token, unsigned op, unsigned program,
                 const char *name, fgl_query);
void fgl_forget_locations(struct fgl_client *, unsigned token, unsigned program);
void fgl_stats(const struct fgl_client *, unsigned *objects, unsigned *bytes);

/* False reports local OOM. A worker error is already queued. A non-null
 * destination requests a synchronous upload, including size zero. */
typedef bool (*fgl_issue_bind)(unsigned target, unsigned name, bool sync);
typedef bool (*fgl_issue_data)(unsigned target, unsigned size, const void *data, unsigned usage,
                               unsigned char *destination);
bool fgl_bind(struct fgl_client *, unsigned token, unsigned target, unsigned name, bool fail, fgl_issue_bind);
bool fgl_data(struct fgl_client *, unsigned token, unsigned target, unsigned size, const void *data,
              unsigned usage, bool fail, fgl_issue_data);
void fgl_delete(struct fgl_client *, unsigned token, unsigned name);
void fgl_sub_data(struct fgl_client *, unsigned token, unsigned target, unsigned offset,
                  unsigned size, const void *payload);

typedef void (*fgl_emit)(const struct fgl_vertex *, unsigned required);
bool fgl_enable(struct fgl_client *, unsigned token, unsigned index, bool enabled);
bool fgl_pointer(struct fgl_client *, unsigned token, unsigned index, struct fgl_format,
                 const void *address, fgl_emit);
const void *fgl_get_pointer(const struct fgl_client *, unsigned token, unsigned index);
bool fgl_vertices(const struct fgl_client *, unsigned token, unsigned required, fgl_emit);
/* The entry points skip empty draws. Zero required means an invalid request. */
unsigned fgl_arrays(unsigned first, unsigned count);
struct fgl_draw fgl_elements(const struct fgl_client *, unsigned token, unsigned count,
                             unsigned type, const void *indices);
#endif
