// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the production no_std archive from the worker side of the ABI. */
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define PROBE_APPGL 1
#include "../gles_objects.h"
#include "../gles_wire.h"
#include "uniforms.h"

enum { A = 21, B, TEX = 0x0de1, FBO = 0x8d40, EBO = 0x8893, STATIC_DRAW = 0x88e4,
       INVALID = 0x0502, OOM = 0x0505 };
static unsigned freed, submissions;
static const uint8_t indices[] = {8, 0, 1, 9, 0};

enum { C = B + 1, P = 7, SIZE = 37 * 23 * 4, SUCCESS = 0x3000,
       BAD_CONTEXT = 0x3006, ALLOC = 0x3003, LOST = 0x300e };
static unsigned reads, loads, released_fbos, released_pairs;
static bool fail_depth;

static bool fail_allocation(bool depth) { return depth && fail_depth; }

static uint32_t capture(struct pbuffer_target t, bool temporary, uint8_t *color, uint8_t *depth) {
    assert(temporary && t.context == A && t.fbo && t.color && t.depth);
    assert(t.width == 37 && t.height == 23 && color && depth && color != depth);
    memset(color, 0x34, SIZE);
    if (++reads == 1)
        return LOST;
    memset(depth, 0xa5, SIZE);
    return SUCCESS;
}

static uint32_t load(struct pbuffer_target t, bool textures, bool fbo,
                     const uint8_t *color, const uint8_t *depth) {
    assert(textures && fbo && t.width == 37 && t.height == 23);
    assert(t.fbo >> 22 == 0x1fd && t.color >> 22 == 0x1ff && t.depth >> 22 == 0x1ff);
    assert(t.color != t.depth);
    if (++loads == 1) {
        assert(t.context == B && !color && !depth);
    } else {
        assert(t.context == C && color && depth);
        for (unsigned i = 0; i < SIZE; ++i)
            assert(color[i] == 0x34 && depth[i] == 0xa5);
        if (loads == 2)
            return ALLOC;
    }
    return SUCCESS;
}

static void release_target(uint32_t ctx, uint32_t fbo, uint32_t color, uint32_t depth) {
    assert(ctx == A || ctx == B || ctx == C);
    assert((color != 0) == (depth != 0));
    released_fbos += fbo != 0;
    released_pairs += color != 0;
}

static const struct pbuffer_ops driver = {fail_allocation, capture, load, release_target};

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

/* The two architectures calculate wire lengths independently. Compare the
 * ARM32 rules with the actual no_std worker for every width and alignment. */
static void transfers(struct gles_store *s) {
    static const uint32_t formats[][2] = {
        {0x1908, 0x1401}, {0x80e1, 0x1401}, {0x1907, 0x1401}, {0x190a, 0x1401},
        {0x1906, 0x1401}, {0x1909, 0x1401}, {0x1908, 0x8033}, {0x1908, 0x8034},
        {0x1907, 0x8363}, {0, 0x1401}, {0x1908, 0x1406}
    };
    assert(!gles_pixel_store(s, 0, 0x0cf5, 4));
    for (unsigned align = 1; align <= 8; align *= 2) {
        assert(gles_pixel_store(s, A, 0x0cf5, align));
        assert(gles_pixel_store(s, B, 0x0d05, align));
        for (unsigned f = 0; f < sizeof formats / sizeof *formats; ++f)
            for (unsigned w = 0; w <= 4097; ++w) {
                struct pixel_rect r = {w, w * 73 % 4097, formats[f][0], formats[f][1]};
                int n = gl_pitch_size(w, r.height, r.format, r.type, align);
                int expected = n >= 0 && gl_record_size(n) ? n : -1;
                assert(gles_pixel_bytes(s, A, PIXEL_SUB_IMAGE, r, n) == expected);
                assert(gles_pixel_bytes(s, A, PIXEL_IMAGE, r, n) == expected);
                assert(gles_pixel_bytes(s, B, PIXEL_READ, r, 0) == (n <= GL_BYTES ? n : -1));
                if (n >= 0)
                    assert(gles_pixel_bytes(s, A, PIXEL_SUB_IMAGE, r, n + 1) < 0);
            }
    }
}

