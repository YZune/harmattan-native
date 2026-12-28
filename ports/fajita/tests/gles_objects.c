// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the production no_std archive from the worker side of the ABI. */
#include <assert.h>
#include <stddef.h>
#include <string.h>
#define PROBE_APPGL 1
#include "../../../adapters/graphics/gles_objects.h"
#include "../../../adapters/graphics/gles_wire.h"
#include "gles_layout.h"
#include "uniforms.h"

static uint32_t A, B, C;
enum { TEX = 0x0de1, FBO = 0x8d40, EBO = 0x8893, STATIC_DRAW = 0x88e4,
       INVALID = 0x0502, OOM = 0x0505 };
static unsigned freed, submissions;
static const uint8_t indices[] = {8, 0, 1, 9, 0};

enum { BAD_SURFACE = 0x300d, SIZE = 37 * 23 * 4, SUCCESS = 0x3000,
       BAD_CONTEXT = 0x3006, ALLOC = 0x3003, LOST = 0x300e };
static unsigned reads, loads, released_fbos, released_pairs;
static bool fail_depth;

static bool fail_allocation(bool depth) { return depth && fail_depth; }

static uint32_t capture(struct pbuffer_target t, bool temporary, uint8_t *color, uint8_t *depth) {
    assert(temporary && t.owner.context == A && t.fbo && t.color && t.depth);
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
        assert(t.owner.context == B && !color && !depth);
    } else {
        assert(t.owner.context == C && color && depth);
        for (unsigned i = 0; i < SIZE; ++i)
            assert(color[i] == 0x34 && depth[i] == 0xa5);
        if (loads == 2)
            return ALLOC;
    }
    return SUCCESS;
}

static void release_target(struct native_binding owner, uint32_t fbo, uint32_t color, uint32_t depth) {
    assert(owner.context == A || owner.context == B || owner.context == C);
    assert((color != 0) == (depth != 0));
    released_fbos += fbo != 0;
    released_pairs += color != 0;
}

static void release(uint32_t id) {
    assert(freed < 2 && id == 501 + freed);
    ++freed;
}

static uint32_t slots[32], window;
static struct native_binding active;
static bool fail_batch;
static uint32_t create_context(struct native_binding b, uint32_t share) {
    assert(b.context && b.slot && b.slot <= 32 && !slots[b.slot - 1] && !b.draw && !b.read);
    assert(!share || (share == 1 && slots[share - 1] == A));
    slots[b.slot - 1] = b.context;
    return SUCCESS;
}

static void destroy_context(uint32_t slot) {
    assert(slot && slots[slot - 1] && active.slot != slot);
    slots[slot - 1] = 0;
}

static uint32_t create_window(uint32_t slot) {
    assert(!window && slot == 1);
    window = slot;
    return SUCCESS;
}

static void destroy_window(uint32_t slot) {
    assert(slot && slot == window && slot != active.draw && slot != active.read);
    window = 0;
}

static uint32_t activate(struct native_binding b, uint32_t mode) {
    assert(mode <= EGL_RESTORE_BIND);
    if (mode == EGL_BATCH_BIND && fail_batch)
        return LOST;
    assert(b.slot ? slots[b.slot - 1] == b.context : !b.context && !b.draw && !b.read);
    assert((!b.draw || b.draw == window) && (!b.read || b.read == window));
    active = b;
    return SUCCESS;
}

static uint32_t finish(uint32_t fbo, uint32_t w, uint32_t h) {
    assert(active.context);
    if (active.draw)
        assert(!fbo && w == 854 && h == 480);
    else
        assert(fbo && w == 37 && h == 23);
    return SUCCESS;
}

static const struct egl_ops driver = {
    {fail_allocation, capture, load, release_target},
    create_context, destroy_context, create_window, destroy_window, activate, finish, release
};

static uint32_t siblings(struct gles_store *s) {
    struct created_context a = gles_create_context(s, 0, &driver);
    assert(a.token && a.group && !a.error);
    A = a.token;
    struct created_context b = gles_create_context(s, A, &driver);
    assert(b.token && b.token != A && b.group == a.group && !b.error);
    B = b.token;
    return a.group;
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
    uint32_t extra[12];
    for (unsigned i = 0; i < 12; ++i) {
        uint32_t id = gles_create_context(s, i % 2 ? A : 0, &driver).token;
        assert(id);
        extra[i] = id;
        struct vertex_binding other = gles_vertex_pointer(s, id, v, sizeof src, src, false);
        assert(!other.error && other.data && other.data != b.data);
        assert(!memcmp(other.data, src, sizeof src));
    }
    for (unsigned i = 0; i < 12; ++i)
        assert(gles_destroy_context(s, extra[i], &driver) == SUCCESS);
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
    assert(gles_destroy_context(s, B, &driver) == SUCCESS && freed == 1);
    assert(gles_destroy_context(s, B, &driver) == BAD_CONTEXT);
    assert(gles_destroy_context(s, A, &driver) == SUCCESS && freed == 2);
    gles_buffer_stats(s, stats);
    assert(!stats[0] && !stats[1] && !stats[2]);
}

