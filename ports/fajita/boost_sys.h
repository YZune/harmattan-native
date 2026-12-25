// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux sysfs, cgroup2, devfreq and PM QoS bindings for boost.h. */
#ifndef FAJITA_BOOST_SYS_H
#define FAJITA_BOOST_SYS_H

#include <dirent.h>
#include "boost.h"

struct boost_sys {
    struct boost_state state;
    struct boost_ops ops;
    int qos_fd;
    int cgroup_ok;
    int gpu_ok;
    char gpu_min_path[256];
    char gpu_orig_freq[32];
    char gpu_boost_freq[32];
    int focus_dirty;
    unsigned long focus_pid;
    int has_frame;
    long last_frame_ms;
    int has_activation;
    long last_activation_ms;
};

static int boost_sys_uclamp_idle(void) {
    int r = 0;
    if (boost_write_text_file("/sys/fs/cgroup/ui/cpu.uclamp.min", "0"))
        r = -1;
    if (boost_write_text_file("/sys/fs/cgroup/fg/cpu.uclamp.min", "0"))
        r = -1;
    if (boost_write_text_file("/sys/fs/cgroup/apps/cpu.uclamp.min", "0"))
        r = -1;
    return r;
}

static int boost_sys_uclamp(void *ctx, struct boost_uclamp vals) {
    (void)ctx;
    int is_idle = !strcmp(vals.ui, "0") && !strcmp(vals.fg, "0") && !strcmp(vals.apps, "0");
    if (is_idle)
        return boost_sys_uclamp_idle();
    if (boost_write_text_file("/sys/fs/cgroup/ui/cpu.uclamp.min", vals.ui) ||
        boost_write_text_file("/sys/fs/cgroup/fg/cpu.uclamp.min", vals.fg) ||
        boost_write_text_file("/sys/fs/cgroup/apps/cpu.uclamp.min", vals.apps)) {
        boost_sys_uclamp_idle();
        return -1;
    }
    return 0;
}

static int boost_sys_qos(void *ctx, int enable, int32_t latency_us) {
    struct boost_sys *b = ctx;
    if (enable) {
        if (b->qos_fd >= 0)
            return 0;
        int fd = open("/dev/cpu_dma_latency", O_WRONLY | O_CLOEXEC);
        if (fd < 0)
            return -1;
        ssize_t n = write(fd, &latency_us, sizeof latency_us);
        if (n != (ssize_t)sizeof latency_us) {
            close(fd);
            return -1;
        }
        b->qos_fd = fd;
        return 0;
    }
    if (b->qos_fd >= 0) {
        close(b->qos_fd);
        b->qos_fd = -1;
    }
    return 0;
}

static int boost_sys_gpu(void *ctx, int enable) {
    struct boost_sys *b = ctx;
    if (!b->gpu_ok)
        return -1;
    return boost_write_text_file(b->gpu_min_path, enable ? b->gpu_boost_freq : b->gpu_orig_freq);
}

static int boost_sys_usage(void *ctx, uint64_t *out) {
    (void)ctx;
    char buf[512];
    if (boost_read_text_file("/sys/fs/cgroup/apps/cpu.stat", buf, sizeof buf) < 0)
        return 0;
    return boost_parse_cpu_stat_usage(buf, out);
}