static unsigned decoded;
static void check_pixels(uint32_t width, const uint8_t *pixels) {
    assert(width == 8 && pixels && decoded < 3);
    if (!decoded) {
        for (unsigned i = 0; i < 8*8*4; ++i)
            assert(pixels[i] == 255);
    } else {
        uint8_t expected[] = {255,0,0,255, 127,0,127,255, 127,0,127,0, 0,0,255,255};
        if (decoded == 2)
            expected[11] = 255;
        for (unsigned i = 0; i < 8*8*4; i += sizeof expected)
            assert(!memcmp(pixels + i, expected, sizeof expected));
    }
    ++decoded;
}

static void pvrtc(void) {
    uint8_t data[73], *block = data + 1;
    memset(data, 0xff, sizeof data);
    assert(gles_pvrtc_upload(8, 31, true, block, check_pixels) == INVALID);
    assert(gles_pvrtc_upload(12, 72, true, block, check_pixels) == INVALID);
    assert(gles_pvrtc_upload(8, 32, true, NULL, check_pixels) == INVALID && !decoded);
    assert(!gles_pvrtc_upload(8, 32, true, block, check_pixels) && decoded == 1);
    /* Red and blue endpoints, 50% blend and punch-through alpha. */
    for (unsigned i = 0; i < 32; i += 8)
        memcpy(block + i, (uint8_t[]){0xe4, 0xe4, 0xe4, 0xe4, 1, 0xfc, 31, 0x80}, 8);
    assert(!gles_pvrtc_upload(8, 32, true, block, check_pixels) && decoded == 2);
    assert(!gles_pvrtc_upload(8, 32, false, block, check_pixels) && decoded == 3);
}

