// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise structure returns, callbacks and ownership masks from C. */
#include <stddef.h>
#include "egl_driver.h"

int main(void) {
    assert(!fegl_initialized(&objects));
    fegl_initialize(&objects);
    assert(fegl_has_surface_slot(&objects));
    unsigned ctx = test_context(0), peer = test_context(ctx);
    unsigned draw = test_surface(), read = test_surface(), index = 0;
    assert(fegl_surface_token(&objects, read, false, &index) == 2 && index == 1);
    assert(fegl_context_token(&objects, peer) == 2);
    struct fegl_binding split = {ctx, draw, read};
    assert(!fegl_bind(&objects, &fixture, 0, split).error);
    test_current = ctx;
    fegl_select(&objects, ctx, 12);
    fegl_bind_texture(&objects, ctx, 41);
    struct fegl_texture texture = fegl_texture(&objects, ctx);
    assert(texture.group == 101 && texture.name == 41 && !texture.orphan);
    assert(fegl_bound_unit(&objects, ctx, texture) == 12 && fegl_retained(&objects, texture));

    struct fegl_binding next = {peer, read, draw};
    assert(fegl_bind(&objects, &fixture, 0, next).error == 0x3002);
    assert(!fegl_destroy(&objects, &fixture, read, false).surfaces);
    assert(!fegl_surface_token(&objects, read, false, &index));
    assert(fegl_surface_token(&objects, read, true, &index) == 2);
    assert(!fegl_destroy(&objects, &fixture, ctx, true).contexts);
    next.draw = draw;
    refuse_switch = 0x3003;
    assert(fegl_bind(&objects, &fixture, ctx, next).error == refuse_switch);
    struct fegl_binding b = fegl_binding(&objects, current_context());
    assert(b.context == ctx && b.draw == draw && b.read == read);
    assert(!last_surface && !last_member);
    refuse_switch = 0;
    struct fegl_changes result = test_bind(peer, draw);
    assert(result.surfaces == 2 && result.contexts == 1 && !result.finish);
    assert(last_surface == 2 && !last_member && fegl_retained(&objects, texture));
    assert(!fegl_unit(&objects, peer) && !fegl_texture(&objects, peer).name);
    assert(!fegl_terminate(&objects, &fixture).finish && fegl_closing(&objects));
    result = test_bind(0, 0);
    assert(result.surfaces == 1 && result.contexts == 2 && result.finish);
    assert(last_surface == 1 && last_member == 2 && !fegl_retained(&objects, texture));
    assert(!fegl_closing(&objects) && !fegl_drain(&objects, &fixture).finish);

    struct fegl_images *images = NULL;
    struct fegl_links *links = NULL;
    uint32_t next_id = UINT32_MAX;
    struct fegl_import image = {.pixmap = 27, .source = DIRECT_BACKING};
    assert(fegl_image_reserve(&images));
    assert(fegl_image_publish(&images, &next_id, image) == UINT32_MAX && !next_id);
    assert(fegl_link(&images, &links, UINT32_MAX, texture, 31, NULL));
    assert(fegl_defer(&images, 27));
    assert(!fegl_image_put(&images, UINT32_MAX, true) && !fegl_lookup(&images, UINT32_MAX).id);
    assert(!fegl_link(&images, &links, UINT32_MAX, texture, 32, NULL));
    struct fegl_sample sample = fegl_reap(&links, &objects);
    assert(!links && sample.damage == 31 && sample.image.id == UINT32_MAX);
    assert(fegl_image_put(&images, sample.image.id, false) == 27 && !images);
    assert(!fegl_image_put(&images, sample.image.id, false));
    assert(fegl_image_reserve(&images));
    assert(!fegl_image_publish(&images, &next_id, image) && !images);
    return 0;
}
