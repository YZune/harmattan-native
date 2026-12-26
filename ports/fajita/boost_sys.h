// SPDX-License-Identifier: GPL-2.0-or-later
/* Linux sysfs, cgroup2, devfreq and PM QoS bindings for the Rust governor ABI. */
#ifndef FAJITA_BOOST_SYS_H
#define FAJITA_BOOST_SYS_H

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
    struct gpu_frequencies rates;
    struct boost_focus_state focus;
    const char *cgroup_root;
    const char *proc_root;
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
    int saved = errno;
    close(fd);
    errno = saved;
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

struct boost_focus_ctx {
    const char *cgroup_root;
    const char *proc_root;
};

static inline int32_t boost_focus_read_fg(void *ctx, char *buf, size_t size) {
    const struct boost_focus_ctx *fc = ctx;
    char path[256];
    snprintf(path, sizeof path, "%s/fg/cgroup.procs", fc->cgroup_root);
    return boost_read_text_file(path, buf, size);
}

static inline int32_t boost_focus_move_to(const char *cgroup_root, const char *group, uint64_t pid) {
    char path[256], pid_text[32];
    snprintf(path, sizeof path, "%s/%s/cgroup.procs", cgroup_root, group);
    snprintf(pid_text, sizeof pid_text, "%" PRIu64, pid);
    if (boost_write_text_file(path, pid_text) == 0)
        return 0;
    return errno == ESRCH ? 1 : -1;
}

static inline int32_t boost_focus_move_apps(void *ctx, uint64_t pid) {
    const struct boost_focus_ctx *fc = ctx;
    return boost_focus_move_to(fc->cgroup_root, "apps", pid);
}

static inline int32_t boost_focus_read_cgroup(void *ctx, uint64_t pid, char *buf, size_t size) {
    const struct boost_focus_ctx *fc = ctx;
    char path[256];
    snprintf(path, sizeof path, "%s/%" PRIu64 "/cgroup", fc->proc_root, pid);
    int n = boost_read_text_file(path, buf, size);
    if (n < 0)
        return (errno == ENOENT || errno == ESRCH) ? -2 : -1;
    return n;
}

static inline int32_t boost_focus_move_fg(void *ctx, uint64_t pid) {
    const struct boost_focus_ctx *fc = ctx;
    return boost_focus_move_to(fc->cgroup_root, "fg", pid);
}

/* Thin POSIX binding calling Rust boost_apply_focus policy.
 * Returns 1 when complete, or 0 when a real error warrants a bounded retry.
 * proc_root is normally "/proc" (configurable for host tests). */
static inline int32_t boost_sys_apply_focus(const char *cgroup_root, const char *proc_root,
                                            uint64_t pid, struct boost_state *state) {
    struct boost_focus_ctx fc = {.cgroup_root = cgroup_root, .proc_root = proc_root};
    struct boost_focus_ops ops = {
        .ctx = &fc,
        .read_fg_procs = boost_focus_read_fg,
        .move_to_apps = boost_focus_move_apps,
        .read_proc_cgroup = boost_focus_read_cgroup,
        .move_to_fg = boost_focus_move_fg,
    };
    return boost_apply_focus(state, pid, &ops);
}

static inline void boost_sys_request_focus(struct boost_sys *b, uint64_t pid) {
    boost_focus_request(&b->focus, pid);
}

static inline int32_t boost_sys_writable(const char *path) {
    return access(path, W_OK) == 0;
}

static inline int32_t boost_sys_uclamp(void *ctx, const char *path, const char *value) {
    (void)ctx;
    return boost_write_text_file(path, value);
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
    return boost_write_text_file(b->gpu_min_path, enable ? b->rates.boosted : b->rates.original);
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
    if (!dir)
        return;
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
        if (!boost_is_gpu(target))
            continue;
        char avail_path[256], max_path[256], min_buf[32], avail[1024], max_buf[64];
        snprintf(b->gpu_min_path, sizeof b->gpu_min_path,
                 "/sys/class/devfreq/%s/min_freq", ent->d_name);
        snprintf(avail_path, sizeof avail_path,
                 "/sys/class/devfreq/%s/available_frequencies", ent->d_name);
        snprintf(max_path, sizeof max_path,
                 "/sys/class/devfreq/%s/max_freq", ent->d_name);
        if (boost_read_text_file(b->gpu_min_path, min_buf, sizeof min_buf) < 0 ||
            boost_read_text_file(avail_path, avail, sizeof avail) < 0 ||
            boost_read_text_file(max_path, max_buf, sizeof max_buf) < 0)
            break;
        b->gpu_ok = boost_gpu_frequencies(&b->rates, min_buf, avail, max_buf);
        break;
    }
    closedir(dir);
}

static inline int32_t boost_sys_read_idle(const char *cpu, uint32_t index, char *name,
                                           char *latency, size_t capacity) {
    char path[128];
    snprintf(path, sizeof path, "/sys/devices/system/cpu/%s/cpuidle/state%u/name", cpu, index);
    if (boost_read_text_file(path, name, capacity) < 0)
        return 0;
    snprintf(path, sizeof path, "/sys/devices/system/cpu/%s/cpuidle/state%u/latency", cpu, index);
    return boost_read_text_file(path, latency, capacity) >= 0;
}

static inline void boost_sys_init(struct boost_sys *b) {
    *b = (struct boost_sys){
        .qos_fd = -1,
        .cgroup_root = "/sys/fs/cgroup",
        .proc_root = "/proc",
    };
    b->ops = (struct boost_ops){
        .ctx = b,
        .set_uclamp = boost_sys_uclamp,
        .set_qos = boost_sys_qos,
        .set_gpu = boost_sys_gpu,
        .read_apps_usage_us = boost_sys_usage,
    };
    boost_sys_find_gpu(b);
    b->cgroup_ok = boost_configure(&b->state, b->gpu_ok, boost_sys_writable);
    char c0[64], c4[64];
    boost_format_idle("cpu0", c0, sizeof c0, boost_sys_read_idle);
    boost_format_idle("cpu4", c4, sizeof c4, boost_sys_read_idle);
    printf("WM cpuidle cpu0=%s cpu4=%s\n", c0, c4);
}

static inline int32_t boost_sys_service_focus_at(struct boost_sys *b, const char *cgroup_root,
                                                 const char *proc_root) {
    if (!b->cgroup_ok)
        return 0;
    struct boost_focus_ctx fc = {.cgroup_root = cgroup_root, .proc_root = proc_root};
    struct boost_focus_ops ops = {
        .ctx = &fc,
        .read_fg_procs = boost_focus_read_fg,
        .move_to_apps = boost_focus_move_apps,
        .read_proc_cgroup = boost_focus_read_cgroup,
        .move_to_fg = boost_focus_move_fg,
    };
    return boost_focus_service(&b->focus, &b->state, &ops);
}

static inline int32_t boost_sys_service_focus(struct boost_sys *b) {
    return boost_sys_service_focus_at(b, b->cgroup_root ? b->cgroup_root : "/sys/fs/cgroup",
                                      b->proc_root ? b->proc_root : "/proc");
}

#endif