static void vertices(struct gles_store *s) {
    struct vertex_input v = {15, {3, 0x1401, 1, 4}, GL_ATTRIB_CLIENT_META, 0};
    assert(!gles_enable_array(s, A, GL_ATTRS, true));
    assert(gles_enable_array(s, A, 15, true));
    struct vertex_binding b = gles_vertex_pointer(s, A, v, 0, NULL, false);
    assert(!b.error && !b.buffer && !b.data);
    assert(gles_draw_arrays(s, A, 0, 3) == DRAW_INVALID);
    v.mode = GL_ATTRIB_DATA;
    uint8_t src[] = {1, 2, 3, 4, 5, 6, 7};
    assert(gles_vertex_pointer(s, A, v, sizeof src, NULL, false).error == INVALID);
    b = gles_vertex_pointer(s, A, v, sizeof src, src, false);
    assert(b.data && b.data != (const void *)src && !b.buffer && !b.error);
    assert(!memcmp(b.data, src, sizeof src));
    src[6] = 0;
    /* Mesa retains this pointer while the Rust context and group tables
     * grow and compact. Sibling arrays at the same slot are independent. */
    for (uint32_t id = C; id < C + 12; ++id) {
        assert(gles_context_open(s, id, id % 2 ? A : 0));
        struct vertex_binding other = gles_vertex_pointer(s, id, v, sizeof src, src, false);
        assert(!other.error && other.data && other.data != b.data);
        assert(!memcmp(other.data, src, sizeof src));
    }
    for (uint32_t id = C; id < C + 12; ++id)
        assert(gles_context_close(s, id, false, &driver, release) == SUCCESS);
    assert(((const uint8_t *)b.data)[6] == 7);
    assert(gles_draw_arrays(s, A, 0, 2) == DRAW_DIRECT);
    assert(gles_draw_arrays(s, A, 1, 2) == DRAW_INVALID);
    assert(gles_draw_arrays(s, B, 1, 2) == DRAW_DIRECT);
    struct element_input e = {2, 0x1403, 0, 2};
    const uint8_t unaligned[] = {42, 1, 0, 0, 0};
    assert(gles_draw_elements(s, A, e, 4, unaligned + 1) == DRAW_DIRECT);
    assert(gles_draw_elements(s, A, e, 4, NULL) == DRAW_INVALID);
    assert(gles_draw_elements(s, A, e, 3, unaligned + 1) == DRAW_INVALID);
    assert(gles_vertex_pointer(s, A, v, sizeof src, src, true).error == OOM);
    assert(gles_draw_elements(s, A, e, 4, unaligned + 1) == DRAW_NO_MEMORY);
    assert(!gles_vertex_pointer(s, A, v, sizeof src, src, false).error);
    assert(gles_draw_elements(s, A, e, 4, unaligned + 1) == DRAW_DIRECT);
    assert(gles_enable_array(s, A, 15, false));
    for (unsigned kind = 0x1400; kind <= 0x140c; ++kind) {
        v.format.type = kind;
        v.format.size = 1;
        v.format.stride = 0;
        unsigned size = gl_component(kind);
        b = gles_vertex_pointer(s, A, v, 4, src, false);
        assert((b.error == 0) == (size != 0));
        if (size) {
            assert(gles_enable_array(s, A, 15, true));
            assert(gles_draw_arrays(s, A, 0, 4/size) == DRAW_DIRECT);
            assert(gles_draw_arrays(s, A, 0, 4/size+1) == DRAW_INVALID);
            assert(gles_enable_array(s, A, 15, false));
        }
    }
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
    struct element_input e = {2, 0x1403, 1, 257};
    assert(submissions == 2 && gles_draw_elements(s, B, e, 0, NULL) == DRAW_INDEXED_BUFFER);
    const uint8_t change[] = {255, 255};
    gles_sub_data(s, B, SLOT_ELEMENT, 4, 2, change);
    assert(gles_draw_elements(s, A, e, 0, NULL) == DRAW_INDEXED_BUFFER);
    gles_sub_data(s, A, SLOT_ELEMENT, 3, 2, change);
    assert(gles_draw_elements(s, B, e, 0, NULL) == DRAW_INVALID);
    e.expected = 65536;
    assert(gles_draw_elements(s, B, e, 0, NULL) == DRAW_INDEXED_BUFFER);
    assert(gles_delete_buffer(s, A, name) == (1u << SLOT_ELEMENT));
    assert(gles_bind_buffer(s, A, SLOT_ARRAY, name, 502));
    struct vertex_input v = {15, {2, 0x1406, 0, 12}, GL_ATTRIB_VBO, 4};
    assert(!gles_bind_buffer(s, A, 15, 0, 502));
    struct vertex_binding b = gles_vertex_pointer(s, A, v, 0, NULL, false);
    assert(b.buffer == 502 && !b.data && !b.error);
    assert(gles_bound_name(s, A, 15) == name);
    assert(gles_vertex_format(s, A, 15).stride == 12);
    assert(gles_enable_array(s, A, 15, true));
    assert(gles_draw_arrays(s, A, 0, 1) == DRAW_OUT_OF_RANGE);
    assert(gles_real(s, B, OBJ_BUFFER, name) == 502);
    assert(gles_bound_buffer(s, B, SLOT_ELEMENT) == 501);
    assert(gles_bound_name(s, B, SLOT_ELEMENT) == name);
    assert(gles_reap_buffers(s, B, release) && !freed);
    gles_buffer_stats(s, stats);
    assert(stats[0] == 2 && stats[1] == sizeof indices && stats[2] == 2);
    assert(gles_context_close(s, B, false, &driver, release) == SUCCESS && freed == 1);
    assert(gles_context_close(s, B, false, &driver, release) == BAD_CONTEXT);
    assert(gles_context_close(s, A, false, &driver, release) == SUCCESS && freed == 2);
    gles_buffer_stats(s, stats);
    assert(!stats[0] && !stats[1] && !stats[2]);
}

