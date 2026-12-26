// SPDX-License-Identifier: GPL-2.0-or-later
/* Private ARM64 scanout ABI. Borrow initialized 480x854 XRGB rows, or one
 * repeated row with pitch zero. Strides are bytes. The panel is disjoint. */
#ifndef FAJITA_BILINEAR_H
#define FAJITA_BILINEAR_H
#include <stdint.h>

/* Absolute panel coordinates. Return zero outside the viewport. */
uint32_t bilinear_pixel(const unsigned char *src, int32_t pitch, int32_t x, int32_t y);
/* Write just the viewport, including opaque alpha. Leave row padding intact. */
void scale_bilinear(unsigned char *dst, int32_t stride, const unsigned char *src, int32_t pitch);
#endif
