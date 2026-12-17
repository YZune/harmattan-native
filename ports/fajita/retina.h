/* Fixed ARM32/ARM64 wire layout. Stored in X order, top left at (0,0). */
#ifndef FAJITA_RETINA_H
#define FAJITA_RETINA_H
#include <stdint.h>
enum { RX = 854, RY = 480, MAX_RUNS = 64, MAX_PIXELS = 480*440 };
enum { RETINA_RESTORED = 16, RETINA_RESTORE_FAILED = 32 };
struct retina_run { uint32_t x, y, w, h, valid; };
struct retina_page {
    uint32_t serial, owner, calls, type, count, width, height, flags;
    struct retina_run runs[MAX_RUNS];
    uint32_t base[RX*RY];
    uint32_t pixels[4*MAX_PIXELS];
};
/* Keep the last finished paint readable until X has consumed its successor. */
struct retina_buffer {
    uint32_t published;
    struct retina_page pages[2];
};
#endif
