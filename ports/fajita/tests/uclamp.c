// SPDX-License-Identifier: GPL-2.0-or-later
/* Exercise the production C binding as well as the governor. Only the
 * file descriptors are simulated. No host cgroup is opened. */
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

static const char *paths[] = {
    "/sys/fs/cgroup/ui/cpu.uclamp.min",
    "/sys/fs/cgroup/fg/cpu.uclamp.min",
    "/sys/fs/cgroup/apps/cpu.uclamp.min",
};
static int writes, fail_at, fail_reset, resets[3];

static int mock_open(const char *path, int flags, ...) {
    assert(flags & O_WRONLY);
    for (int i = 0; i < 3; ++i)
        if (!strcmp(path, paths[i]))
            return i;
    assert(0);
    return -1;
}

static ssize_t mock_write(int group, const void *data, size_t size) {
    assert(group >= 0 && group < 3);
    ++writes;
    if (size == 1 && !memcmp(data, "0", 1)) {
        ++resets[group];
        /* A spurious second reset must never turn success into unknown. */
        if (resets[group] > 1 || group == fail_reset)
            return -1;
    } else {
        assert(writes == group + 1);
        if (group == fail_at)
            return -1;
    }
    return (ssize_t)size;
}

#define open mock_open
#define write mock_write
#define close(fd) ((void)(fd))
#include "../boost_sys.h"
#undef close
#undef write
#undef open

static int32_t busy(void *ctx, uint64_t *out) {
    (void)ctx;
    *out = 20000;
    return 1;
}

int main(void) {
    const struct boost_ops ops = {.set_uclamp = boost_sys_uclamp, .read_apps_usage_us = busy};
    const struct boost_inputs launch = {.has_release = 1, .last_release_ms = 100};
    for (fail_at = -1; fail_at < 3; ++fail_at) {
        for (int reset = -1; reset < 3; ++reset) {
            fail_reset = reset;
            struct boost_state s = {.busy_primed = 1, .last_busy_ms = 100};
            writes = 0;
            memset(resets, 0, sizeof resets);
            boost_step(&s, 200, &launch, &ops);
            if (fail_at == -1) {
                assert(writes == 3 && !s.errors && !s.off && s.uclamp_applied == BOOST_LAUNCH);
                continue;
            }
            assert(writes == fail_at + 4 && s.errors == 1 && s.off == BOOST_OFF_UCLAMP);
            assert(resets[0] == 1 && resets[1] == 1 && resets[2] == 1);
            assert(s.uclamp_applied == (fail_reset < 0 ? BOOST_IDLE : -1));
            boost_step(&s, 201, &launch, &ops);
            assert(writes == fail_at + 4);
            /* A subsequent idle request retries only an uncertain restore. */
            fail_reset = -1;
            memset(resets, 0, sizeof resets);
            boost_restore_idle(&s, 300, &ops);
            assert(s.uclamp_applied == BOOST_IDLE);
            assert(writes == fail_at + 4 + (reset < 0 ? 0 : 3));
        }
    }
}
