// SPDX-License-Identifier: GPL-2.0-or-later
/* Generic interaction governor for Linux 7.3.9 xbridge.
 * Decisions use only touch state, changed frames, cgroup membership and
 * aggregate apps CPU usage. No app names, window classes or scene labels. */
#ifndef FAJITA_BOOST_H
#define FAJITA_BOOST_H

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifndef BOOST_LATENCY_US
#define BOOST_LATENCY_US 1000
#endif

enum {
    BOOST_IDLE = 0,
    BOOST_INTERACT = 1,
    BOOST_LAUNCH = 2,
};

enum {
    BOOST_LAUNCH_MS = 2000,
    BOOST_LAUNCH_CAP_MS = 4000,
    BOOST_INTERACT_TAIL_MS = 300,
    BOOST_FRAME_TAIL_MS = 100,
    BOOST_FRAME_RECENT_MS = 5000,
    BOOST_BUSY_INTERVAL_MS = 100,
    BOOST_OFF_UCLAMP = 1,
    BOOST_OFF_QOS = 2,
    BOOST_OFF_GPU = 4,
    BOOST_OFF_CGROUP = 8,
};

struct boost_uclamp {
    const char *ui;
    const char *fg;
    const char *apps;
};

static inline struct boost_uclamp boost_uclamp_for(int level) {
    if (level == BOOST_LAUNCH)
        return (struct boost_uclamp){"40.00", "60.00", "60.00"};
    if (level == BOOST_INTERACT)
        return (struct boost_uclamp){"40.00", "40.00", "0"};
    return (struct boost_uclamp){"0", "0", "0"};
}

struct boost_inputs {
    int touching;
    int has_release;
    long last_release_ms;
    int has_frame;
    long last_frame_ms;
    int has_activation;
    long last_activation_ms;
};

struct boost_ops {
    void *ctx;
    int (*set_uclamp)(void *ctx, struct boost_uclamp vals);
    int (*set_qos)(void *ctx, int enable, int32_t latency_us);
    int (*set_gpu)(void *ctx, int enable);
    int (*read_apps_usage_us)(void *ctx, uint64_t *out);
};

struct boost_state {
    int level;
    int uclamp_applied; /* BOOST_IDLE/INTERACT/LAUNCH, or -1 if uncertain */
    int qos_applied;    /* 0 released, 1 held, or -1 if uncertain */
    int gpu_applied;    /* 0 restored, 1 boosted, or -1 if uncertain */
    int initialized;
    long last_ms;
    long idle_ms;
    long interact_ms;
    long launch_ms;
    unsigned transitions;
    unsigned promotions;
    unsigned demotions;
    unsigned qos_hits;
    unsigned gpu_hits;
    unsigned errors;
    unsigned off;
    int busy_primed;
    int apps_busy;
    long last_busy_ms;
    uint64_t last_usage_us;
};

static inline int boost_parse_cgroup_kind(const char *content) {
    if (!content)
        return 0;
    const char *p = content;
    while (*p) {
        if (!strncmp(p, "0::/ui", 6) && (p[6] == '\n' || p[6] == '\0' || p[6] == '/'))
            return 1;
        if (!strncmp(p, "0::/apps", 8) && (p[8] == '\n' || p[8] == '\0' || p[8] == '/'))
            return 2;
        if (!strncmp(p, "0::/fg", 6) && (p[6] == '\n' || p[6] == '\0' || p[6] == '/'))
            return 2;
        while (*p && *p != '\n')
            ++p;
        if (*p == '\n')
            ++p;
    }
    return 0;
}

static inline int boost_parse_cgroup_is_apps(const char *content) {
    if (!content)
        return 0;
    const char *p = content;
    while (*p) {
        if (!strncmp(p, "0::/apps", 8) && (p[8] == '\n' || p[8] == '\0'))
            return 1;
        while (*p && *p != '\n')
            ++p;
        if (*p == '\n')
            ++p;
    }
    return 0;
}

