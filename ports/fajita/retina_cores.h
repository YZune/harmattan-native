#include "render_cluster.h"

// The original X server and compositor already use these four cores.
// Restrict only the calling thread for the duration of one paint or
// one extra glyph pass. A nested guard sees the restricted mask.
// Keep restricted masks (in particular Phone's single CPU) untouched.
class RasterCores {
    unsigned &flags;
    cpu_set_t saved;
    bool changed;

public:
    enum Scope { Unchanged, Cluster, Single };
    // Full-screen translucent overlays repaint the dimmer and its contents
    // together. A single slow paint can span the steep part of the slide.
    // Only doubled Settings paints use the single-core pixmap cache.
    static Scope viewportScope(bool settings, bool doubled, bool translucent, bool fullUpdate) {
        if (settings)
            return doubled ? Single : Cluster;
        return translucent && fullUpdate ? Cluster : Unchanged;
    }

    explicit RasterCores(unsigned &status, Scope scope = Cluster) : flags(status), changed(false) {
        if (scope == Unchanged)
            return;
        static const unsigned fast = render_cluster();
        // Keep successive full 2x Settings paints on the same fast core.
        // Use the last one, leaving the first available for Phone.
        unsigned selected = fast;
        if (scope == Single)
            while (selected & (selected - 1))
                selected &= selected - 1;
        changed = select_render_cpus(&saved, selected);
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
