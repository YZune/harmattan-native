// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux sched_attr v1. musl supplies the syscall numbers but not the
 * kernel's structure. Only change the calling thread's utilization hint. */
#include <stdint.h>
struct render_attr {
    uint32_t size, policy;
    uint64_t flags;
    int32_t nice;
    uint32_t priority;
    uint64_t runtime, deadline, period;
    uint32_t minimum, maximum;
};
_Static_assert(sizeof(struct render_attr) == 56, "sched_attr v1");

struct render_hint {
    long until;
    unsigned started, stopped;
    int unavailable;
};

/* A running display reader shares its frequency domain with the X server.
 * Ask schedutil for headroom during bursts, leaving policy, affinity, maximum
 * utilization and thermal limits under kernel control. Never replace an
 * inherited minimum or compete with a change made by another scheduler. */
static void render_activity(struct render_hint *hint, long now, int active,
                            int (*get)(struct render_attr *), int (*set)(const struct render_attr *)) {
    enum { KEEP_ALL = 0x18, UTIL_MIN = 0x20, CAPACITY = 768 };
    if (hint->unavailable)
        return;
    if (active)
        hint->until = now + 160;
    int want = now < hint->until;
    if (want == (hint->started != hint->stopped))
        return;
    struct render_attr attr = {0};
    if (get(&attr) || attr.size != sizeof attr || attr.policy || attr.flags ||
        attr.minimum != (want ? 0 : CAPACITY) || attr.maximum < CAPACITY) {
        hint->unavailable = 1;
        return;
    }
    attr.flags = KEEP_ALL | UTIL_MIN;
    attr.minimum = want ? CAPACITY : UINT32_MAX; /* Restore the kernel default. */
    if (set(&attr))
        hint->unavailable = 1;
    else if (want)
        ++hint->started;
    else
        ++hint->stopped;
}
