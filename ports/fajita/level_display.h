/* Logical CPU reference for the indicator in compose.comp. */
static inline void level_display(unsigned char *pixels, int pitch, int level, unsigned opacity) {
    if (level < 0 || level > 5)
        return;
    for (int y = 0; y < 62; y++) {
        unsigned *row = (unsigned *)(pixels + pitch*(y+64));
        int dy = abs(y-31);
        for (int x = 0; x < 244; x++) {
            int corner = abs(x-122) - 104, vertical = dy - 13;
            if (corner > 0 && vertical > 0 && corner*corner + vertical*vertical > 324)
                continue;
            unsigned color = 0x16242d;
            if ((x >= 20 && x < 30 && dy < 7) || (x >= 29 && x < 42 && dy < x-23))
                color = 0xffffff;
            if (!level && x >= 48 && x <= 58 && abs(dy-abs(x-53)) <= 1)
                color = 0xffad75;
            if (x >= 69 && x < 224 && (x-69)%31 < 26 && dy < 9)
                color = (x-69)/31 < level ? 0x39c5ff : 0x52646d;
            unsigned pixel = 0xff000000;
            for (int shift = 0; shift <= 16; shift += 8) {
                unsigned fg = (color >> shift) & 255, bg = (row[x+118] >> shift) & 255;
                pixel |= ((fg * opacity + bg * (255 - opacity) + 127) / 255) << shift;
            }
            row[x+118] = pixel;
        }
    }
}
