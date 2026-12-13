/* Only the two monitored app replays. Synchronize with actual input and
 * framebuffer checks on the bridge thread, independent of USB arrival time. */
#include "performance_counters.h"

static const char *workload;
static long workload_tick;
#ifdef WITH_THREADS
#include "thread_counters.h"
static enum role workload_target;

/* Measure only leaders here. PID 1 samples workers independently so a
 * timed drag never has to enumerate task directories between frames. */
static void workload_threads(long now) {
    char buf[96];
    int known[5] = {0};
    if (get("/run/thread-pids", buf, sizeof buf) ||
        sscanf(buf, "%d %d %d %d %d", known, known+1, known+2, known+3, known+4) != 5 ||
        known[TH_BRIDGE] != getpid())
        return;
    int count = 0;
    for (int i = 0; i < THREAD_ROLES; ++i) {
        if ((i == TH_PLAYER && workload_target != MUSIC_APP && strcmp(workload, "menu_playing")) ||
            (i == TH_IME && strcmp(workload, "candidates")) ||
            (i >= TH_FIRST_APP && strcmp(name_of[workload_target], strrchr(thread_exe[i], '/')+1)))
            continue;
        int pid = thread_pid(i, known);
        int dir = thread_open(pid);
        if (dir < 0)
            continue;
        struct thread_stat s = {0}, group = {0};
        if (thread_read(dir, pid, &s) && thread_stat_read(dir, &group) && s.born == group.born) {
            printf("TASK %ld %d %d %ld %ld %ld %ld %ld\n",
                   now, i, pid, s.born, group.cpu, s.run, s.queue, s.slices);
            ++count;
        }
        close(dir);
    }
    printf("STAGES %ld %d %ld %ld %ld %ld %ld %ld\n", now, count, x_read_us, totals.wait_us,
           totals.scale_us, totals.write_us, totals.block_us, frame_us()-now);
}
#endif

static void workload_sample(const char *point) {
    if (!retire_frames(0))
        ++errors;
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
#ifdef WITH_THREADS
    workload_threads(now);
#endif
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
        if (op->when == selected[i].when) {
#ifdef WITH_THREADS
            workload_target = op->action == LAUNCH ? (enum role)op->dx : front;
#endif
            workload_begin(selected[i].shot, op->action == GLIDE);
        }
}