static inline int boost_parse_cpu_stat_usage(const char *content, uint64_t *out) {
    if (!content || !out)
        return 0;
    const char *p = content;
    while (*p) {
        if (!strncmp(p, "usage_usec ", 11)) {
            char *end = NULL;
            unsigned long long v = strtoull(p + 11, &end, 10);
            if (end != p + 11) {
                *out = (uint64_t)v;
                return 1;
            }
            return 0;
        }
        while (*p && *p != '\n')
            ++p;
        if (*p == '\n')
            ++p;
    }
    return 0;
}

static inline unsigned long boost_pick_gpu_freq(const char *avail_text, unsigned long max_freq) {
    if (!avail_text || !max_freq)
        return 0;
    unsigned long target = (max_freq * 3UL + 4UL) / 5UL; /* ceil(0.6 * max_freq) */
    unsigned long best = 0;
    const char *p = avail_text;
    while (*p) {
        while (*p && isspace((unsigned char)*p))
            ++p;
        if (!*p)
            break;
        char *end = NULL;
        unsigned long f = strtoul(p, &end, 10);
        if (end == p)
            break;
        if (f >= target && (!best || f < best))
            best = f;
        p = end;
    }
    return best;
}

static inline void boost_account_time(struct boost_state *s, long now_ms) {
    if (!s->initialized) {
        s->initialized = 1;
        s->last_ms = now_ms;
        return;
    }
    long dt = now_ms - s->last_ms;
    if (dt < 0)
        dt = 0;
    s->last_ms = now_ms;
    if (s->level == BOOST_LAUNCH)
        s->launch_ms += dt;
    else if (s->level == BOOST_INTERACT)
        s->interact_ms += dt;
    else
        s->idle_ms += dt;
}

static inline void boost_sample_busy(struct boost_state *s, long now_ms,
                                     const struct boost_inputs *in,
                                     const struct boost_ops *ops) {
    int in_launch_window = in->has_release && now_ms >= in->last_release_ms &&
                           now_ms < in->last_release_ms + BOOST_LAUNCH_CAP_MS;
    if (!in_launch_window) {
        s->busy_primed = 0;
        s->apps_busy = 0;
        return;
    }
    if (!ops || !ops->read_apps_usage_us) {
        s->apps_busy = 0;
        return;
    }
    long elapsed_ms = now_ms - s->last_busy_ms;
    if (s->busy_primed && elapsed_ms < BOOST_BUSY_INTERVAL_MS)
        return;
    uint64_t usage = 0;
    if (!ops->read_apps_usage_us(ops->ctx, &usage)) {
        /* Drop the previous baseline so the next successful read cannot
         * attribute multiple intervals of CPU time to a single elapsed_ms. */
        s->busy_primed = 0;
        s->apps_busy = 0;
        s->last_busy_ms = now_ms;
        ++s->errors;
        return;
    }
    if (!s->busy_primed || elapsed_ms <= 0) {
        s->busy_primed = 1;
        s->last_usage_us = usage;
        s->last_busy_ms = now_ms;
        s->apps_busy = 0;
        return;
    }
    uint64_t delta = usage >= s->last_usage_us ? usage - s->last_usage_us : 0;
    s->last_usage_us = usage;
    s->last_busy_ms = now_ms;
    /* Normalize CPU time by the actual elapsed interval: >= 20% utilization. */
    s->apps_busy = (delta * 5ULL) >= (uint64_t)elapsed_ms * 1000ULL;
}

