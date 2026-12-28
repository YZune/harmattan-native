// SPDX-License-Identifier: GPL-2.0-or-later
/* ARM32 client ABI, including callback arguments and the exact packet words. */
#include <assert.h>
#include <string.h>
#include "../../../adapters/graphics/gles_arrays.h"

enum { ARRAY = 0x8892, ELEMENT = 0x8893, U8 = 0x1401, U16 = 0x1403, FLOAT = 0x1406 };
static unsigned binds, uploads, packets;
static bool accept = true;
static unsigned char indices[] = {0, 3, 0, 7, 0, 1, 0};
static unsigned char vertices[128];

static bool bind_buffer(unsigned target, unsigned name, bool sync) {
    assert(target == ARRAY || target == ELEMENT);
    assert(sync == (name != 0));
    ++binds;
    return accept;
}

static bool upload(unsigned target, unsigned size, const void *data, unsigned usage,
                   unsigned char *shadow) {
    assert(target == ELEMENT && usage == 0x88e4 && shadow);
    if (data) {
        assert(data == indices && size == sizeof indices);
        memcpy(shadow, data, size);
    } else if (size) {
        assert(size == GL_BATCH && !shadow[0] && !shadow[size - 1]);
    }
    ++uploads;
    return accept;
}

static void emit(const struct fgl_vertex *v, unsigned required) {
    const uint32_t prefix[] = {5, 2, FLOAT, 1, 16};
    assert(!memcmp(v->arg, prefix, sizeof prefix));
    if (required) {
        assert(required == 8 && v->bytes == 120 && v->data == vertices);
        assert(v->arg[5] == GL_ATTRIB_DATA && !v->arg[6]);
    } else {
        assert(!v->bytes && !v->data);
        if (!packets)
            assert(v->arg[5] == GL_ATTRIB_VBO && v->arg[6] == 12);
        else
            assert(v->arg[5] == GL_ATTRIB_CLIENT_META && !v->arg[6]);
    }
    ++packets;
}

static int reply, requests;

static int query(unsigned op, unsigned program, const char *name, unsigned bytes) {
    assert((op == 2 || op == 3) && program == 55);
    assert(bytes == (name ? strlen(name) + 1 : 0));
    ++requests;
    return reply;
}

static void context_state(void) {
    enum { PACK = 0x0d05, UNPACK = 0x0cf5 };
    assert(!fgl_has_context(NULL, 1) && fgl_pixel_alignment(NULL, 1, PACK) == 4);
    struct fgl_client *s = fgl_new();
    assert(s && fgl_attach(s, 1, 12) && fgl_attach(s, 2, 12) && fgl_attach(s, 3, 13));
    assert(fgl_has_context(s, 1) && !fgl_has_context(s, 4));
    fgl_pixel_store(s, 1, UNPACK, 8);
    fgl_pixel_store(s, 1, UNPACK, 3);
    fgl_pixel_store(s, 1, PACK, 1);
    assert(fgl_pixel_alignment(s, 1, UNPACK) == 8 && fgl_pixel_alignment(s, 1, PACK) == 1);
    assert(fgl_pixel_alignment(s, 2, UNPACK) == 4 && fgl_pixel_alignment(s, 2, PACK) == 4);
    char key[] = "color";
    assert(fgl_location(s, 1, 2, 55, key, query) == 0);
    key[0] = 'x';
    reply = 4;
    assert(fgl_location(s, 2, 2, 55, "color", query) == 0 && requests == 1);
    assert(fgl_location(s, 3, 2, 55, "color", query) == 4);
    assert(fgl_location(s, 1, 3, 55, "color", query) == 4);
    fgl_forget_locations(s, 2, 55);
    reply = -1;
    assert(fgl_location(s, 1, 2, 55, "color", query) == -1);
    reply = 7;
    assert(fgl_location(s, 2, 2, 55, "color", query) == 7);
    assert(fgl_location(s, 3, 2, 55, "color", query) == 4);
    fgl_detach(s, 1, false);
    assert(!fgl_has_context(s, 1) && fgl_pixel_alignment(s, 1, PACK) == 4);
    reply = 8;
    assert(fgl_location(s, 2, 2, 55, "color", query) == 7 && requests == 5);
    fgl_detach(s, 2, true);
    assert(fgl_attach(s, 1, 12) && fgl_pixel_alignment(s, 1, UNPACK) == 4);
    assert(fgl_location(s, 1, 2, 55, "color", query) == 8 && requests == 6);
    assert(fgl_location(s, 0, 2, 55, "color", query) == 8 && requests == 7);
    char long_name[49];
    memset(long_name, 't', sizeof long_name - 1);
    long_name[48] = 0;
    assert(fgl_location(s, 1, 2, 55, long_name, query) == 8 && requests == 8);
    reply = 10;
    assert(fgl_location(s, 1, 2, 55, long_name, query) == 10 && requests == 9);
    reply = -1;
    assert(fgl_location(NULL, 0, 2, 55, NULL, query) == -1 && requests == 10);
    fgl_free(s);
}

