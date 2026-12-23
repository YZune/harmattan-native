/* Paired offline desktop only. PID 1 samples its own known children, never
 * app arguments, names, mappings or input. All times use the device clock. */
#include <stdint.h>
#include "performance_counters.h"
#ifdef WITH_THREADS
#include "thread_samples.h"
#define PERF_VERSION "2"
#define PERF_SIZE 4096
#else
#define PERF_VERSION "1"
#define PERF_SIZE 1024
#endif

static long perf_frequency(const char *path) {
    char value[32];
    int hz;
    return !get(path, value, sizeof value) && number(value, &hz) && hz > 0 ? hz : -1;
}

static unsigned perf_count;
static uint32_t perf_crc = UINT32_MAX;
static int perf_screen = -1;

/* Last acknowledged lock state from the existing display log. */
static void performance_screen(const char *line) {
    if (!strncmp(line, "LOCK visible=0 ", 15))
        perf_screen = 0;
    else if (!strncmp(line, "LOCK visible=1 ", 15) || !strcmp(line, "STANDBY visible=0\n"))
        perf_screen = 1;
    else if (!strcmp(line, "STANDBY visible=1\n"))
        perf_screen = 2;
}

static void performance_poll(int port_fd, int home, int xserver, int display, int ui) {
    static long next;
    long now = ms();
    if (now < next)
        return;
    next = now + 1000;
    struct perf_core cores[8];
    perf_ticks(cores);
    char row[PERF_SIZE], path[128];
    int n = snprintf(row, sizeof row, "---PERF v" PERF_VERSION " " RUN_ID " %ld %u %ld",
                     performance_utc, ++perf_count, now);
    for (int i = 0; i < 8; ++i) {
        if (n < 0 || (size_t)n >= sizeof row)
            return;
        snprintf(path, sizeof path, PERF_ROOT "/sys/devices/system/cpu/cpu%d/cpufreq/scaling_cur_freq", i);
        struct perf_core c = cores[i];
        int length = snprintf(row + n, sizeof row - n, " %ld %ld %ld %ld",
                              c.busy, c.idle, c.wait, perf_frequency(path));
        if (length < 0)
            return;
        n += length;
    }
    if ((size_t)n >= sizeof row)
        return;
    struct perf_gpu gpu = perf_engine(display);
    int pids[] = {home, xserver, display, ui};
    long rss[4];
    for (int i = 0; i < 4; ++i) {
        snprintf(path, sizeof path, PERF_ROOT "/proc/%d/status", pids[i]);
        rss[i] = pids[i] > 1 ? perf_kib(path, "VmRSS:") : -1;
    }
    /* Reuse the power guard's last successful reading. Do not wake the
     * gauge more often or present cached values as new measurements. */
    long hz = perf_frequency(PERF_ROOT "/sys/class/devfreq/5000000.gpu/cur_freq");
    long total = perf_kib(PERF_ROOT "/proc/meminfo", "MemTotal:");
    long available = perf_kib(PERF_ROOT "/proc/meminfo", "MemAvailable:");
    int tail = snprintf(row + n, sizeof row - n,
                        " %ld %ld %ld %ld %ld %ld %ld %ld %ld %ld %d %d %d %d %d %d %ld\n",
                        gpu.client, gpu.ns, hz, total, available,
                        rss[0], rss[1], rss[2], rss[3], last_power_ms, last_power.capacity,
                        last_power.voltage_uv, last_power.current_ua, last_power.decicelsius,
                        last_power.charging, perf_screen, ms() - now);
    if (tail < 0 || (size_t)(n + tail) >= sizeof row)
        return;
    n += tail;
#ifdef WITH_THREADS
    /* Put the elapsed cost of the entire poll after the thread data. */
    --n;
    int extra = thread_samples(row+n, sizeof row-n-32, (int[]){home, xserver, display, ui, renderer});
    if (extra < 0)
        return;
    n += extra;
    int suffix = snprintf(row+n, sizeof row-n, " %ld\n", ms()-now);
    if (suffix <= 0 || (size_t)(n + suffix) >= sizeof row)
        return;
    n += suffix;
#endif
    /* CRC32 covers every attempted sample including its newline. Keep rows
     * outside the cumulative status buffer. A short nonblocking write must
     * never delay power checks, input or return. The host detects any loss. */
    for (int i = 0; i < n; ++i) {
        perf_crc ^= (unsigned char)row[i];
        for (int j = 0; j < 8; ++j)
            perf_crc = (perf_crc >> 1) ^ ((perf_crc & 1) ? 0xedb88320u : 0);
    }
    if (port_fd >= 0) {
        ssize_t sent = write(port_fd, row, n);
        (void)sent;  /* Never retry a short write on the sampling path. */
    }
}

static void performance_end(void) {
    say("PERFORMANCE v=" PERF_VERSION " samples=%u crc32=%08x\n", perf_count, (unsigned)~perf_crc);
}
