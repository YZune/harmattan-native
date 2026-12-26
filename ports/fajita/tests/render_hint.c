// SPDX-License-Identifier: GPL-2.0-or-later
#include <assert.h>
#include "../render_hint.h"

static struct render_attr current;
static unsigned reads, writes;
static int fail;

static int fetch(struct render_attr *attr) {
    ++reads;
    *attr = current;
    return fail == 1;
}

static int apply(const struct render_attr *attr) {
    ++writes;
    assert(attr->flags == 0x38 && !attr->policy && attr->nice == 5);
    assert(attr->maximum == current.maximum && attr->runtime == current.runtime);
    assert(attr->minimum == (current.minimum ? UINT32_MAX : 768));
    if (fail == 2)
        return 1;
    current.minimum = attr->minimum == UINT32_MAX ? 0 : attr->minimum;
    return 0;
}

int main(void) {
    struct render_attr normal = {.size = 56, .maximum = 1024, .nice = 5, .runtime = 5000};
    struct render_hint h = {0};
    current = normal;
    render_activity(&h, 10, 0, fetch, apply);
    assert(!reads && !writes);
    for (long t = 20; t <= 800; ++t)
        render_activity(&h, t, 1, fetch, apply);
    render_activity(&h, 959, 0, fetch, apply);
    assert(reads == 1 && writes == 1 && current.minimum == 768);
    render_activity(&h, 960, 0, fetch, apply);
    assert(h.started == 1 && h.stopped == 1 && !current.minimum);
    render_activity(&h, 961, 1, fetch, apply);
    current.minimum = 512;
    render_activity(&h, h.until, 0, fetch, apply);
    assert(h.unavailable && current.minimum == 512 && writes == 3);

    h = (struct render_hint){0};
    current = normal;
    reads = writes = 0;
    render_activity(&h, 100, 1, fetch, apply);
    render_restore(&h, fetch, apply);
    render_restore(&h, fetch, apply);
    assert(h.started == 1 && h.stopped == 1 && !h.unavailable);
    assert(!current.minimum && reads == 2 && writes == 2);

    for (int i = 0; i < 7; ++i) {
        h = (struct render_hint){0};
        current = normal;
        reads = writes = 0;
        fail = 0;
        if (i == 0) current.size = 48;
        if (i == 1) current.policy = 1;
        if (i == 2) current.minimum = 128;
        if (i == 3) current.maximum = 512;
        if (i == 4) current.flags = 1;
        if (i >= 5) fail = i - 4;
        render_activity(&h, 100, 1, fetch, apply);
        render_activity(&h, 130, 1, fetch, apply);
        assert(h.unavailable && !h.started && reads == 1 && writes == (fail == 2));
    }
}
