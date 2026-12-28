// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the C header and the no_std Rust decoder with ARM32 wire records. */
#include <assert.h>
#include "gles_ops.h"
#include "../../../adapters/graphics/gles_protocol.h"
#include "../../../adapters/graphics/screen_wire.h"
#include "gles_layout.h"

static uint8_t data[GL_BATCH];

static void framing(void) {
    struct gl_packet p = {.op = OP_BufferSubData};
    for (unsigned n = 0; n <= GL_BATCH; n++) {
        p.arg[2] = p.bytes = n;
        unsigned expected = gl_record_size(n);
        struct gles_record r = gles_decode(&p, GL_BATCH, data);
        assert(r.step == expected && !r.error && !r.length);
        if (expected)
            assert(!gles_decode(&p, expected - 1, data).step);
    }
    p = (struct gl_packet){.op = OP_ShaderSource, .bytes = 3};
    memcpy(data, "ab\0!", 4);
    assert(gles_decode(&p, 52, data).step == 52);
    assert(!gles_decode(&p, 52, NULL).step);
    data[2] = 'x';
    assert(!gles_decode(&p, 52, data).step);
    assert(!gles_decode(&p, 51, data).step);
    p = (struct gl_packet){.op = OP_GetVertexAttribPointerv};
    assert(!gles_decode(&p, 48, NULL).step);
}

static void queries(void) {
    struct gl_packet p = {.op = OP_GetActiveUniform, .arg = {3, 0, 4}};
    struct gles_record r = gles_decode(&p, 48, NULL);
    assert(r.step == 48 && !r.length && !r.error);
    struct gles_reply reply = {0};
    assert(!gles_finish_reply(&reply, &p, -1) && !reply.length);
    assert(!gles_finish_reply(&reply, &p, 4) && !reply.length);
    assert(gles_finish_reply(&reply, &p, 3) && reply.length == 12 + 3 + 1);
    p.op = OP_GetAttachedShaders;
    p.arg[1] = 2;
    assert(gles_finish_reply(&reply, &p, 2) && reply.length == 8);
    assert(!gles_finish_reply(&reply, &p, 3) && reply.length == 8);
    p.op = OP_GetShaderInfoLog;
    assert(gles_finish_reply(&reply, &p, 1) && reply.length == 1);
    p.op = OP_GetFramebufferAttachmentParameteriv;
    assert(gles_finish_reply(&reply, &p, 0) && !reply.length);
    assert(gles_finish_reply(&reply, &p, 1) && reply.length == 4);
    p.op = OP_GetString;
    assert(gles_finish_reply(&reply, &p, 1) && reply.length == 2);
    p.op = OP_Swap;
    p.arg[1] = SWAP_OFFER;
    assert(gles_decode(&p, 48, NULL).length == sizeof(struct screen_offer));
    p.arg[1] = SWAP_RECOVER;
    assert(gles_decode(&p, 48, NULL).length == GL_BYTES);
    p.arg[1] = SWAP_COPY;
    assert(gles_decode(&p, 48, NULL).length == GL_BYTES);
    p.op = OP_ProbeStats;
    const uint32_t lengths[] = {12, 4, 24};
    for (unsigned i = 0; i < 3; ++i) {
        p.arg[0] = i;
        assert(gles_decode(&p, 48, NULL).length == lengths[i]);
    }
}

static unsigned polls;
static uint32_t native_error(void) {
    static const uint32_t stream[] = {0x500, 0x501, 0, 0x502, 0, 0, 0};
    assert(polls < sizeof stream / sizeof *stream);
    return stream[polls++];
}

static void errors(void) {
    struct gles_errors ctx = {0};
    gles_save_errors(&ctx, native_error);
    assert(polls == 3);
    struct gles_reply failed = gles_failure(&ctx, OP_GetAttribLocation, 0x505);
    assert(failed.result == UINT32_MAX && !failed.length && failed.failure == 0x505);
    gles_defer_error(&ctx, 0x501);
    assert(gles_next_error(&ctx, native_error) == 0x500);
    assert(gles_next_error(&ctx, native_error) == 0x501 && polls == 3);
    assert(gles_next_error(&ctx, native_error) == 0x502);
    assert(gles_next_error(&ctx, native_error) == 0x505);
    assert(!gles_next_error(&ctx, native_error));
    failed = gles_failure(NULL, OP_CreateSurface, 0x3003);
    assert(!failed.result && !failed.length && failed.failure == 0x3003);
    assert(!gles_next_error(NULL, native_error) && polls == 7);
}

int main(void) {
    framing();
    queries();
    errors();
    return 0;
}
