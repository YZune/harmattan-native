/* One unprivileged compositor and one unprivileged renderer. Both inherit
 * a sealed-size RAM mapping and the two ends of a local socketpair. No XID,
 * host pointer, bytecode or pathname crosses the ABI boundary. */
#ifndef FAJITA_GLES_WIRE_H
#define FAJITA_GLES_WIRE_H
#include <stdint.h>

enum { GL_WIDTH = 854, GL_HEIGHT = 480, GL_BYTES = GL_WIDTH * GL_HEIGHT * 4,
       GL_BATCH = 8 * 1024 * 1024, GL_ATTRS = 16, GL_VECTOR = 65536,
       GL_CONTEXTS = 32, GL_SURFACES = 32, GL_GROUPS = 32,
       GL_ATTRIB_DATA = 0, GL_ATTRIB_VBO = 1, GL_ATTRIB_CLIENT_META = 2 };
struct gl_packet {
    uint32_t op, bytes, arg[10];
};
struct gl_channel {
    uint32_t result, length;
    uint32_t context, draw, read;
    uint32_t failure;
    unsigned char reply[GL_BYTES];
    unsigned char batch[GL_BATCH];
};

/* Validate the GPU startup pattern at both ends of the swap mapping.
 * GBM is BGRA in X scanline order. The GL bottom row is blue. */
static inline int gl_swap_pattern(const unsigned char *data) {
    for (int i = 0; i < GL_WIDTH * GL_HEIGHT; ++i) {
        const unsigned char *p = data + i*4;
        int bottom = i >= GL_WIDTH * (GL_HEIGHT-1);
        if (p[0] != (bottom ? 255 : 0) || p[2] != (bottom ? 0 : 255) || p[3] != 255 ||
            (bottom ? p[1] != 0 : p[1] != 127 && p[1] != 128))
            return 0;
    }
    return 1;
}

/* Records are padded to 32-bit alignment. Variable data is always inline. */
static inline unsigned gl_record_size(unsigned bytes) {
    return bytes > GL_BATCH - sizeof(struct gl_packet) ? 0 :
           sizeof(struct gl_packet) + ((bytes + 3u) & ~3u);
}

static inline uint32_t gl_word(float x) {
    union { float f; uint32_t u; } v = { .f = x };
    return v.u;
}

static inline float gl_real(uint32_t x) {
    union { float f; uint32_t u; } v = { .u = x };
    return v.f;
}

/* Align every row except the last, matching pixel store semantics. */
static inline int gl_pitch_size(unsigned width, unsigned height, unsigned format,
                                unsigned type, unsigned alignment) {
    if (width > 4096 || height > 4096 || !alignment || alignment > 8 ||
        (alignment & (alignment - 1)))
        return -1;
    int bpp;
    switch (type) {
    case 0x1401: /* UNSIGNED_BYTE */
        switch (format) {
        case 0x1908: case 0x80e1: bpp = 4; break; /* RGBA, BGRA */
        case 0x1907: bpp = 3; break;
        case 0x190a: bpp = 2; break;
        case 0x1906: case 0x1909: bpp = 1; break;
        default: return -1;
        }
        break;
    case 0x8033: case 0x8034: case 0x8363: bpp = 2; break;
    default: return -1;
    }
    unsigned row = width * bpp;
    return !height ? 0 : ((row + alignment - 1) & -alignment) * (height - 1) + row;
}

static inline unsigned gl_component(unsigned type) {
    switch (type) {
    case 0x1400: case 0x1401: return 1;
    case 0x1402: case 0x1403: return 2;
    case 0x1406: case 0x140c: return 4;
    default: return 0;
    }
}
#endif
