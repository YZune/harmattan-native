// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_PROTOCOL_H
#define FAJITA_GLES_PROTOCOL_H
#include <stdbool.h>
#include "gles_wire.h"

/* Worker-private ABI. C copies one header from the channel before validation.
 * Remaining includes the header. A zero step rejects the stream. Otherwise
 * length is the initial reply size and error is a recoverable API status. */
struct gles_record { uint32_t step, length, error; };
struct gles_reply { uint32_t result, length, failure; };
struct gles_record gles_decode(const struct gl_packet *, uint32_t remaining, const uint8_t *data);
bool gles_finish_reply(struct gles_reply *, const struct gl_packet *, int32_t count);

/* Zeroed at context creation. Only Rust mutates the queue. The synchronous
 * reader only polls the native driver and must not re-enter this context. */
struct gles_errors { uint32_t saved[8], count, synthetic; };
typedef uint32_t (*read_error_fn)(void);
void gles_save_errors(struct gles_errors *, read_error_fn);
void gles_defer_error(struct gles_errors *, uint32_t error);
uint32_t gles_next_error(struct gles_errors *, read_error_fn);
struct gles_reply gles_failure(struct gles_errors *, uint32_t op, uint32_t error);

_Static_assert(sizeof(struct gl_packet) == 48 && _Alignof(struct gl_packet) == 4 &&
               GL_BATCH == 8 * 1024 * 1024 && GL_BYTES == 854 * 480 * 4 && GL_VECTOR == 65536,
               "Rust GLES wire limits");
_Static_assert(sizeof(struct gles_record) == 12 && sizeof(struct gles_reply) == 12 &&
               sizeof(struct gles_errors) == 40 && _Alignof(struct gles_errors) == 4,
               "Rust GLES worker ABI");
#endif
