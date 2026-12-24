/* Encode only the exact 1080x2340 RGB framebuffer readback from our viewer. */
#include "capture_limits.h"
#ifndef FRAME_DIR
#define FRAME_DIR "/tmp"
#endif
extern int compress2(unsigned char *, unsigned long *, const unsigned char *, unsigned long, int);
extern unsigned long crc32(unsigned long, const unsigned char *, unsigned);
extern int rename(const char *, const char *);
static void be32(unsigned char *b, unsigned val) {
    for (int i = 0; i < 4; i++)
        b[i] = (val >> (24 - 8 * i)) & 255;
}
static int capture(int id) {
    static unsigned char rgb[(1 + W * 3) * H], packet[FRAME_BYTES_LIMIT];
    if (id < 0 || id >= FRAME_COUNT_LIMIT)
        return 0;
    unsigned char *q = rgb;
    for (int y = 0; y < H; y++) {
        *q++ = 0;
        const unsigned char *px = back + y * stride;
        for (int x = 0; x < W; x++, px += 4) {
            *q++ = px[2];
            *q++ = px[1];
            *q++ = px[0];
        }
    }
    memcpy(packet, "\211PNG\r\n\032\n", 8);
    be32(packet + 8, 13);
    memcpy(packet + 12, "IHDR", 4);
    be32(packet + 16, W);
    be32(packet + 20, H);
    packet[24] = 8;
    packet[25] = 2;
    be32(packet + 29, crc32(0, packet + 12, 17));
    memcpy(packet + 37, "IDAT", 4);
    unsigned long n = sizeof packet - 64;
    if (compress2(packet + 41, &n, rgb, sizeof rgb, 3))
        return 0;
    be32(packet + 33, n);
    be32(packet + 41 + n, crc32(0, packet + 37, 4 + n));
#ifdef WITH_BILINEAR
    /* IDAT is still the exact active KMS page. The original logical pixels
     * cannot be recovered by picking a sample from an interpolated page.
     * Carry them separately in a private ancillary chunk for verification. */
    q = rgb;
    for (int i = 0; i < WIDTH*HEIGHT; ++i) {
        *q++ = previous[4*i+2];
        *q++ = previous[4*i+1];
        *q++ = previous[4*i];
    }
    if (n + 69 >= sizeof packet)
        return 0;
    unsigned long logical = sizeof packet - n - 69;
    memcpy(packet + 49 + n, "faXt", 4);
    if (compress2(packet + 53 + n, &logical, rgb, WIDTH*HEIGHT*3, 1))
        return 0;
    be32(packet + 45 + n, logical);
    be32(packet + 53 + n + logical, crc32(0, packet + 49 + n, logical + 4));
    n += logical + 12;
#endif
    be32(packet + 45 + n, 0);
    memcpy(packet + 49 + n, "IEND", 4);
    be32(packet + 53 + n, crc32(0, packet + 49 + n, 4));
    char path[40];
    snprintf(path, sizeof path, FRAME_DIR "/screen%d", id);
    int f = open(FRAME_DIR "/encoding", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (f >= 0) {
        int ok = write(f, packet, n + 57) == (int)n + 57;
        close(f);
        if (ok)
            return rename(FRAME_DIR "/encoding", path) == 0;
    }
    return 0;
}
