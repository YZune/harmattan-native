// SPDX-License-Identifier: GPL-2.0-or-later
/* Host fixtures use real application handles and stub the worker callbacks. */
#include <assert.h>
#include "../../../adapters/graphics/egl_objects.h"

static struct fegl_display objects;
static unsigned test_current, next_ctx, next_surface, group_of[64];
static unsigned last_member, last_surface, refuse_switch;

static unsigned current_context(void) { return test_current; }

static int new_context(unsigned share, unsigned *id, unsigned *group_id, unsigned *failure) {
    assert(!*failure && share <= next_ctx && next_ctx + 1 < 64);
    *id = ++next_ctx;
    *group_id = group_of[*id] = share ? group_of[share] : *id + 100;
    return 1;
}
static int drop_context(unsigned id, bool last, unsigned *failure) {
    assert(!*failure && id <= next_ctx && group_of[id]);
    if (last)
        last_member = id;
    group_of[id] = 0;
    return 1;
}
static int new_surface(unsigned w, unsigned h, unsigned window, unsigned *id, unsigned *failure) {
    assert(!*failure && w == 4 && h == 4 && !window);
    *id = ++next_surface;
    return 1;
}
static int drop_surface(unsigned id, unsigned *failure) {
    assert(!*failure && id && id <= next_surface);
    last_surface = id;
    return 1;
}
static int switch_context(unsigned id, unsigned draw, unsigned read, unsigned *failure) {
    assert(id <= next_ctx && draw <= next_surface && read <= next_surface);
    assert(id ? (group_of[id] && draw && read) : (!draw && !read));
    if (refuse_switch) {
        *failure = refuse_switch;
        return 0;
    }
    return 1;
}
static const struct fegl_driver fixture = {
    new_context, drop_context, new_surface, drop_surface, switch_context
};
static unsigned test_context(unsigned share) {
    unsigned code = 0;
    unsigned ctx = fegl_create_context(&objects, &fixture, share, &code);
    assert(ctx && !code);
    return ctx;
}
static unsigned test_surface(void) {
    unsigned i = 0, code = 0;
    unsigned surface = fegl_create_surface(&objects, &fixture, 4, 4, false, &i, &code);
    assert(surface && !code && i < FEGL_SLOTS);
    return surface;
}
static struct fegl_changes test_bind(unsigned ctx, unsigned surface) {
    struct fegl_binding b = {ctx, surface, surface};
    struct fegl_changes result = fegl_bind(&objects, &fixture, test_current, b);
    assert(!result.error);
    test_current = ctx;
    return result;
}
