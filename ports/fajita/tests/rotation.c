// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise both paths on changing pixels. Reuse the old destination at
 * once so that a late worker would overwrite the next reference. */
#include <assert.h>
#include <string.h>
#include "../rotate.h"
#include "../../../adapters/graphics/screen_wire.h"
enum { HEIGHT = 854, WIDTH = 480, PITCH = SCREEN_RASTER_PITCH / 4 };
#include "../screen_rotation.h"

int main(void) {
    static uint32_t root[PITCH * WIDTH], packed[HEIGHT * WIDTH];
    static uint32_t reference[HEIGHT * WIDTH], buffers[2][HEIGHT * WIDTH];
    copy_pool.root = root; /* No worker available for the first update. */
    for (unsigned pass = 0; pass < 64; ++pass) {
        if (pass == 1) {
            open_rotation(&copy_pool, root);
            assert(copy_pool.started);
        }
        uint32_t *audit = buffers[pass % 2];
        for (int y = 0; y < WIDTH; ++y) {
            for (int x = 0; x < HEIGHT; ++x) {
                uint32_t pixel = (pass * 0x9e3779b9u) ^ (y * HEIGHT + x);
                packed[y * HEIGHT + x] = root[y * PITCH + x] = pixel;
            }
        }
        rotate_screen(reference, packed);
        rotate_root(&copy_pool, audit);
        memset(root, 0, sizeof root);
        assert(!memcmp(audit, reference, sizeof reference));
        for (int y = 0; y < HEIGHT; ++y)
            for (int x = 0; x < WIDTH; ++x)
                assert(audit[y * WIDTH + x] == packed[(WIDTH - 1 - x) * HEIGHT + y]);
        memset(audit, 0xa5, sizeof reference);
    }
    close_rotation(&copy_pool);
    assert(!copy_pool.started && !copy_pool.audit && !copy_pool.root);
    return 0;
}
