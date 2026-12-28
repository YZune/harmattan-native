// SPDX-License-Identifier: GPL-2.0-or-later
/* Compare the ARM32 transfer library with the former C client helpers. */
#include <assert.h>
#include "../../../adapters/graphics/gles_transfer.h"
#include "gles_layout.h"

static void records(void) {
    for (unsigned n = 0; n <= GL_BATCH; ++n) {
        unsigned size = gl_record_size(n);
        struct fgl_record r = fgl_record(0, n);
        assert(!r.offset && r.end == size);
        if (!size)
            continue;
        r = fgl_record(GL_BATCH - size, n);
        assert(r.end == GL_BATCH && r.offset == GL_BATCH - size);
        r = fgl_record(GL_BATCH - size + 4, n);
        assert(r.end == size && !r.offset);
    }
    assert(!fgl_record(1, 0).end && !fgl_record(0, UINT32_MAX).end);
    assert(fgl_payload(GL_VECTOR, 16, 0) == GL_VECTOR * 64);
    assert(fgl_payload(1, 4, UINT32_MAX) == -1);
}

static void sources(void) {
    static char text[GL_VECTOR], out[GL_VECTOR];
    memset(text, 's', sizeof text);
    text[GL_VECTOR - 1] = 0;
    assert(fgl_shader_source(0, NULL, NULL, out) == 1 && !out[0]);
    const char *parts[] = {"abc", "de", "f\0gh", NULL};
    int lens[] = {2, -1, 4, 0};
    assert(fgl_shader_source(4, parts, lens, out) == 9 && !memcmp(out, "abdef\0gh", 9));
    assert(fgl_string_bytes(text, GL_VECTOR) == GL_VECTOR);
    assert(!fgl_string_bytes(text, GL_VECTOR - 1));
    assert(!fgl_string_bytes(NULL, 0));
    const char *full[] = {text, "x"};
    assert(fgl_shader_source(1, full, NULL, out) == GL_VECTOR && !memcmp(out, text, sizeof out));
    assert(!fgl_shader_source(2, full, NULL, out));
    assert(!fgl_shader_source(513, NULL, NULL, out));
    assert(!fgl_shader_source(1, full, (int[]){GL_VECTOR}, out));
}

static void replies(void) {
    unsigned char bytes[17] = {4,0,0,0, 1,0,0,0, 6,20,0,0, 'n','a','m','e',0};
    struct fgl_reply r = fgl_reply(FGL_ACTIVE, 5, 0, sizeof bytes, bytes);
    assert(r.status == FGL_COMPLETE && r.bytes == 4 && r.size == 1 && r.type == 0x1406);
    for (unsigned n = 0; n < sizeof bytes; ++n)
        assert(!fgl_reply(FGL_ACTIVE, 5, 0, n, bytes).status);
    assert(!fgl_reply(FGL_ACTIVE, 4, 0, sizeof bytes, bytes).status);
    assert(!fgl_reply(FGL_ACTIVE, 5, 0, GL_BYTES + 1, bytes).status);
    assert(fgl_reply(FGL_EXACT, 16, 0x505, 0, NULL).status == FGL_SKIPPED);
    assert(fgl_reply(FGL_WORDS, 4, 0, 16, bytes).bytes == 16);
    assert(!fgl_reply(FGL_WORDS, 4, 0, 15, bytes).status);
    assert(!fgl_reply(FGL_STRING, 0, 0, 16, bytes).status);
}

static void pixels(void) {
    const unsigned formats[] = {0x1908, 0x80e1, 0x1907, 0x190a, 0x1906, 0x1909, 0};
    const unsigned types[] = {0x1401, 0x8033, 0x8034, 0x8363, 0};
    unsigned char src[2048], a[2048], b[2048];
    for (unsigned i = 0; i < sizeof src; i++)
        src[i] = i;
    for (unsigned j = 0; j <= 9; ++j) {
        assert(fgl_alignment(j) == gl_alignment(j));
        for (unsigned k = 0; k < sizeof types / sizeof *types; ++k)
            for (unsigned f = 0; f < sizeof formats / sizeof *formats; ++f)
                for (unsigned w = 0; w <= 40; ++w) {
                    struct gl_pixel_rows c = gl_pixel_rows(w, 9, formats[f], types[k], j);
                    struct fgl_rows r = fgl_rows(w, 9, formats[f], types[k], j);
                    assert(c.row == r.row && c.stride == r.stride && c.bytes == r.bytes);
                    if (r.bytes < 0)
                        continue;
                    memset(a, 0xa5, sizeof a);
                    memset(b, 0xa5, sizeof b);
                    gl_copy_pixels(a, src, c);
                    fgl_copy_pixels(b, src, r);
                    assert(!memcmp(a, b, sizeof a));
                }
    }
    uint32_t x[256], y[256], z[256];
    for (unsigned i = 0; i < 256; ++i)
        x[i] = (i << 24) | (i << 16) | (255 - i);
    for (int opaque = 0; opaque <= 1; ++opaque) {
        texture_rows(y, x, 16, 16, opaque);
        assert(fgl_texture(z, x, 16, 16, opaque));
        assert(!memcmp(y, z, sizeof y));
    }
    fgl_copy_pixels(NULL, NULL, fgl_rows(1, 0, 0x1907, 0x1401, 4));
}

int main(void) {
    records();
    sources();
    replies();
    pixels();
    return 0;
}
