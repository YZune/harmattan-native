/* PowerVR PVRTC1, 4 bpp. MPI's square, twiddled level-zero textures
 * are the only compressed format needed on the 6T. The program and its
 * shaders keep their original texture dimensions and coordinates. */
#include <stdint.h>

struct pv_block {
    uint8_t a[4], b[4];
    uint32_t mode, weights;
};

static unsigned pv_spread(unsigned v) {
    v = (v | v << 8) & 0x00ff00ff;
    v = (v | v << 4) & 0x0f0f0f0f;
    v = (v | v << 2) & 0x33333333;
    return (v | v << 1) & 0x55555555;
}

static void pv_end(uint8_t *c, unsigned bits, int first) {
    if (bits & 0x8000) {
        c[0] = bits >> 10 & 31;
        c[1] = bits >> 5 & 31;
        c[2] = first ? (bits & 30) | (bits >> 4 & 1) : bits & 31;
        c[3] = 15;
    } else {
        c[0] = (bits >> 7 & 30) | (bits >> 11 & 1);
        c[1] = (bits >> 3 & 30) | (bits >> 7 & 1);
        c[2] = first ? (bits << 1 & 28) | (bits >> 2 & 3) : (bits << 1 & 30) | (bits >> 3 & 1);
        c[3] = bits >> 11 & 14;
    }
}

static struct pv_block pv_fetch(const uint8_t *data, unsigned x, unsigned y, unsigned mask) {
    unsigned pos = (pv_spread(x & mask) << 1) | pv_spread(y & mask);
    const uint8_t *p = data + 8*pos;
    struct pv_block block;
    pv_end(block.a, p[4] | p[5] << 8, 1);
    pv_end(block.b, p[6] | p[7] << 8, 0);
    block.mode = p[4] & 1;
    block.weights = p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
    return block;
}

/* Interpolate endpoints in 5:5:5:4 precision between neighbouring block
 * centres, then expand to 8 bits before applying the modulation. */
static int pv_channel(int p, int q, int r, int s, int u, int v, int alpha) {
    int value = ((4-u)*p + u*q)*(4-v) + ((4-u)*r + u*s)*v;
    return alpha ? value + (value >> 4) : (value >> 1) + (value >> 6);
}

static int pv_decode(uint8_t *pixels, const uint8_t *src, unsigned width, unsigned bytes, int rgba) {
    if (!pixels || !src || width < 8 || width > 2048 || (width & (width-1)) ||
        bytes != width*width/2)
        return 0;
    static const int weights[2][4] = {{0, 3, 5, 8}, {0, 4, 4, 8}};
    unsigned blocks = width / 4, mask = blocks-1;
    for (unsigned y = 0; y < blocks; ++y)
        for (unsigned x = 0; x < blocks; ++x) {
            struct pv_block b[4];
            for (int i = 0; i < 4; ++i)
                b[i] = pv_fetch(src, x+(i&1), y+(i>>1), mask);
            for (int v = 0; v < 4; ++v)
                for (int u = 0; u < 4; ++u) {
                    unsigned px = (4*x+u+2) & (width-1), py = (4*y+v+2) & (width-1);
                    const struct pv_block *m = &b[(u>>1)+2*(v>>1)];
                    unsigned code = (m->weights >> (2*(px&3)+8*(py&3))) & 3;
                    int w = weights[m->mode][code];
                    uint8_t *pixel = pixels + 4*(py*width+px);
                    for (int c = 0; c < 4; ++c) {
                        int a = pv_channel(b[0].a[c], b[1].a[c], b[2].a[c], b[3].a[c], u, v, c==3);
                        int z = pv_channel(b[0].b[c], b[1].b[c], b[2].b[c], b[3].b[c], u, v, c==3);
                        pixel[c] = ((8-w)*a+w*z) >> 3;
                    }
                    if (!rgba)
                        pixel[3] = 255;
                    else if (m->mode && code == 2)
                        pixel[3] = 0;
                }
        }
    return 1;
}
