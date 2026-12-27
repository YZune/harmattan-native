// SPDX-License-Identifier: GPL-2.0-or-later
/* A previous flip may finish between the action and the counter snapshot. */
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

#define PERF_ROOT "."
static long clock_us = 10000000, drain_us;
static int errors, updates;
static struct { int checks; } totals;
enum { GLIDE };
struct test_step { int when, action; };

static long frame_us(void) { return clock_us; }

static int retire_frames(unsigned keep) {
    assert(keep == 0);
    clock_us += drain_us;
    drain_us = 0;
    return 1;
}

#include "../workload.h"

int main(void) {
    workload_action(&(struct test_step){5100, GLIDE});
    assert(workload && !workload_tick);
    workload_end();
    for (long wait = 0; wait <= 34000; wait += 1000) {
        drain_us = wait;
        workload_begin("test", 0);
        assert(workload_tick == clock_us + 1000000);
        clock_us = workload_tick;
        workload_sample("first");
        clock_us += 500000;
        workload_end();
        assert(!workload_tick && !workload && !errors);
    }
    return 0;
}
