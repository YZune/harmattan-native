// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_TRANSFER_H
#define FAJITA_GLES_TRANSFER_H
#include <stdbool.h>
#include <stdint.h>
#include "gles_wire.h"

/* Private ARM32 interface. Rust borrows the packet or the completed
 * reply only until the call returns. No pointer crosses the wire. */
struct fgl_record { uint32_t offset, end; };
struct fgl_rows { uint32_t row, stride; int32_t bytes; };
struct fgl_reply { uint32_t status, bytes; int32_t size; uint32_t type; };
enum { FGL_EXACT, FGL_WORDS, FGL_ACTIVE, FGL_LOG, FGL_STRING, FGL_OPTIONAL_WORD };
enum { FGL_INVALID, FGL_SKIPPED, FGL_COMPLETE };
_Static_assert(sizeof(struct fgl_record) == 8 && sizeof(struct fgl_rows) == 12 &&
               sizeof(struct fgl_reply) == 16 && GL_BYTES == 854 * 480 * 4 &&
               GL_VECTOR == 65536 && GL_BATCH == 8388608 && sizeof(struct gl_packet) == 48,
               "ARM32 transfer layout");

/* A zero end rejects the request. A zero offset starts a fresh batch. */
struct fgl_record fgl_record(uint32_t used, uint32_t bytes);
int32_t fgl_payload(uint32_t count, uint32_t words, uint32_t tail);
uint32_t fgl_string_bytes(const char *src, uint32_t limit);
uint32_t fgl_shader_source(uint32_t count, const char *const *strings, const int *lengths, char *out);
/* max is in words for FGL_WORDS, bytes otherwise. FGL_ACTIVE returns
 * the length of the name without the header or the final NUL. */
struct fgl_reply fgl_reply(uint32_t mode, uint32_t max, uint32_t failure,
                           uint32_t length, const unsigned char *data);
bool fgl_alignment(uint32_t value);
struct fgl_rows fgl_rows(uint32_t width, uint32_t height, uint32_t format,
                         uint32_t type, uint32_t alignment);
void fgl_copy_pixels(void *dst, const void *src, struct fgl_rows);
bool fgl_texture(uint32_t *dst, const uint32_t *src, uint32_t width, uint32_t height, bool opaque);
#endif