static void boost_sys_find_gpu(struct boost_sys *b) {
    DIR *dir = opendir("/sys/class/devfreq");
    if (!dir) {
        b->state.off |= BOOST_OFF_GPU;
        return;
    }
    struct dirent *ent;
    while ((ent = readdir(dir)) != NULL) {
        if (ent->d_name[0] == '.')
            continue;
        char link_path[256], target[256];
        snprintf(link_path, sizeof link_path, "/sys/class/devfreq/%s/device", ent->d_name);
        ssize_t n = readlink(link_path, target, sizeof target - 1);
        if (n <= 0)
            continue;
        target[n] = '\0';
        const char *base = strrchr(target, '/');
        base = base ? base + 1 : target;
        if (!strstr(base, "gpu"))
            continue;
        char avail_path[256], max_path[256], avail[1024], max_buf[64];
        snprintf(b->gpu_min_path, sizeof b->gpu_min_path,
                 "/sys/class/devfreq/%s/min_freq", ent->d_name);
        snprintf(avail_path, sizeof avail_path,
                 "/sys/class/devfreq/%s/available_frequencies", ent->d_name);
        snprintf(max_path, sizeof max_path,
                 "/sys/class/devfreq/%s/max_freq", ent->d_name);
        if (boost_read_text_file(b->gpu_min_path, b->gpu_orig_freq, sizeof b->gpu_orig_freq) < 0 ||
            boost_read_text_file(avail_path, avail, sizeof avail) < 0 ||
            boost_read_text_file(max_path, max_buf, sizeof max_buf) < 0)
            break;
        unsigned long max_freq = strtoul(max_buf, NULL, 10);
        unsigned long picked = boost_pick_gpu_freq(avail, max_freq);
        if (!picked)
            break;
        snprintf(b->gpu_boost_freq, sizeof b->gpu_boost_freq, "%lu", picked);
        /* Trim trailing whitespace from saved original min_freq. */
        size_t len = strlen(b->gpu_orig_freq);
        while (len && isspace((unsigned char)b->gpu_orig_freq[len - 1]))
            b->gpu_orig_freq[--len] = '\0';
        b->gpu_ok = 1;
        break;
    }
    closedir(dir);
    if (!b->gpu_ok)
        b->state.off |= BOOST_OFF_GPU;
}

static void boost_sys_format_idle(const char *cpu, char *out, size_t size) {
    size_t pos = 0;
    out[0] = '\0';
    for (int i = 0; i < 8 && pos + 8 < size; ++i) {
        char p_name[128], p_lat[128], name[32], lat[32];
        snprintf(p_name, sizeof p_name, "/sys/devices/system/cpu/%s/cpuidle/state%d/name", cpu, i);
        snprintf(p_lat, sizeof p_lat, "/sys/devices/system/cpu/%s/cpuidle/state%d/latency", cpu, i);
        if (boost_read_text_file(p_name, name, sizeof name) < 0 ||
            boost_read_text_file(p_lat, lat, sizeof lat) < 0)
            break;
        for (size_t k = 0; name[k]; ++k)
            if (isspace((unsigned char)name[k])) { name[k] = '\0'; break; }
        for (size_t k = 0; lat[k]; ++k)
            if (isspace((unsigned char)lat[k])) { lat[k] = '\0'; break; }
        int wrote = snprintf(out + pos, size - pos, "%s%s:%s", i ? "," : "", name, lat);
        if (wrote < 0 || (size_t)wrote >= size - pos)
            break;
        pos += (size_t)wrote;
    }
}

static void boost_sys_init(struct boost_sys *b) {
    *b = (struct boost_sys){.qos_fd = -1};
    b->ops = (struct boost_ops){
        .ctx = b,
        .set_uclamp = boost_sys_uclamp,
        .set_qos = boost_sys_qos,
        .set_gpu = boost_sys_gpu,
        .read_apps_usage_us = boost_sys_usage,
    };
    b->cgroup_ok = !access("/sys/fs/cgroup/ui/cpu.uclamp.min", W_OK) &&
                   !access("/sys/fs/cgroup/fg/cpu.uclamp.min", W_OK) &&
                   !access("/sys/fs/cgroup/apps/cpu.uclamp.min", W_OK);
    if (!b->cgroup_ok) {
        b->state.off |= BOOST_OFF_CGROUP;
        b->state.off |= BOOST_OFF_UCLAMP;
    }
    boost_sys_find_gpu(b);
    char c0[64], c4[64];
    boost_sys_format_idle("cpu0", c0, sizeof c0);
    boost_sys_format_idle("cpu4", c4, sizeof c4);
    printf("WM cpuidle cpu0=%s cpu4=%s\n", c0[0] ? c0 : "-", c4[0] ? c4 : "-");
}

static int boost_sys_cgroup_kind(const struct boost_sys *b, unsigned long pid) {
    if (!b->cgroup_ok || !pid)
        return 0;
    char path[64], buf[256];
    snprintf(path, sizeof path, "/proc/%lu/cgroup", pid);
    if (boost_read_text_file(path, buf, sizeof buf) < 0)
        return 0;
    return boost_parse_cgroup_kind(buf);
}

static void boost_sys_service_focus(struct boost_sys *b) {
    if (!b->cgroup_ok || !b->focus_dirty)
        return;
    b->focus_dirty = 0;
    boost_apply_focus("/sys/fs/cgroup", "/proc", b->focus_pid,
                      &b->state.promotions, &b->state.demotions, &b->state.errors);
}

#endif
