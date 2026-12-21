// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef FAJITA_GLES_TRANSPORT_H
#define FAJITA_GLES_TRANSPORT_H
#include <stddef.h>
#include <stdbool.h>
#include "gles_wire.h"

/* Private client ABI. C zero-initializes the store and reads the mapping,
 * segment and diagnostic byte count under the GL mutex. Only Rust mutates it. */
struct fgl_targets { uint32_t context, draw, read; };
struct fgl_batch { uintptr_t owner; uint32_t used; struct fgl_targets targets; };
struct fgl_transport {
    struct gl_channel *mapping;
    int32_t socket, segment;
    struct fgl_batch batch;
};
struct fgl_io {
    int (*socket)(void); /* NULL borrows the compositor's fd 0. */
    int (*acquire)(int);
    struct gl_channel *(*map)(int, size_t);
    int (*close)(int);
    void (*unmap)(struct gl_channel *, size_t);
    uint32_t (*exchange)(int, uint32_t);
};
_Static_assert(sizeof(struct fgl_transport) == 2 * sizeof(uintptr_t) + 24 &&
               offsetof(struct gl_channel, context) == 8 &&
               offsetof(struct gl_channel, reply) == 24 &&
               sizeof(struct gl_channel) == 24 + GL_BYTES + GL_BATCH,
               "GLES transport layout");

bool fgl_open(struct fgl_transport *, const struct fgl_io *);
int32_t fgl_start(struct fgl_transport *, const struct fgl_io *, uint32_t);
void fgl_close(struct fgl_transport *, const struct fgl_io *);
/* Return the byte offset, -1 for an invalid request, -2 on disconnect.
 * A failed exchange is terminal. Never send the pending bytes again. */
int32_t fgl_reserve(struct fgl_transport *, const struct fgl_io *, uintptr_t owner,
                    struct fgl_targets, uint32_t bytes);
bool fgl_submit(struct fgl_transport *, const struct fgl_io *, uintptr_t owner, uint32_t *result);
#endif
