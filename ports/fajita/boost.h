// SPDX-License-Identifier: GPL-2.0-or-later
/* Private scanout/governor/mod.rs ABI for the Linux 7.3.9 interaction governor.
 * State belongs to the display thread. No references escape a call. */
#ifndef FAJITA_BOOST_H
#define FAJITA_BOOST_H

#include <stddef.h>
#include <stdint.h>

enum {
    BOOST_IDLE = 0,
    BOOST_INTERACT = 1,
    BOOST_LAUNCH = 2,
};

enum {
    BOOST_OFF_UCLAMP = 1,
    BOOST_OFF_QOS = 2,
    BOOST_OFF_GPU = 4,
    BOOST_OFF_CGROUP = 8,
};

struct gpu_frequencies {
    char original[32], boosted[32];
};
_Static_assert(sizeof(struct gpu_frequencies) == 64 && _Alignof(struct gpu_frequencies) == 1,
               "Rust GPU frequencies layout");

struct boost_inputs {
    int64_t last_release_ms;
    int64_t last_frame_ms;
    int64_t last_activation_ms;
    int32_t touching;
    int32_t has_release;
    int32_t has_frame;
    int32_t has_activation;
};

struct boost_ops {
    void *ctx;
    int32_t (*set_uclamp)(void *ctx, const char *path, const char *value);
    int32_t (*set_qos)(void *ctx, int32_t enable, int32_t latency_us);
    int32_t (*set_gpu)(void *ctx, int32_t enable);
    int32_t (*read_apps_usage_us)(void *ctx, uint64_t *out);
};

struct boost_focus_state {
    uint64_t target_pid;
    int32_t retries;
    int32_t pad;
};

struct boost_focus_ops {
    void *ctx;
    int32_t (*read_fg_procs)(void *ctx, char *buf, size_t size);
    int32_t (*move_to_apps)(void *ctx, uint64_t pid);
    int32_t (*read_proc_cgroup)(void *ctx, uint64_t pid, char *buf, size_t size);
    int32_t (*move_to_fg)(void *ctx, uint64_t pid);
};

struct boost_state {
    int64_t last_ms;
    int64_t idle_ms;
    int64_t interact_ms;
    int64_t launch_ms;
    int64_t last_busy_ms;
    uint64_t last_usage_us;
    int32_t level;
    int32_t uclamp_applied; /* BOOST_IDLE/INTERACT/LAUNCH, or -1 if uncertain */
    int32_t qos_applied;    /* 0 released, 1 held, or -1 if uncertain */
    int32_t gpu_applied;    /* 0 restored, 1 boosted, or -1 if uncertain */
    int32_t initialized;
    int32_t busy_primed;
    int32_t apps_busy;
    uint32_t transitions;
    uint32_t promotions;
    uint32_t demotions;
    uint32_t qos_hits;
    uint32_t gpu_hits;
    uint32_t errors;
    uint32_t off;
    int64_t observed_frame_ms;
    uint32_t frame_run;
};

_Static_assert(sizeof(struct boost_inputs) == 40 && _Alignof(struct boost_inputs) == 8,
               "Rust boost_inputs layout");
_Static_assert(sizeof(struct boost_ops) == 5 * sizeof(void *) &&
               _Alignof(struct boost_ops) == _Alignof(void *),
               "Rust boost_ops layout");
_Static_assert(sizeof(struct boost_focus_ops) == 5 * sizeof(void *) &&
               _Alignof(struct boost_focus_ops) == _Alignof(void *),
               "Rust boost_focus_ops layout");
_Static_assert(sizeof(struct boost_focus_state) == 16 && _Alignof(struct boost_focus_state) == 8,
               "Rust boost_focus_state layout");
_Static_assert(sizeof(struct boost_state) == 120 && _Alignof(struct boost_state) == 8,
               "Rust boost_state layout");

int32_t boost_latency_us(void);
int32_t boost_focus_retries(void);
int32_t boost_configure(struct boost_state *, int32_t gpu, int32_t (*writable)(const char *path));
int32_t boost_parse_cgroup_kind(const char *content);
int32_t boost_parse_cgroup_is_apps(const char *content);
int32_t boost_parse_cpu_stat_usage(const char *content, uint64_t *out);
int32_t boost_is_gpu(const char *target);
int32_t boost_gpu_frequencies(struct gpu_frequencies *, const char *min,
                              const char *avail, const char *max);
typedef int32_t (*boost_idle_read)(const char *cpu, uint32_t index, char *name,
                                   char *latency, size_t capacity);
int32_t boost_format_idle(const char *cpu, char *buf, size_t size, boost_idle_read read);
uint64_t boost_pick_gpu_freq(const char *avail_text, uint64_t max_freq);
int64_t boost_step(struct boost_state *s, int64_t now_ms,
                   const struct boost_inputs *in, const struct boost_ops *ops);
void boost_restore_idle(struct boost_state *s, int64_t now_ms,
                        const struct boost_ops *ops);
void boost_focus_request(struct boost_focus_state *f, uint64_t pid);
int32_t boost_focus_service(struct boost_focus_state *f, struct boost_state *s,
                            const struct boost_focus_ops *ops);
int32_t boost_apply_focus(struct boost_state *s, uint64_t pid,
                          const struct boost_focus_ops *ops);
int32_t boost_format_summary(const struct boost_state *s, char *buf, size_t size);

#endif
