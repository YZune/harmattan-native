// SPDX-License-Identifier: GPL-2.0-or-later
/* Independent C reference from the original ARM32 adapter. */
#ifndef FAJITA_TEST_GLES_LAYOUT_H
#define FAJITA_TEST_GLES_LAYOUT_H
#include "../../../adapters/graphics/gles_wire.h"

/* Records are padded to 32-bit alignment. Variable data is always inline. */
static inline unsigned gl_record_size(unsigned bytes) {
    return bytes > GL_BATCH - sizeof(struct gl_packet) ? 0 :
           sizeof(struct gl_packet) + ((bytes + 3u) & ~3u);
}

/* Client-side dimensions only. The worker validates the resulting packet
 * independently against the pixel store of the selected context. */
struct gl_pixel_rows { unsigned row, stride; int bytes; };

static inline int gl_alignment(unsigned n) {
    return n == 1 || n == 2 || n == 4 || n == 8;
}

static inline struct gl_pixel_rows gl_pixel_rows(unsigned width, unsigned height, unsigned format,
                                                  unsigned type, unsigned alignment) {
    const struct gl_pixel_rows invalid = {0, 0, -1};
    if (width > 4096 || height > 4096 || !gl_alignment(alignment))
        return invalid;
    unsigned bpp;
    switch (type) {
    case 0x1401: /* UNSIGNED_BYTE */
        switch (format) {
        case 0x1908: case 0x80e1: bpp = 4; break; /* RGBA, BGRA */
        case 0x1907: bpp = 3; break;
        case 0x190a: bpp = 2; break;
        case 0x1906: case 0x1909: bpp = 1; break;
        default: return invalid;
        }
        break;
    case 0x8033: case 0x8034: case 0x8363: bpp = 2; break;
    default: return invalid;
    }
    unsigned row = width * bpp;
    unsigned stride = (row + alignment - 1) & -alignment;
    return (struct gl_pixel_rows){row, stride, height ? stride * (height - 1) + row : 0};
}

static inline int gl_pitch_size(unsigned width, unsigned height, unsigned format,
                                unsigned type, unsigned alignment) {
    return gl_pixel_rows(width, height, format, type, alignment).bytes;
}

/* Padding is not pixel data. In particular a readback must leave the
 * application's row gaps alone, even if a previous reply filled them. */
static inline void gl_copy_pixels(unsigned char *dst, const unsigned char *src, struct gl_pixel_rows rows) {
    if (rows.bytes <= 0)
        return;
    if (rows.stride == rows.row)
        memcpy(dst, src, rows.bytes);
    else
        for (unsigned i = 0; i < (unsigned)rows.bytes; i += rows.stride)
            memcpy(dst + i, src + i, rows.row);
}

static inline unsigned gl_component(unsigned type) {
    switch (type) {
    case 0x1400: case 0x1401: return 1;
    case 0x1402: case 0x1403: return 2;
    case 0x1406: case 0x140c: return 4;
    default: return 0;
    }
}

/* X11 pixmaps enter GLES without an extra vertical flip. Preserve
 * premultiplied colour, including partial alpha on redirected windows. */
#include <stdint.h>
static inline void texture_rows(uint32_t *restrict dst, const uint32_t *restrict src,
                         unsigned width, unsigned height, int opaque) {
    uint32_t mask = opaque ? 0xff000000u : 0;
    for (unsigned i = 0; i < width*height; ++i) {
        uint32_t v = src[i];
        dst[i] = mask | (v & 0xff00ff00u) | ((v & 255) << 16) | ((v >> 16) & 255);
    }
}
#endif
