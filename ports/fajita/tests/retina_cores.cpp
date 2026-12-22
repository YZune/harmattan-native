// Exercise the exact scope guard without changing the test runner's affinity.
#include <cassert>
#include <fcntl.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "../retina.h"

static unsigned mask = 255, calls, reads;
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
    ++reads;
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

// The scanout thread keeps the selected cluster for its lifetime. Its
// caller may already have set a narrower mask, even on an eight-CPU host.
static void writer() {
    unsigned saved;
    unsigned fast = render_cluster();
    assert(fast == 240);
    mask = 0x1fe;
    assert(!select_render_cpus(&saved, fast) && mask == 0x1fe && !calls);
    mask = 240;
    assert(!select_render_cpus(&saved, fast) && mask == 240 && !calls);
    mask = 255;
    assert(select_render_cpus(&saved, fast) && saved == 255 && mask == 240 && calls == 1);
    assert(!select_render_cpus(&saved, fast) && mask == 240 && calls == 1);
    mask = 255;
    calls = reads = 0;
}

int main(int argc, char **) {
    unsigned flags = 7;
    for (int doubled = 0; doubled < 2; ++doubled) {
        assert(RasterCores::viewportScope(false, doubled, true, true) == RasterCores::Cluster);
        assert(RasterCores::viewportScope(false, doubled, true, false) == RasterCores::Unchanged);
        assert(RasterCores::viewportScope(false, doubled, false, true) == RasterCores::Unchanged);
        assert(RasterCores::viewportScope(true, doubled, true, true) ==
               (doubled ? RasterCores::Single : RasterCores::Cluster));
    }
    missing = argc > 1;
    if (missing) {
        paint(flags, 255);
        assert(!calls && flags == 7);
        return 0;
    }
    writer();
    {
        RasterCores disabled(flags, RasterCores::Unchanged);
        assert(mask == 255 && !calls && !reads);
    }
    mask = 16;
    paint(flags, 16);
    mask = 240;
    paint(flags, 240);
    assert(!calls && flags == 7);
    mask = 255;
    refused = true;
    paint(flags, 255);
    assert(calls == 1 && flags == 7);
    refused = false;
    {
        RasterCores frame(flags, RasterCores::Cluster);
        assert(calls == 2 && mask == 240);
        for (int i = 0; i < 10; ++i)
            paint(flags, 240);
        assert(calls == 2 && mask == 240 && flags == 7);
    }
    assert(calls == 3 && mask == 255 && flags == (7 | RETINA_RESTORED));
    flags = 7;
    {
        RasterCores high(flags, RasterCores::Single);
        assert(calls == 4 && mask == 128);
        paint(flags, 128);
        assert(calls == 4 && flags == 7);
    }
    assert(calls == 5 && mask == 255 && flags == (7 | RETINA_RESTORED));
    mask = 16;
    {
        RasterCores restricted(flags, RasterCores::Single);
        assert(calls == 5 && mask == 16);
    }
    assert(calls == 5 && mask == 16);
    mask = 255;
    bad_restore = true;
    paint(flags, 240);
    assert(calls == 7 && (flags & RETINA_RESTORE_FAILED));
}
