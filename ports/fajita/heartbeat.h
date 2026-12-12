/* Scheduling side of the PR1.3 libiphb wait protocol. All times in ms.
 * Implement deadlines on an awake kernel without relying on an OMAP timer.
 * Equal, nonzero bounds denote a shared slot on the wall clock. */
#ifndef FAJITA_HEARTBEAT_H
#define FAJITA_HEARTBEAT_H
#include <stdint.h>

struct wait_window {
    int64_t start, earliest, deadline;
};
static inline int schedule(struct wait_window *w, unsigned low, unsigned high, int64_t steady,
                           int64_t wall) {
    if (low > high || high > 65535 || steady < 0 || wall < 0)
        return 0;
    w->start = steady;
    w->earliest = steady + low * 1000;
    w->deadline = high ? steady + high * 1000 : 0;
    if (high && high == low) {
        w->deadline -= wall % (high * 1000);
        w->earliest = w->deadline;
    }
    return 1;
}

static inline int ready_to_wake(const struct wait_window *w, int64_t steady, int another_due) {
    return w->deadline && (steady >= w->deadline || (another_due && steady >= w->earliest));
}
#endif