static inline int boost_target_level(long now_ms, const struct boost_inputs *in, int apps_busy) {
    int has_rel = in->has_release && now_ms >= in->last_release_ms;
    if (has_rel && (now_ms < in->last_release_ms + BOOST_LAUNCH_MS ||
                    (now_ms < in->last_release_ms + BOOST_LAUNCH_CAP_MS && apps_busy)))
        return BOOST_LAUNCH;
    int recent = (has_rel && now_ms < in->last_release_ms + BOOST_FRAME_RECENT_MS) ||
                 (in->has_activation && now_ms >= in->last_activation_ms &&
                  now_ms < in->last_activation_ms + BOOST_FRAME_RECENT_MS);
    int frame_active = in->has_frame && now_ms >= in->last_frame_ms &&
                       now_ms < in->last_frame_ms + BOOST_FRAME_TAIL_MS && recent;
    if (in->touching || (has_rel && now_ms < in->last_release_ms + BOOST_INTERACT_TAIL_MS) ||
        frame_active)
        return BOOST_INTERACT;
    return BOOST_IDLE;
}

/* Always attempt to restore every subsystem whose applied state is not IDLE,
 * even if s->off has disabled future boosts. */
static inline void boost_restore_subsystems(struct boost_state *s, const struct boost_ops *ops) {
    if (!ops)
        return;
    if (ops->set_uclamp && s->uclamp_applied != BOOST_IDLE) {
        if (ops->set_uclamp(ops->ctx, boost_uclamp_for(BOOST_IDLE)) == 0) {
            s->uclamp_applied = BOOST_IDLE;
        } else {
            s->uclamp_applied = -1;
            ++s->errors;
        }
    }
    if (ops->set_qos && s->qos_applied != 0) {
        if (ops->set_qos(ops->ctx, 0, 0) == 0) {
            s->qos_applied = 0;
        } else {
            s->qos_applied = -1;
            ++s->errors;
        }
    }
    if (ops->set_gpu && s->gpu_applied != 0) {
        if (ops->set_gpu(ops->ctx, 0) == 0) {
            s->gpu_applied = 0;
        } else {
            s->gpu_applied = -1;
            ++s->errors;
        }
    }
}

static inline void boost_apply_level(struct boost_state *s, int next,
                                     const struct boost_ops *ops) {
    if (next == s->level) {
        if (next == BOOST_IDLE &&
            (s->uclamp_applied != BOOST_IDLE || s->qos_applied != 0 || s->gpu_applied != 0))
            boost_restore_subsystems(s, ops);
        return;
    }
    s->level = next;
    ++s->transitions;
    if (!ops)
        return;
    if (next == BOOST_IDLE) {
        boost_restore_subsystems(s, ops);
        return;
    }
    if (!(s->off & BOOST_OFF_UCLAMP) && ops->set_uclamp && s->uclamp_applied != next) {
        if (ops->set_uclamp(ops->ctx, boost_uclamp_for(next)) == 0) {
            s->uclamp_applied = next;
        } else {
            s->off |= BOOST_OFF_UCLAMP;
            ++s->errors;
            s->uclamp_applied =
                ops->set_uclamp(ops->ctx, boost_uclamp_for(BOOST_IDLE)) == 0 ? BOOST_IDLE : -1;
        }
    }
    if (!(s->off & BOOST_OFF_QOS) && ops->set_qos && s->qos_applied != 1) {
        if (ops->set_qos(ops->ctx, 1, BOOST_LATENCY_US) == 0) {
            s->qos_applied = 1;
            ++s->qos_hits;
        } else {
            s->off |= BOOST_OFF_QOS;
            ++s->errors;
        }
    }
    if (!(s->off & BOOST_OFF_GPU) && ops->set_gpu && s->gpu_applied != 1) {
        if (ops->set_gpu(ops->ctx, 1) == 0) {
            s->gpu_applied = 1;
            ++s->gpu_hits;
        } else {
            s->off |= BOOST_OFF_GPU;
            ++s->errors;
            s->gpu_applied = ops->set_gpu(ops->ctx, 0) == 0 ? 0 : -1;
        }
    }
}

static inline void boost_min_deadline(long *best, long candidate, long now_ms) {
    if (candidate <= now_ms)
        return;
    if (!*best || candidate < *best)
        *best = candidate;
}

