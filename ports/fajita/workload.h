/* Only the two monitored app replays. Synchronize with actual input and
 * framebuffer checks on the bridge thread, independent of USB arrival time. */
#include "performance_counters.h"

static const char *workload;
static long workload_tick;

static void workload_sample(const char *point) {
    long now = frame_us();
    struct perf_core cores[8];
    perf_ticks(cores);
    struct perf_gpu gpu = perf_engine(getpid());
    long total = perf_kib(PERF_ROOT "/proc/meminfo", "MemTotal:");
    long available = perf_kib(PERF_ROOT "/proc/meminfo", "MemAvailable:");
    char line[280];
    int n = snprintf(line, sizeof line, "WORKLOAD %s %s %ld %d %d %ld %ld %ld %ld",
                     workload, point, now, updates, totals.checks, gpu.client, gpu.ns, total, available);
    for (int i = 0; i < 8; ++i) {
        if (n < 0 || (size_t)n >= sizeof line)
            return;
        int len = snprintf(line + n, sizeof line - n, " %ld %ld %ld",
                           cores[i].busy, cores[i].idle, cores[i].wait);
        if (len < 0)
            return;
        n += len;
    }
    if ((size_t)n < sizeof line - 1)
        printf("%s\n", line);
}

static void workload_begin(const char *label, int glide) {
    workload = label;
    /* Keep reads out of the timed Home/lock gestures. */
    workload_tick = glide ? 0 : frame_us() + 1000000;
    workload_sample("begin");
}

static void workload_end(void) {
    if (workload)
        workload_sample("end");
    workload = NULL;
    workload_tick = 0;
}

static void workload_action(const struct test_step *op) {
    /* Identify the first action of each window by its fixed schedule key.
     * The host checks the following shot label for every pair of markers. */
    static const struct { int when; const char *shot; } selected[] = {
        {5100, "unlocked"},
#ifdef DESKTOP_CHECK
        {24500, "contacts"}, {43600, "contact_resume"}, {53400, "grid"},
        {59000, "picture"}, {62100, "next"}, {71600, "guide"},
        {83300, "scrolled"}, {91700, "after_pan"}, {98000, "switcher"},
        {101200, "switch_to_contacts"},
#else
        {8100, "early"}, {13400, "zero"}, {23300, "clock"}, {30200, "notes"},
        {54700, "candidates"}, {65500, "calendar"}, {76200, "fast_resume"},
        {80100, "switcher"}, {85400, "from_event"}, {107200, "music"},
        {115100, "playing"}, {122700, "paused"}, {128400, "menu_playing"},
#endif
    };
    for (unsigned i = 0; i < sizeof selected / sizeof selected[0]; ++i)
        if (op->when == selected[i].when)
            workload_begin(selected[i].shot, op->action == GLIDE);
}
