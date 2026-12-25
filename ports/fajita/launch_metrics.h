// SPDX-License-Identifier: GPL-2.0-or-later
/* Private scanout/governor/mod.rs ABI for launch and touch-response metrics.
 * State belongs to the display thread. No references escape a call. */
#ifndef FAJITA_LAUNCH_METRICS_H
#define FAJITA_LAUNCH_METRICS_H

#include <stddef.h>
#include <stdint.h>

enum {
    LM_RELEASE_WINDOW_MS = 5000,
    LM_SETTLE_QUIET_MS = 250,
    LM_SETTLE_CAP_MS = 5000,
    LM_MAX_LAUNCHES = 24,
    LM_SEEN_PIDS = 64,
    LM_RESPONSE_CAP_MS = 1000,
    LM_MAX_RESPONSES = 128,
    LM_TAP_SLOP_PX = 80,
};

struct lm_launch {
    int64_t active_ms;
    int64_t flip_ms;
    int64_t settle_ms;
    uint8_t kind; /* 'c' cold, 'r' resume from Home, 'w' app-to-app switch */
    uint8_t pad[7];
};

struct launch_metrics {
    int64_t last_release_ms;
    int64_t resp_down_ms;
    uint64_t active_pid;
    int64_t launch_release_ms;
    int64_t launch_active_ms;
    int64_t launch_first_flip_ms;
    int64_t launch_last_flip_ms;
    int64_t responses[LM_MAX_RESPONSES];
    uint64_t seen_pids[LM_SEEN_PIDS];
    struct lm_launch launches[LM_MAX_LAUNCHES];
    int32_t touching;
    int32_t touch_has_start;
    int32_t touch_start_x;
    int32_t touch_start_y;
    int32_t touch_moved;
    int32_t touch_dismissed;
    int32_t has_release;
    int32_t release_consumed;
    int32_t resp_pending;
    int32_t launch_active;
    uint32_t resp_count;
    uint32_t resp_stored;
    uint32_t seen_pid_count;
    uint32_t launch_stored;
    uint32_t launch_incomplete;
    uint8_t launch_kind;
    uint8_t pad[3];
};

_Static_assert(sizeof(struct lm_launch) == 32 && _Alignof(struct lm_launch) == 8,
               "Rust lm_launch layout");
_Static_assert(sizeof(struct launch_metrics) == 2424 && _Alignof(struct launch_metrics) == 8,
               "Rust launch_metrics layout");

int64_t lm_percentile(const int64_t *values, uint32_t count, uint32_t pct);
void lm_touch_pos(struct launch_metrics *m, int64_t now_ms, int32_t touching,
                  int32_t has_pos, int32_t x, int32_t y);
void lm_touch(struct launch_metrics *m, int64_t now_ms, int32_t touching);
void lm_touch_cancel(struct launch_metrics *m);
int32_t lm_active_window(struct launch_metrics *m, int64_t now_ms, uint64_t pid);
void lm_flip(struct launch_metrics *m, int64_t read_start_ms, int64_t flip_done_ms);
void lm_tick(struct launch_metrics *m, int64_t now_ms);
int32_t lm_format(struct launch_metrics *m, char *buf, size_t size);

#endif
