// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux sysfs, cgroup2, devfreq and PM QoS bindings for the Rust governor ABI. */
#ifndef FAJITA_BOOST_SYS_H
#define FAJITA_BOOST_SYS_H

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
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
    uint64_t focus_pid;
    int has_frame;
    int64_t last_frame_ms;
    int has_activation;
    int64_t last_activation_ms;
};

static inline int boost_read_text_file(const char *path, char *buf, size_t size) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t n = read(fd, buf, size - 1);
    close(fd);
    if (n < 0)
        return -1;
    buf[n] = '\0';
    return (int)n;
}

static inline int boost_write_text_file(const char *path, const char *text) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    size_t len = strlen(text);
    ssize_t n = write(fd, text, len);
    int saved = errno;
    close(fd);
    errno = saved;
    return n == (ssize_t)len ? 0 : -1;
}

/* Demote all other fg pids -> apps, then promote pid from apps -> fg.
 * When pid == 0 (Home returned), demote all fg pids -> apps.
 * proc_root is normally "/proc" (configurable for host tests). */
static inline void boost_apply_focus(const char *cgroup_root, const char *proc_root,
                                     uint64_t pid, uint32_t *promotions,
                                     uint32_t *demotions, uint32_t *errors) {
    char fg_procs[256], apps_procs[256], list[4096];
    snprintf(fg_procs, sizeof fg_procs, "%s/fg/cgroup.procs", cgroup_root);
    snprintf(apps_procs, sizeof apps_procs, "%s/apps/cgroup.procs", cgroup_root);
    if (boost_read_text_file(fg_procs, list, sizeof list) >= 0) {
        const char *p = list;
        while (*p) {
            while (*p && isspace((unsigned char)*p))
                ++p;
            if (!*p)
                break;
            char *end = NULL;
            unsigned long long other = strtoull(p, &end, 10);
            if (end == p)
                break;
            p = end;
            if (other && (uint64_t)other != pid) {
                char pid_text[32];
                snprintf(pid_text, sizeof pid_text, "%llu", other);
                if (boost_write_text_file(apps_procs, pid_text) == 0) {
                    if (demotions)
                        ++*demotions;
                } else if (errno != ESRCH && errors) {
                    ++*errors;
                }
            }
        }
    }
    if (pid > 0) {
        char path[256], cg[256];
        snprintf(path, sizeof path, "%s/%" PRIu64 "/cgroup", proc_root, pid);
        if (boost_read_text_file(path, cg, sizeof cg) >= 0 && boost_parse_cgroup_is_apps(cg)) {
            char pid_text[32];
            snprintf(pid_text, sizeof pid_text, "%" PRIu64, pid);
            if (boost_write_text_file(fg_procs, pid_text) == 0) {
                if (promotions)
                    ++*promotions;
            } else if (errno != ESRCH && errors) {
                ++*errors;
            }
        }
    }
}

static inline int32_t boost_sys_uclamp_idle(void) {
    int32_t r = 0;
    if (boost_write_text_file("/sys/fs/cgroup/ui/cpu.uclamp.min", "0"))
        r = -1;
    if (boost_write_text_file("/sys/fs/cgroup/fg/cpu.uclamp.min", "0"))
        r = -1;
    if (boost_write_text_file("/sys/fs/cgroup/apps/cpu.uclamp.min", "0"))
        r = -1;
    return r;
}

static inline int32_t boost_sys_uclamp(void *ctx, struct boost_uclamp vals) {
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

static inline int32_t boost_sys_qos(void *ctx, int32_t enable, int32_t latency_us) {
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

static inline int32_t boost_sys_gpu(void *ctx, int32_t enable) {
    struct boost_sys *b = ctx;
    if (!b->gpu_ok)
        return -1;
    return boost_write_text_file(b->gpu_min_path, enable ? b->gpu_boost_freq : b->gpu_orig_freq);
}

static inline int32_t boost_sys_usage(void *ctx, uint64_t *out) {
    (void)ctx;
    char buf[512];
    if (boost_read_text_file("/sys/fs/cgroup/apps/cpu.stat", buf, sizeof buf) < 0)
        return 0;
    return boost_parse_cpu_stat_usage(buf, out);
}

static inline void boost_sys_find_gpu(struct boost_sys *b) {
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
        uint64_t max_freq = (uint64_t)strtoull(max_buf, NULL, 10);
        uint64_t picked = boost_pick_gpu_freq(avail, max_freq);
        if (!picked)
            break;
        snprintf(b->gpu_boost_freq, sizeof b->gpu_boost_freq, "%" PRIu64, picked);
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

static inline void boost_sys_format_idle(const char *cpu, char *out, size_t size) {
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

static inline void boost_sys_init(struct boost_sys *b) {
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
        b->ops.read_apps_usage_us = NULL;
    }
    boost_sys_find_gpu(b);
    char c0[64], c4[64];
    boost_sys_format_idle("cpu0", c0, sizeof c0);
    boost_sys_format_idle("cpu4", c4, sizeof c4);
    printf("WM cpuidle cpu0=%s cpu4=%s\n", c0[0] ? c0 : "-", c4[0] ? c4 : "-");
}

static inline void boost_sys_service_focus(struct boost_sys *b) {
    if (!b->cgroup_ok || !b->focus_dirty)
        return;
    b->focus_dirty = 0;
    boost_apply_focus("/sys/fs/cgroup", "/proc", b->focus_pid,
                      &b->state.promotions, &b->state.demotions, &b->state.errors);
}

#endif