static void pbuffers(struct gles_store *s) {
    uint32_t gid = gles_context_open(s, A, 0);
    assert(gid && gles_context_open(s, B, A) == gid);
    uint32_t independent = gles_context_open(s, C, 0);
    assert(independent && independent != gid);
    assert(!gles_pbuffer_create(s, P, UINT32_MAX, 23));
    assert(gles_pbuffer_create(s, P, 37, 23) && !gles_pbuffer_create(s, P, 1, 1));
    assert(gles_private_cursor(s) == 1);
    struct mapped_object item = gles_pbuffer_target(s, B, P, &driver);
    assert(item.real && !item.error && gles_private_cursor(s) == 4);
    assert(gles_pbuffer_retire(s, A, P, &driver) == SUCCESS && !reads);
    fail_depth = true;
    assert(gles_pbuffer_retire(s, C, P, &driver) == ALLOC && !reads);
    fail_depth = false;
    assert(gles_pbuffer_retire(s, C, P, &driver) == LOST && reads == 1);
    assert(gles_pbuffer_target(s, B, P, &driver).real == item.real && loads == 1);
    assert(gles_pbuffer_retire(s, C, P, &driver) == SUCCESS);
    item = gles_pbuffer_target(s, C, P, &driver);
    assert(!item.real && item.error == ALLOC && released_fbos == 1 && released_pairs == 1);
    item = gles_pbuffer_target(s, C, P, &driver);
    assert(item.real && !item.error && reads == 2 && loads == 3);
    assert(gles_context_close(s, C, true, &driver, release) == SUCCESS);
    assert(gles_pbuffer_destroy(s, P, &driver) && !gles_pbuffer_destroy(s, P, &driver));
    assert(reads == 2 && released_fbos == 3 && released_pairs == 3);
    assert(gles_context_close(s, A, false, &driver, release) == SUCCESS);
    assert(gles_context_close(s, B, false, &driver, release) == SUCCESS);
}

static unsigned image_name, image_error, image_calls, image_releases;
static unsigned char image_data;

static struct created_image new_image(uint32_t ctx, uint32_t real, uint32_t level, uint32_t keep) {
    assert(ctx == B && real == image_name && level == 3 && keep == 1);
    ++image_calls;
    return (struct created_image){image_error ? NULL : &image_data, image_error};
}

static bool release_image(void *native) {
    assert(native == &image_data);
    return ++image_releases != 1;
}

static void images(struct gles_store *s) {
    enum { BAD_PARAMETER = 0x300c };
    assert(gles_context_open(s, A, 0) && gles_context_open(s, B, A));
    image_name = gles_bind(s, A, OBJ_TEXTURE, 42, TEX, 0, false, false).real;
    assert(image_name);
    assert(gles_image_create(s, C, 42, 3, 1, new_image).error == BAD_CONTEXT);
    assert(gles_image_create(s, B, 0, 3, 1, new_image).error == BAD_PARAMETER);
    assert(gles_image_create(s, B, 42, 32, 1, new_image).error == BAD_PARAMETER);
    assert(gles_image_create(s, B, 42, 3, 2, new_image).error == BAD_PARAMETER);
    assert(!image_calls && !gles_image(s, 0));
    image_error = SUCCESS; /* null image without a vendor error */
    assert(gles_image_create(s, B, 42, 3, 1, new_image).error == BAD_PARAMETER);
    image_error = LOST;
    assert(gles_image_create(s, B, 42, 3, 1, new_image).error == LOST);
    image_error = 0;
    struct mapped_object item = gles_image_create(s, B, 42, 3, 1, new_image);
    assert(!item.error && item.real && image_calls == 3);
    assert(!gles_image_destroy(s, item.real, release_image));
    assert(gles_image(s, item.real) == &image_data);
    assert(gles_image_destroy(s, item.real, release_image));
    struct mapped_object next = gles_image_create(s, B, 42, 3, 1, new_image);
    assert(next.real && next.real != item.real && !gles_image_destroy(s, item.real, release_image));
    assert(gles_context_close(s, B, false, &driver, release) == SUCCESS);
    assert(gles_context_close(s, A, false, &driver, release) == SUCCESS);
    assert(gles_image(s, next.real) == &image_data);
    assert(gles_image_release_all(s, release_image) && !gles_image(s, next.real));
    assert(gles_image_release_all(s, release_image) && image_releases == 3);
}

int main(void) {
    struct gles_store *s = gles_store_new();
    assert(s && !gles_context_open(s, B, A));
    assert(gles_context_open(s, A, 0) && gles_context_open(s, B, A));
    assert(!gles_context_open(s, A, B));
    assert(gles_bind(s, 0, OBJ_TEXTURE, 1, TEX, 0, false, false).error == INVALID);
    textures(s);
    transfers(s);
    uniforms();
    pvrtc();
    vertices(s);
    buffers(s);
    pbuffers(s);
    images(s);
    gles_store_free(s);
    return 0;
}
