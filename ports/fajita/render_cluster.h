/* The 6T's CPU capacity attributes are shared by the ARM32 paint
 * adapter and the ARM64 display writer. Only narrow an unrestricted
 * thread. Leave partial masks and unknown topologies to the scheduler. */
#ifndef FAJITA_RENDER_CLUSTER_H
#define FAJITA_RENDER_CLUSTER_H
#include <sched.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "render_cores.h"

static inline unsigned render_cluster(void) {
    int capacity[8] = {0};
    for (unsigned i = 0; i < 8; ++i) {
        char path[80], value[24];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%u/cpu_capacity", i);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0)
            return 0;
        ssize_t n = read(fd, value, sizeof value - 1);
        close(fd);
        if (n <= 0)
            return 0;
        value[n] = 0;
        char *end;
        long v = strtol(value, &end, 10);
        if (end == value || (*end && (*end != '\n' || end[1])) || v <= 0 || v > 1024)
            return 0;
        capacity[i] = (int)v;
    }
    return render_mask(255, capacity);
}

static inline int select_render_cpus(cpu_set_t *saved, unsigned selected) {
    if (!selected || sched_getaffinity(0, sizeof *saved, saved) || CPU_COUNT(saved) != 8)
        return 0;
    cpu_set_t target;
    CPU_ZERO(&target);
    for (unsigned i = 0; i < 8; ++i) {
        if (!CPU_ISSET(i, saved))
            return 0;
        if (selected & (1u << i))
            CPU_SET(i, &target);
    }
    return !sched_setaffinity(0, sizeof target, &target);
}
#endif
