// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise structure returns, callbacks and ownership masks from C. */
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

    struct fegl_image image = {0};
    uint32_t id = UINT32_MAX;
    assert(fegl_image_publish(&image, &id) == UINT32_MAX && !id);
    assert(fegl_image_retain(&image) && image.siblings == 1);
    fegl_image_defer(&image);
    assert(fegl_image_release(&image, true) == FEGL_KEEP && !image.handle);
    assert(fegl_image_release(&image, false) == FEGL_FREE_PIXMAP);
    assert(fegl_image_release(&image, false) == FEGL_KEEP);
    assert(!fegl_image_publish(&image, &id));
    return 0;
}
