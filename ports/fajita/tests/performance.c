/* Host-only fake procfs. The Python receiver consumes the exact device format. */
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../battery.h"
#include "../sysread.h"

#define PERF_ROOT "."
#define RUN_ID "HT60000000001"
#define say(...) fprintf(stderr, __VA_ARGS__)
static long performance_utc = 1800000000;
static long last_power_ms = 8800;
static struct reading last_power = {55, 4000000, -500000, 312, 0};
static long now = 9000;
static long ms(void) { return now; }
#include "../performance.h"

static void put_fixture(const char *name, const char *text) {
    FILE *file = fopen(name, "w");
    assert(file && fputs(text, file) >= 0 && !fclose(file));
}

int main(void) {
    const char *dirs[] = {"proc", "proc/42", "proc/42/fdinfo", "sys", "sys/devices",
        "sys/devices/system", "sys/devices/system/cpu", "sys/devices/system/cpu/cpu0",
        "sys/devices/system/cpu/cpu0/cpufreq", "sys/class", "sys/class/devfreq",
        "sys/class/devfreq/5000000.gpu", NULL};
    for (int i = 0; dirs[i]; i++)
        assert(!mkdir(dirs[i], 0700));
    put_fixture("proc/meminfo", "MemTotal: 4194304 kB\nMemFree: 100 kB\nMemAvailable: 3145728 kB\n");
    put_fixture("proc/42/status", "Name: private\nVmRSS:\t16384 kB\n");
    put_fixture("proc/stat", "cpu  1 2 3 4\ncpu0 10 0 20 30 1 2 3 4 7 0\ncpu7 12 0 0 100 0 0 0 0\n");
    put_fixture("sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "1766400\n");
    put_fixture("sys/class/devfreq/5000000.gpu/cur_freq", "342000000\n");
    const char *first = "pos:\t0\ndrm-driver:\tmsm\ndrm-client-id:\t12\ndrm-engine-gpu:\t100000000 ns\n";
    put_fixture("proc/42/fdinfo/3", first);
    put_fixture("proc/42/fdinfo/4", first);
    put_fixture("proc/42/fdinfo/5", "drm-driver: msm\ndrm-client-id: 13\ndrm-engine-gpu: 1000 us\n");
    assert(perf_engine(42).ns == 100000000);
    put_fixture("proc/42/fdinfo/5", "drm-driver: msm\ndrm-client-id: 13\ndrm-engine-gpu: 1000 ns\n");
    assert(perf_engine(42).client < 0);
    put_fixture("proc/42/fdinfo/5", "drm-driver: other\ndrm-client-id: 13\ndrm-engine-gpu: 1000 ns\n");
    performance_screen("LOCK visible=1 opens=1 closes=0\n");
    performance_poll(1, 10, 11, 42, 12);
    now += 999;
    performance_poll(1, 10, 11, 42, 12);
    assert(perf_count == 1);
    now++;
    assert(!unlink("proc/42/fdinfo/4"));
    put_fixture("proc/42/fdinfo/3", "drm-driver: msm\ndrm-client-id: 12\ndrm-engine-gpu: 350000000 ns\n");
    put_fixture("proc/stat", "cpu0 20 0 30 100 11 2 3 4 15 0\ncpu7 52 0 0 160 0 0 0 0\nintr 100\n");
    performance_screen("LOCK visible=0 opens=1 closes=1\n");
    performance_poll(1, 10, 11, 42, 12);
    now += 3000;
    last_power_ms = now;
    last_power.current_ua = 100000;
    last_power.charging = 1;
    put_fixture("proc/42/fdinfo/3", "drm-driver: msm\ndrm-client-id: 12\ndrm-engine-gpu: 390000000\n");
    performance_screen("LOCK visible=1 opens=2 closes=1\n");
    performance_screen("STANDBY visible=1\n");
    performance_poll(1, 10, 11, 42, 12);
    assert(perf_count == 3 && perf_screen == 2);
    performance_screen("STANDBY visible=0\n");
    assert(perf_screen == 1);
    performance_end();
}
