// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux sched_attr v1. musl supplies the syscall numbers but not the
 * kernel's structure. Only change the calling thread's utilization hint. */
#ifndef FAJITA_RENDER_HINT_H
#define FAJITA_RENDER_HINT_H
#include <stdint.h>
struct render_attr {
    uint32_t size, policy;
    uint64_t flags;
    int32_t nice;
    uint32_t priority;
    uint64_t runtime, deadline, period;
    uint32_t minimum, maximum;
};
struct render_hint {
    int64_t until;
    uint32_t started, stopped;
    int32_t unavailable;
};
_Static_assert(sizeof(struct render_attr) == 56 && _Alignof(struct render_attr) == 8,
               "Linux sched_attr v1");
_Static_assert(sizeof(struct render_hint) == 24 && _Alignof(struct render_hint) == 8,
               "Rust render hint layout");

typedef int (*render_get_fn)(struct render_attr *);
typedef int (*render_set_fn)(const struct render_attr *);
void render_activity(struct render_hint *, int64_t now, int32_t active, render_get_fn, render_set_fn);
void render_restore(struct render_hint *, render_get_fn, render_set_fn);
#endif