/* Advances the state machine and returns the next deadline timestamp (ms),
 * or 0 if no timer wakeup is required. */
static inline long boost_step(struct boost_state *s, long now_ms,
                              const struct boost_inputs *in,
                              const struct boost_ops *ops) {
    boost_account_time(s, now_ms);
    boost_sample_busy(s, now_ms, in, ops);
    int target = boost_target_level(now_ms, in, s->apps_busy);
    boost_apply_level(s, target, ops);

    long deadline = 0;
    int has_rel = in->has_release && now_ms >= in->last_release_ms;
    if (target == BOOST_LAUNCH) {
        if (has_rel && now_ms < in->last_release_ms + BOOST_LAUNCH_MS) {
            boost_min_deadline(&deadline, in->last_release_ms + BOOST_LAUNCH_MS, now_ms);
            boost_min_deadline(&deadline,
                               in->last_release_ms + BOOST_LAUNCH_MS - BOOST_BUSY_INTERVAL_MS,
                               now_ms);
        } else if (has_rel && now_ms < in->last_release_ms + BOOST_LAUNCH_CAP_MS) {
            boost_min_deadline(&deadline, in->last_release_ms + BOOST_LAUNCH_CAP_MS, now_ms);
            boost_min_deadline(&deadline, s->last_busy_ms + BOOST_BUSY_INTERVAL_MS, now_ms);
        }
    } else if (target == BOOST_INTERACT && !in->touching) {
        if (has_rel)
            boost_min_deadline(&deadline, in->last_release_ms + BOOST_INTERACT_TAIL_MS, now_ms);
        if (in->has_frame && now_ms >= in->last_frame_ms)
            boost_min_deadline(&deadline, in->last_frame_ms + BOOST_FRAME_TAIL_MS, now_ms);
        if (has_rel)
            boost_min_deadline(&deadline, in->last_release_ms + BOOST_FRAME_RECENT_MS, now_ms);
        if (in->has_activation && now_ms >= in->last_activation_ms)
            boost_min_deadline(&deadline, in->last_activation_ms + BOOST_FRAME_RECENT_MS, now_ms);
    }
    return deadline;
}

static inline void boost_restore_idle(struct boost_state *s, long now_ms,
                                      const struct boost_ops *ops) {
    boost_account_time(s, now_ms);
    if (s->level != BOOST_IDLE) {
        s->level = BOOST_IDLE;
        ++s->transitions;
    }
    boost_restore_subsystems(s, ops);
}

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
                                     unsigned long pid, unsigned *promotions,
                                     unsigned *demotions, unsigned *errors) {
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
            unsigned long other = strtoul(p, &end, 10);
            if (end == p)
                break;
            p = end;
            if (other && other != pid) {
                char pid_text[32];
                snprintf(pid_text, sizeof pid_text, "%lu", other);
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
        snprintf(path, sizeof path, "%s/%lu/cgroup", proc_root, pid);
        if (boost_read_text_file(path, cg, sizeof cg) >= 0 && boost_parse_cgroup_is_apps(cg)) {
            char pid_text[32];
            snprintf(pid_text, sizeof pid_text, "%lu", pid);
            if (boost_write_text_file(fg_procs, pid_text) == 0) {
                if (promotions)
                    ++*promotions;
            } else if (errno != ESRCH && errors) {
                ++*errors;
            }
        }
    }
}

static inline int boost_format_summary(const struct boost_state *s, char *buf, size_t size) {
    return snprintf(buf, size,
                    "WM boost idle=%ld act=%ld launch=%ld tr=%u pro=%u dem=%u "
                    "qos=%u gpu=%u err=%u off=%u\n",
                    s->idle_ms, s->interact_ms, s->launch_ms, s->transitions,
                    s->promotions, s->demotions, s->qos_hits, s->gpu_hits,
                    s->errors, s->off);
}

#endif