int main(void) {
    context_state();
    struct fgl_client *s = fgl_new();
    assert(s && fgl_attach(s, 1, 3) && fgl_attach(s, 7, 3));
    assert(fgl_bind(s, 1, ELEMENT, 4, false, bind_buffer));
    assert(fgl_data(s, 1, ELEMENT, sizeof indices, indices, 0x88e4, false, upload));
    assert(fgl_bind(s, 7, ELEMENT, 4, false, bind_buffer));
    assert(!fgl_bind(s, 7, ELEMENT, 6, true, bind_buffer));
    assert(!fgl_data(s, 1, ELEMENT, GL_BATCH + 1, NULL, 0x88e4, false, upload));
    assert(!fgl_data(s, 1, ELEMENT, GL_BATCH - sizeof(struct gl_packet) + 1,
                     indices, 0x88e4, false, upload));
    assert(!fgl_data(s, 1, ELEMENT, sizeof indices, indices, 0x88e4, true, upload));
    assert(binds == 2 && uploads == 1);
    accept = false;
    assert(fgl_bind(s, 1, ELEMENT, 6, false, bind_buffer));
    assert(fgl_data(s, 1, ELEMENT, 0, NULL, 0x88e4, false, upload));
    assert(uploads == 2 && binds == 3);
    accept = true;
    unsigned objects, bytes;
    fgl_stats(s, &objects, &bytes);
    assert(objects == 1 && bytes == sizeof indices);
    struct fgl_draw d = fgl_elements(s, 7, 3, U16, (const void *)1);
    assert(d.required == 8 && d.offset == 1 && !d.bytes);
    unsigned char other[] = {0xff, 0xff};
    fgl_sub_data(s, 1, ELEMENT, 5, 2, other);
    assert(fgl_elements(s, 7, 3, U16, (const void *)1).required == GL_VECTOR);
    assert(!fgl_elements(s, 7, 3, U16, (const void *)2).required);
    fgl_delete(s, 1, 4);
    d = fgl_elements(s, 1, 3, U16, indices + 1);
    assert(d.required == 8 && !d.offset && d.bytes == 6);
    assert(fgl_elements(s, 1, 4, U8, indices).required == 8);
    assert(!fgl_elements(s, 1, 2, U8, NULL).required);
    assert(fgl_bind(s, 1, ARRAY, 4, false, bind_buffer));
    struct fgl_format fmt = {2, FLOAT, 1, 16};
    assert(fgl_enable(s, 1, 5, true) && !fgl_enable(s, 1, GL_ATTRS, true));
    assert(fgl_pointer(s, 1, 5, fmt, (const void *)12, emit));
    assert(fgl_bind(s, 1, ARRAY, 0, false, bind_buffer));
    assert(fgl_vertices(s, 1, 8, emit) && packets == 1);
    assert(fgl_get_pointer(s, 1, 5) == (const void *)12);
    assert(fgl_pointer(s, 1, 5, fmt, vertices, emit));
    assert(fgl_get_pointer(s, 1, 5) == vertices);
    assert(fgl_arrays(3, 5) == 8 && !fgl_arrays(UINT32_MAX, 1));
    assert(fgl_vertices(s, 1, d.required, emit) && packets == 3);
    assert(fgl_enable(s, 1, 5, false) && fgl_vertices(s, 1, 8, emit) && packets == 3);
    fgl_detach(s, 1, false);
    assert(fgl_data(s, 7, ELEMENT, GL_BATCH, NULL, 0x88e4, false, upload));
    fgl_stats(s, &objects, &bytes);
    assert(objects == 2 && bytes == GL_BATCH);
    fgl_detach(s, 7, true);
    fgl_stats(s, &objects, &bytes);
    assert(!objects && !bytes);
    fgl_free(s);
    return 0;
}
