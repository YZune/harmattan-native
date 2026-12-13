/* Read-only Linux counters shared by PID 1 and the isolated display replay. */
#include <dirent.h>
#include "battery.h"
#ifndef PERF_ROOT
#define PERF_ROOT ""
#endif

struct perf_core {
    long busy, idle, wait;
};

static void perf_ticks(struct perf_core cores[8]) {
    for (int i = 0; i < 8; ++i)
        cores[i] = (struct perf_core){-1, -1, -1};
    FILE *f = fopen(PERF_ROOT "/proc/stat", "r");
    if (!f)
        return;
    char line[512];
    while (fgets(line, sizeof line, f) && !strncmp(line, "cpu", 3)) {
        int i;
        long user, nice, sys, idle, wait, irq, soft, steal;
        if (line[3] < '0' || line[3] > '7' || line[4] != ' ')
            continue;
        /* guest and guest_nice are already included in the first two fields. */
        if (sscanf(line, "cpu%1d %15ld %15ld %15ld %15ld %15ld %15ld %15ld %15ld",
                   &i, &user, &nice, &sys, &idle, &wait, &irq, &soft, &steal) == 9 &&
            user >= 0 && nice >= 0 && sys >= 0 && idle >= 0 && wait >= 0 &&
            irq >= 0 && soft >= 0 && steal >= 0)
            cores[i] = (struct perf_core){user + nice + sys + irq + soft + steal, idle, wait};
    }
    fclose(f);
}

static long perf_kib(const char *path, const char *key) {
    FILE *f = fopen(path, "r");
    if (!f)
        return -1;
    char line[256];
    long result = -1;
    size_t n = strlen(key);
    while (fgets(line, sizeof line, f)) {
        char unit[8];
        long value;
        if (!strncmp(line, key, n) && sscanf(line + n, "%12ld %7s", &value, unit) == 2 &&
            !strcmp(unit, "kB") && value >= 0) {
            result = value;
            break;
        }
    }
    fclose(f);
    return result;
}

struct perf_gpu {
    long client, ns;
};

static struct perf_gpu perf_engine(int pid) {
    struct perf_gpu result = {-1, -1};
    char path[96];
    snprintf(path, sizeof path, PERF_ROOT "/proc/%d/fdinfo", pid);
    DIR *dir = opendir(path);
    if (!dir)
        return result;
    /* DRM can expose duplicate descriptors for one client. Only attribute a
     * unique active MSM context. Other devices and their counters are ignored. */
    struct dirent *e;
    int entries = 0;
    while ((e = readdir(dir))) {
        if (++entries > 128) {
            result = (struct perf_gpu){-1, -1};
            break;
        }
        int fd;
        if (!number(e->d_name, &fd) || fd < 0)
            continue;
        snprintf(path, sizeof path, PERF_ROOT "/proc/%d/fdinfo/%d", pid, fd);
        FILE *f = fopen(path, "r");
        if (!f)
            continue;
        int msm = 0;
        long id = -1, ns = -1, value;
        char line[160], driver[16], unit[8];
        for (int i = 0; i < 24 && fgets(line, sizeof line, f); ++i) {
            if (sscanf(line, "drm-driver: %15s", driver) == 1)
                msm = !strcmp(driver, "msm");
            else if (sscanf(line, "drm-client-id: %15ld", &id) == 1)
                continue;
            else if (sscanf(line, "drm-engine-gpu: %18ld %7s", &value, unit) == 2) {
                if (!strcmp(unit, "ns"))
                    ns = value;
                break;
            }
        }
        fclose(f);
        if (!msm || id < 0 || ns <= 0)
            continue;
        if (result.client >= 0 && result.client != id) {
            result = (struct perf_gpu){-1, -1};
            break;
        }
        result = (struct perf_gpu){id, ns};
    }
    closedir(dir);
    return result;
}
