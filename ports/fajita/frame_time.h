/* Time completed writes of changed frames, not X polls or panel refreshes.
 * Only the fixed, isolated replay reports a cadence. Idle time and screenshot
 * encoding make an average across an interactive session meaningless. */
#include <stdbool.h>

struct frame_times {
    long started, scaling, submitted;
    long waited, writing, finished;
};
struct frame_totals {
    long source_us, scale_us, write_us, check_us, wait_us, block_us;
    long written;
    int checks;
    long age_us;
    unsigned live, overlap;
    long max_age;
};
_Static_assert(sizeof(long) == 8 && sizeof(struct frame_times) == 48 &&
               sizeof(struct frame_totals) == 88 && _Alignof(struct frame_totals) == 8,
               "Rust scanout timing layout");
long scanout_record(struct frame_totals *, long *last_write, const struct frame_times *,
                    long bytes, bool checked, bool gpu);

static struct frame_totals totals;
static long last_write;
static unsigned peak;

static long frame_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000L + t.tv_nsec / 1000;
}

#ifdef UI_CHECK
static struct {
    const char *name;
    struct frame_totals start;
    long first, last, when;
    int pulses;
    int count, slow;
#ifdef PROBE_RASTER
    int doubled;
#endif
    int histogram[101];
    int age[101];
} motion;

/* Read the same command-mode encoder counter as the panel report.
 * Its interrupts are not a count of distinct visible frames. */
static int dpu_pulses(void) {
    for (int i = 0; i < 2; ++i) {
        char name[96], buf[196];
        int intf, wb, vsync;
        snprintf(name, sizeof name, "/sys/kernel/debug/dri/0/encoder-%d/status", i);
        if (!get(name, buf, sizeof buf) &&
            sscanf(buf, "intf:%d wb:%d vsync:%d", &intf, &wb, &vsync) == 3 && intf >= 0 && wb < 0)
            return vsync;
    }
    return -1;
}

static void begin_motion(const char *name) {
    memset(&motion, 0, sizeof motion);
    motion.start = totals;
    motion.name = name;
    motion.pulses = dpu_pulses();
    motion.when = frame_us();
}

static void sample_motion(long now, long age) {
    if (!motion.name)
        return;
    if (age) {
        long ms = (age + 999) / 1000;
        ++motion.age[ms < 100 ? ms : 100];
    }
    if (!motion.count++)
        motion.first = now;
    else {
        long gap = now - motion.last;
        long ms = (gap + 999) / 1000;
        ++motion.histogram[ms < 100 ? ms : 100];
        motion.slow += gap > 25000;
    }
    motion.last = now;
}

static void end_motion(void) {
    int pulses = dpu_pulses();
#ifdef PROBE_RASTER
    int raster = !strcmp(motion.name, "settings");
#else
    int raster = 0;
#endif
    if (!raster && motion.pulses >= 0 && pulses >= motion.pulses)
        printf("GPU encoder=%s vsync=%d window_us=%ld\n", motion.name, pulses - motion.pulses,
               frame_us() - motion.when);
    int n = 0, p95 = 0;
    for (; p95 <= 100; ++p95) {
        n += motion.histogram[p95];
        if (100 * n >= 95 * (motion.count - 1))
            break;
    }
#ifdef PROBE_RASTER
    if (raster) {
        printf("WM raster_scroll frames=%d doubled=%d span_us=%ld p95_ms=%d over_25ms=%d\n",
               motion.count, motion.doubled, motion.last-motion.first, p95, motion.slow);
        motion.name = NULL;
        return;
    }
#endif
    printf("GPU motion=%s frames=%d span_us=%ld p95_ms=%d over_25ms=%d"
           " source_us=%ld scale_us=%ld write_us=%ld check_us=%ld\n",
           motion.name, motion.count, motion.last - motion.first, p95, motion.slow,
           totals.source_us - motion.start.source_us, totals.scale_us - motion.start.scale_us,
           totals.write_us - motion.start.write_us, totals.check_us - motion.start.check_us);
    n = 0;
    for (p95 = 0; p95 <= 100; ++p95) {
        n += motion.age[p95];
        if (100u * n >= 95u * (totals.live - motion.start.live))
            break;
    }
    printf("GPU queue=%s live=%u overlap=%u age_us=%ld p95_ms=%d wait_us=%ld block_us=%ld\n",
           motion.name, totals.live - motion.start.live, totals.overlap - motion.start.overlap,
           totals.age_us - motion.start.age_us, p95, totals.wait_us - motion.start.wait_us,
           totals.block_us - motion.start.block_us);
    motion.name = NULL;
}
#endif

static void report_times(void) {
    printf("GPU queue=all slots=2 peak=%u live=%u overlap=%u age_us=%ld max_us=%ld wait_us=%ld block_us=%ld\n",
           peak, totals.live, totals.overlap, totals.age_us, totals.max_age, totals.wait_us, totals.block_us);
    printf("GPU source_us=%ld scale_us=%ld write_us=%ld check_us=%ld checks=%d written=%ld\n",
           totals.source_us, totals.scale_us, totals.write_us, totals.check_us,
           totals.checks, totals.written);
}
