/* Compare a grid on the actual X11 frame and the corresponding portrait
 * input to scanout. Keep only relative times and hashes in the report. */
static unsigned startup_grid(const XImage *im, int portrait) {
    if (im->bits_per_pixel != 32 || im->width != (portrait ? 480 : 854) ||
        im->height != (portrait ? 854 : 480))
        return 0;
    unsigned hash = 2166136261u;
    for (int y = 0; y < 480; y += 8)
        for (int x = 0; x < 854; x += 8) {
            int row = portrait ? x : y;
            int col = portrait ? 479-y : x;
            unsigned pixel = ((const unsigned *)(im->data + row*im->bytes_per_line))[col];
            hash = (hash ^ (pixel & 0xffffff)) * 16777619u;
        }
    return hash;
}