static void pbuffers(struct gles_store *s) {
    uint32_t gid = siblings(s);
    struct created_context c = gles_create_context(s, 0, &driver);
    assert(c.token && c.group && c.group != gid && !c.error);
    C = c.token;
    assert(gles_create_surface(s, UINT32_MAX, 23, false, &driver).error == ALLOC);
    uint32_t p = gles_create_surface(s, 37, 23, false, &driver).real;
    uint32_t w = gles_create_surface(s, 854, 480, true, &driver).real;
    assert(p && w && w != p && gles_private_cursor(s) == 1);
    assert(!gles_select_batch(s, B, w, p, &driver));
    assert(gles_make_current(s, B, w, p, &driver) == SUCCESS);
    assert(active.context == B && active.draw == 1 && active.read == 0);
    assert(gles_swap_window(s, B, w) == 1 && !gles_swap_window(s, B, p));
    assert(!gles_target(s, B, false, false) && gles_private_cursor(s) == 4);
    uint32_t fbo = gles_target(s, B, true, false);
    assert(fbo && fbo != UINT32_MAX && gles_target(s, A, false, false) == UINT32_MAX);
    assert(gles_make_current(s, B, p, p, &driver) == SUCCESS && !reads);
    assert(!gles_select_batch(s, B, w, p, &driver));
    fail_depth = true;
    assert(gles_make_current(s, C, p, p, &driver) == ALLOC && !reads);
    fail_depth = false;
    assert(gles_make_current(s, C, p, p, &driver) == LOST && reads == 1);
    assert(gles_target(s, B, false, false) == fbo && loads == 1);
    assert(gles_make_current(s, C, p, p, &driver) == ALLOC);
    assert(reads == 2 && released_fbos == 1 && released_pairs == 1);
    assert(gles_target(s, B, true, false) == fbo && active.context == B);
    assert(!gles_select_batch(s, C, p, p, &driver));
    fail_batch = true;
    assert(gles_select_batch(s, B, p, p, &driver) == LOST);
    fail_batch = false;
    assert(gles_select_batch(s, B, p, p, &driver) == SUCCESS);
    /* A failed upload leaves the original owner authoritative. Read again. */
    assert(gles_make_current(s, C, p, p, &driver) == SUCCESS && reads == 3 && loads == 3);
    assert(!gles_select_batch(s, B, p, p, &driver));
    assert(gles_destroy_surface(s, w, &driver) == SUCCESS && !window);
    assert(gles_destroy_surface(s, w, &driver) == BAD_SURFACE);
    assert(gles_terminate(s, &driver) == SUCCESS && !active.slot);
    assert(!gles_select_batch(s, C, p, p, &driver));
    assert(gles_destroy_surface(s, p, &driver) == BAD_SURFACE);
    assert(reads == 3 && released_fbos == 3 && released_pairs == 3);
}

static unsigned image_name, image_error, image_calls, image_releases;
static unsigned char image_data;

static struct created_image new_image(uint32_t slot, uint32_t real, uint32_t level, uint32_t keep) {
    assert(slot == 2 && real == image_name && level == 3 && keep == 1);
    ++image_calls;
    return (struct created_image){image_error ? NULL : &image_data, image_error};
}

static bool release_image(void *native) {
    assert(native == &image_data);
    return ++image_releases != 1;
}

static void images(struct gles_store *s) {
    enum { BAD_PARAMETER = 0x300c };
    siblings(s);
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
    assert(gles_destroy_context(s, B, &driver) == SUCCESS);
    assert(gles_destroy_context(s, A, &driver) == SUCCESS);
    assert(gles_image(s, next.real) == &image_data);
    assert(gles_image_release_all(s, release_image) && !gles_image(s, next.real));
    assert(gles_image_release_all(s, release_image) && image_releases == 3);
}

int main(void) {
    struct gles_store *s = gles_store_new();
    assert(s && gles_create_context(s, 1, &driver).error == BAD_CONTEXT);
    siblings(s);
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
