// SPDX-License-Identifier: GPL-2.0-or-later
/* Only the producer changes this pointer. A mapped input is coherent,
 * complete after rotation, and read-only to the scaler. It stays valid
 * even if a later submission fails and recovery uses the CPU. */
_Alignas(16) static uint32_t saved_pixels[SURFACE_BYTES / 4];
static unsigned char *const saved_source = (unsigned char *)saved_pixels;
static const unsigned char *previous = (const unsigned char *)saved_pixels;

static void preserve_source(void) {
    if (previous != saved_source) {
        memcpy(saved_source, previous, SURFACE_BYTES);
        previous = saved_source;
    }
}

static inline struct rows remember_source(const unsigned char *pixels, int pitch, int repaint,
                                   const void *target) {
    if (pixels == target && pitch == WIDTH * 4) {
        struct rows rows = packed_damage(previous, pixels, repaint);
        /* No damage means the ring will not advance. Leave its free input
         * available for the next rotation, including rejected exposures. */
        if (rows.end > rows.begin)
            previous = pixels;
        return rows;
    }
    /* Blanking, padded sources and recovery need a writable packed copy. */
    preserve_source();
    return update_rows(saved_source, pixels, pitch, repaint);
}
