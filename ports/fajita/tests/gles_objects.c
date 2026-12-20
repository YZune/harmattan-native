// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the production no_std archive from the worker side of the ABI. */
#include <assert.h>
#include <stddef.h>
#define PROBE_APPGL 1
#include "../gles_objects.h"

enum { A = 21, B, TEX = 0x0de1, FBO = 0x8d40, EBO = 0x8893, STATIC_DRAW = 0x88e4,
       INVALID = 0x0502, OOM = 0x0505 };
static unsigned freed, submissions;
static const uint8_t indices[] = {8, 0, 1, 9, 0};

static void release(uint32_t id) {
    assert(freed < 2 && id == 501 + freed);
    ++freed;
}

static uint32_t upload(uint32_t target, uint32_t size, const uint8_t *data, uint32_t usage) {
    assert(target == EBO && usage == STATIC_DRAW);
    if (++submissions == 1) {
        assert(size == sizeof indices && data == indices);
        return 0;
    }
    assert(size == 40 && !data);
    return OOM;
}

static void textures(struct gles_store *s) {
    uint32_t names[2] = {0}, stats[6];
    assert(!gles_generate(s, A, OBJ_TEXTURE, 65537, names));
    assert(!gles_generate(s, A, OBJ_TEXTURE, 1, NULL));
    assert(gles_generate(s, A, OBJ_TEXTURE, 0, NULL));
    assert(gles_generate(s, A, OBJ_TEXTURE, 2, names));
    assert(names[0] && names[1] && names[0] != names[1]);
    assert(!gles_real(s, A, OBJ_TEXTURE, names[0]));
    assert(gles_bind(s, A, OBJ_TEXTURE, 55, TEX, 0, true, false).error == OOM);
    assert(gles_bind(s, A, OBJ_TEXTURE, names[0], TEX, 0, false, true).error == OOM);
    assert(gles_stats(s, A, OBJ_TEXTURE, stats));
    assert(stats[0] == 2 && stats[1] == 2 && !stats[4] && !stats[5]);
    struct mapped_object tex = gles_bind(s, A, OBJ_TEXTURE, names[0], TEX, 0, false, false);
    assert(tex.real && !tex.error && gles_real(s, B, OBJ_TEXTURE, names[0]) == tex.real);
    assert(gles_bind(s, A, OBJ_TEXTURE, names[0], 0x8513, 0, false, false).error == INVALID);
    struct mapped_object fbo = gles_bind(s, B, OBJ_FRAMEBUFFER, 4, FBO, 0, false, false);
    struct bound_fbo bound = gles_current_fbo(s, B);
    assert(fbo.real && !fbo.error && bound.name == 4 && bound.real == fbo.real);
    assert(!gles_current_fbo(s, A).real);
    assert(gles_attach(s, A, OBJ_TEXTURE, names[0], 0, TEX, 0).error == INVALID);
    assert(gles_attach(s, B, OBJ_TEXTURE, names[0], 0, TEX, 0).real == tex.real);
    assert(gles_delete(s, A, OBJ_TEXTURE, names[0]) == tex.real);
    assert(!gles_real(s, B, OBJ_TEXTURE, names[0]));
    assert(gles_visible(s, B, OBJ_TEXTURE, tex.real) == names[0]);
    assert(gles_delete(s, B, OBJ_FRAMEBUFFER, 4) == fbo.real);
    assert(!gles_visible(s, A, OBJ_TEXTURE, tex.real));
    assert(!gles_delete(s, A, OBJ_TEXTURE, names[1]));
    assert(gles_stats(s, A, OBJ_TEXTURE, stats));
    for (unsigned i = 0; i < 6; ++i)
        assert(!stats[i]);
}

static void buffers(struct gles_store *s) {
    uint32_t name, stats[3];
    assert(gles_generate(s, A, OBJ_BUFFER, 1, &name) && name);
    assert(!gles_bind_buffer(s, A, 18, name, 501));
    assert(gles_bind_buffer(s, A, SLOT_ELEMENT, name, 501));
    assert(gles_bind_buffer(s, B, SLOT_ELEMENT, name, 501));
    assert(gles_upload(s, A, SLOT_ELEMENT, EBO, sizeof indices, indices, STATIC_DRAW, upload) == 0);
    assert(gles_upload(s, A, SLOT_ELEMENT, EBO, 40, NULL, STATIC_DRAW, upload) == OOM);
    assert(gles_upload(s, A, SLOT_ELEMENT, EBO, UINT32_MAX, NULL, STATIC_DRAW, upload) == OOM);
    assert(submissions == 2 && gles_vertices(s, B, 1, 2, 2) == 257);
    const uint8_t change[] = {255, 255};
    gles_sub_data(s, B, SLOT_ELEMENT, 4, 2, change);
    assert(gles_vertices(s, A, 1, 2, 2) == 257);
    gles_sub_data(s, A, SLOT_ELEMENT, 3, 2, change);
    assert(gles_vertices(s, B, 1, 2, 2) == 65536);
    assert(gles_delete_buffer(s, A, name) == (1u << SLOT_ELEMENT));
    assert(gles_bind_buffer(s, A, SLOT_ARRAY, name, 502));
    assert(gles_bind_buffer(s, A, 15, 0, 502));
    assert(gles_real(s, B, OBJ_BUFFER, name) == 502);
    assert(gles_bound_buffer(s, B, SLOT_ELEMENT) == 501);
    assert(gles_bound_name(s, B, SLOT_ELEMENT) == name);
    assert(gles_reap_buffers(s, B, release) && !freed);
    gles_buffer_stats(s, stats);
    assert(stats[0] == 2 && stats[1] == sizeof indices && stats[2] == 2);
    assert(gles_context_close(s, B, release) && freed == 1);
    assert(!gles_context_close(s, B, release));
    assert(gles_context_close(s, A, release) && freed == 2);
    gles_buffer_stats(s, stats);
    assert(!stats[0] && !stats[1] && !stats[2]);
}

int main(void) {
    struct gles_store *s = gles_store_new();
    assert(s && !gles_context_open(s, B, A));
    assert(gles_context_open(s, A, 0) && gles_context_open(s, B, A));
    assert(!gles_context_open(s, A, B));
    assert(gles_bind(s, 0, OBJ_TEXTURE, 1, TEX, 0, false, false).error == INVALID);
    textures(s);
    buffers(s);
    gles_store_free(s);
    return 0;
}
