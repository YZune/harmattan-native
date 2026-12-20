#include <sched.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "render_cores.h"

// The original X server and compositor already use these four cores.
// Restrict only the calling thread for the duration of one paint or
// one extra glyph pass. A nested guard sees the restricted mask.
// Keep restricted masks (in particular Phone's single CPU) untouched.
class RasterCores {
    unsigned &flags;
    cpu_set_t saved;
    bool changed;

    static unsigned mask() {
        int capacity[8] = {};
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

public:
    enum Scope { Unchanged, Cluster, Single };
    explicit RasterCores(unsigned &status, Scope scope = Cluster) : flags(status), changed(false) {
        if (scope == Unchanged)
            return;
        static const unsigned fast = mask();
        if (!fast || sched_getaffinity(0, sizeof saved, &saved) || CPU_COUNT(&saved) != 8)
            return;
        // Keep successive full 2x Settings paints on the same fast core.
        // Use the last one, leaving the first available for Phone.
        unsigned selected = fast;
        if (scope == Single)
            while (selected & (selected - 1))
                selected &= selected - 1;
        cpu_set_t target;
        CPU_ZERO(&target);
        for (unsigned i = 0; i < 8; ++i) {
            if (!CPU_ISSET(i, &saved))
                return;
            if (selected & (1u << i))
                CPU_SET(i, &target);
        }
        changed = !sched_setaffinity(0, sizeof target, &target);
    }
    ~RasterCores() {
        if (!changed)
            return;
        cpu_set_t current;
        if (sched_setaffinity(0, sizeof saved, &saved) ||
            sched_getaffinity(0, sizeof current, &current) || !CPU_EQUAL(&current, &saved))
            flags |= RETINA_RESTORE_FAILED;
        else
            flags |= RETINA_RESTORED;
    }
};
