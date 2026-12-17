/* Compare the added ink with the real post-draw pixels. In particular,
 * Qt 4 can omit a large glyph at a transformed size. An unchanged patch
 * or a worse approximation than the untouched background is unsafe. */
static inline bool matches_ink(const unsigned char *before, const unsigned char *after,
                               const unsigned char *high, int width, int height, int pitch) {
    unsigned ink = 0, error = 0;
    for (int y = 0; y < height; ++y, before += pitch, after += pitch, high += width*16) {
        for (int i = 0; i < width*4; i += 4) {
            for (int c = 0; c < 3; ++c) {
                const unsigned char *p = high + 2*i+c;
                int sum = p[0] + p[4] + p[width*8] + p[width*8+4];
                int delta = after[i+c] - before[i+c];
                int diff = after[i+c] - (sum+2)/4;
                ink += delta < 0 ? -delta : delta;
                error += diff < 0 ? -diff : diff;
            }
        }
    }
    return ink && error*4 < ink*3;
}
