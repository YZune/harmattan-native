// Exercise the exact scope guard without changing the test runner's affinity.
#include <cassert>
#include <fcntl.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "../retina.h"

static unsigned mask = 255, calls;
static bool refused, bad_restore, missing;
static int open_capacity(const char *path, int) {
    int cpu;
    assert(sscanf(path, "/sys/devices/system/cpu/cpu%d/cpu_capacity", &cpu) == 1);
    return missing ? -1 : cpu;
}
static int read_capacity(int cpu, char *value, size_t length) {
    return snprintf(value, length, "%d\n", cpu < 4 ? 407 : 1024);
}
static int get_mask(int pid, size_t, unsigned *current) {
    assert(pid == 0);
    *current = mask;
    return 0;
}
static int set_mask(int pid, size_t, const unsigned *target) {
    assert(pid == 0);
    ++calls;
    if (refused)
        return -1;
    mask = bad_restore && *target == 255 ? 240 : *target;
    return 0;
}

#define open open_capacity
#define read read_capacity
#define close(fd) ((void)(fd))
#define sched_getaffinity get_mask
#define sched_setaffinity set_mask
#define cpu_set_t unsigned
#undef CPU_COUNT
#undef CPU_EQUAL
#undef CPU_ZERO
#undef CPU_ISSET
#undef CPU_SET
#define CPU_COUNT(p) __builtin_popcount(*(p))
#define CPU_EQUAL(a,b) (*(a) == *(b))
#define CPU_ZERO(p) (*(p) = 0)
#define CPU_ISSET(i,p) (*(p) & (1u << (i)))
#define CPU_SET(i,p) (*(p) |= 1u << (i))
#include "../retina_cores.h"

static void paint(unsigned &flags, unsigned expected) {
    RasterCores scope(flags);
    assert(mask == expected);
}

int main(int argc, char **) {
    unsigned flags = 7;
    missing = argc > 1;
    if (missing) {
        paint(flags, 255);
        assert(!calls && flags == 7);
        return 0;
    }
    mask = 16;
    paint(flags, 16);
    assert(!calls && flags == 7);
    mask = 255;
    refused = true;
    paint(flags, 255);
    assert(calls == 1 && flags == 7);
    refused = false;
    paint(flags, 240);
    assert(calls == 3 && mask == 255 && flags == (7 | RETINA_RESTORED));
    bad_restore = true;
    paint(flags, 240);
    assert(calls == 5 && (flags & RETINA_RESTORE_FAILED));
}
