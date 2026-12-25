// SPDX-License-Identifier: GPL-2.0-or-later
/* Generic launch and touch-response metrics for Linux 7.3.9 xbridge.
 * Pure C11 state machine with no X11, POSIX or app-specific dependencies. */
#ifndef FAJITA_LAUNCH_METRICS_H
#define FAJITA_LAUNCH_METRICS_H

#include <stddef.h>
#include <stdio.h>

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
    char kind; /* 'c' cold, 'r' resume from Home, 'w' app-to-app switch */
    long active_ms;
    long flip_ms;
    long settle_ms;
};

struct launch_metrics {
    int touching;
    int touch_has_start;
    int touch_start_x;
    int touch_start_y;
    int touch_moved;
    int touch_dismissed;
    int has_release;
    int release_consumed;
    long last_release_ms;
    int resp_pending;
    long resp_down_ms;
    long responses[LM_MAX_RESPONSES];
    unsigned resp_count;
    unsigned resp_stored;
    unsigned long active_pid;
    unsigned long seen_pids[LM_SEEN_PIDS];
    unsigned seen_pid_count;
    int launch_active;
    char launch_kind;
    long launch_release_ms;
    long launch_active_ms;
    long launch_first_flip_ms;
    long launch_last_flip_ms;
    struct lm_launch launches[LM_MAX_LAUNCHES];
    unsigned launch_stored;
};

static inline void lm_sort_long(long *values, unsigned count) {
    for (unsigned i = 1; i < count; ++i) {
        long key = values[i];
        unsigned j = i;
        while (j > 0 && values[j - 1] > key) {
            values[j] = values[j - 1];
            --j;
        }
        values[j] = key;
    }
}

static inline long lm_percentile(const long *values, unsigned count, unsigned pct) {
    if (!count)
        return 0;
    long sorted[LM_MAX_RESPONSES];
    unsigned n = count > LM_MAX_RESPONSES ? LM_MAX_RESPONSES : count;
    for (unsigned i = 0; i < n; ++i)
        sorted[i] = values[i];
    lm_sort_long(sorted, n);
    unsigned rank = (n * pct + 99u) / 100u;
    if (rank == 0)
        rank = 1;
    if (rank > n)
        rank = n;
    return sorted[rank - 1];
}

static inline void lm_record_response(struct launch_metrics *m, long elapsed_ms) {
    if (elapsed_ms < 0)
        elapsed_ms = 0;
    if (elapsed_ms > LM_RESPONSE_CAP_MS)
        elapsed_ms = LM_RESPONSE_CAP_MS;
    if (m->resp_stored < LM_MAX_RESPONSES)
        m->responses[m->resp_stored++] = elapsed_ms;
    else
        m->responses[m->resp_count % LM_MAX_RESPONSES] = elapsed_ms;
    ++m->resp_count;
}

static inline int lm_seen_pid(struct launch_metrics *m, unsigned long pid) {
    for (unsigned i = 0; i < m->seen_pid_count; ++i) {
        if (m->seen_pids[i] == pid)
            return 1;
    }
    if (m->seen_pid_count < LM_SEEN_PIDS)
        m->seen_pids[m->seen_pid_count++] = pid;
    return 0;
}

static inline void lm_finish_launch(struct launch_metrics *m) {
    if (!m->launch_active)
        return;
    if (m->launch_first_flip_ms >= 0) {
        long active_ms = m->launch_active_ms - m->launch_release_ms;
        if (active_ms < 0)
            active_ms = 0;
        long flip_ms = m->launch_first_flip_ms - m->launch_release_ms;
        if (flip_ms < active_ms)
            flip_ms = active_ms;
        long settle_ms = m->launch_last_flip_ms - m->launch_release_ms;
        if (settle_ms < flip_ms)
            settle_ms = flip_ms;
        if (settle_ms > LM_SETTLE_CAP_MS)
            settle_ms = LM_SETTLE_CAP_MS;
        if (flip_ms > settle_ms)
            flip_ms = settle_ms;
        if (active_ms > flip_ms)
            active_ms = flip_ms;
        if (m->launch_stored < LM_MAX_LAUNCHES) {
            m->launches[m->launch_stored++] = (struct lm_launch){
                .kind = m->launch_kind,
                .active_ms = active_ms,
                .flip_ms = flip_ms,
                .settle_ms = settle_ms,
            };
        }
    }
    m->launch_active = 0;
    m->launch_kind = 0;
    m->launch_first_flip_ms = -1;
    m->launch_last_flip_ms = -1;
}

static inline void lm_touch_pos(struct launch_metrics *m, long now_ms, int touching,
                                int has_pos, int x, int y) {
    int down = touching != 0;
    if (down && !m->touching) {
        m->resp_pending = 1;
        m->resp_down_ms = now_ms;
        m->touch_has_start = has_pos;
        m->touch_start_x = x;
        m->touch_start_y = y;
        m->touch_moved = 0;
        m->touch_dismissed = 0;
    } else if (down && m->touching && has_pos) {
        if (!m->touch_has_start) {
            m->touch_has_start = 1;
            m->touch_start_x = x;
            m->touch_start_y = y;
        } else {
            int dx = x - m->touch_start_x;
            int dy = y - m->touch_start_y;
            if (dx < 0)
                dx = -dx;
            if (dy < 0)
                dy = -dy;
            if (dx > LM_TAP_SLOP_PX || dy > LM_TAP_SLOP_PX)
                m->touch_moved = 1;
        }
    } else if (!down && m->touching) {
        m->has_release = 1;
        m->last_release_ms = now_ms;
        /* Only a stationary non-dismiss tap may arm launch attribution.
         * Boost still sees every release. */
        m->release_consumed = (m->touch_moved || m->touch_dismissed) ? 1 : 0;
        m->touch_has_start = 0;
        m->touch_moved = 0;
        m->touch_dismissed = 0;
    }
    m->touching = down;
}

static inline void lm_touch(struct launch_metrics *m, long now_ms, int touching) {
    lm_touch_pos(m, now_ms, touching, 0, 0, 0);
}

static inline void lm_touch_cancel(struct launch_metrics *m) {
    m->touching = 0;
    m->resp_pending = 0;
    m->release_consumed = 1;
    m->touch_has_start = 0;
    m->touch_moved = 0;
    m->touch_dismissed = 0;
}

/* Returns 1 when a new non-zero app PID became active (promote),
 * -1 when returning to Home / no active app (demote), or 0 otherwise. */
static inline int lm_active_window(struct launch_metrics *m, long now_ms, unsigned long pid) {
    if (pid == m->active_pid)
        return 0;
    unsigned long prev = m->active_pid;
    m->active_pid = pid;
    if (!pid) {
        lm_finish_launch(m);
        if (prev) {
            m->release_consumed = 1;
            if (m->touching)
                m->touch_dismissed = 1;
            return -1;
        }
        return 0;
    }
    lm_finish_launch(m);
    int seen = lm_seen_pid(m, pid);
    if (m->has_release && !m->release_consumed && now_ms >= m->last_release_ms &&
        now_ms - m->last_release_ms <= LM_RELEASE_WINDOW_MS) {
        m->release_consumed = 1;
        m->launch_active = 1;
        m->launch_kind = !seen ? 'c' : (prev == 0 ? 'r' : 'w');
        m->launch_release_ms = m->last_release_ms;
        m->launch_active_ms = now_ms;
        m->launch_first_flip_ms = -1;
        m->launch_last_flip_ms = -1;
    }
    return 1;
}

static inline void lm_flip(struct launch_metrics *m, long read_start_ms, long flip_done_ms) {
    /* Require the frame read to start at or after touch-down so an
     * already-in-flight frame is never misattributed as touch response. */
    if (m->resp_pending && read_start_ms >= m->resp_down_ms && flip_done_ms >= m->resp_down_ms) {
        lm_record_response(m, flip_done_ms - m->resp_down_ms);
        m->resp_pending = 0;
    }
    if (!m->launch_active)
        return;
    if (read_start_ms < m->launch_active_ms || flip_done_ms < m->launch_active_ms)
        return;
    if (m->launch_first_flip_ms < 0) {
        m->launch_first_flip_ms = flip_done_ms;
        m->launch_last_flip_ms = flip_done_ms;
        return;
    }
    if (flip_done_ms - m->launch_last_flip_ms >= LM_SETTLE_QUIET_MS) {
        lm_finish_launch(m);
        return;
    }
    if (flip_done_ms - m->launch_release_ms >= LM_SETTLE_CAP_MS) {
        m->launch_last_flip_ms = m->launch_release_ms + LM_SETTLE_CAP_MS;
        lm_finish_launch(m);
        return;
    }
    if (flip_done_ms > m->launch_last_flip_ms)
        m->launch_last_flip_ms = flip_done_ms;
}

static inline void lm_tick(struct launch_metrics *m, long now_ms) {
    if (m->resp_pending && now_ms - m->resp_down_ms >= LM_RESPONSE_CAP_MS) {
        lm_record_response(m, LM_RESPONSE_CAP_MS);
        m->resp_pending = 0;
    }
    if (!m->launch_active)
        return;
    if (m->launch_first_flip_ms >= 0 && now_ms - m->launch_last_flip_ms >= LM_SETTLE_QUIET_MS) {
        lm_finish_launch(m);
    } else if (now_ms - m->launch_release_ms >= LM_SETTLE_CAP_MS) {
        lm_finish_launch(m);
    }
}

static inline int lm_append_list(char *buf, size_t size, int pos, const char *prefix,
                                 const struct lm_launch *items, unsigned count, int field) {
    if (pos < 0 || (size_t)pos >= size)
        return pos;
    int wrote = snprintf(buf + pos, size - (size_t)pos, "%s", prefix);
    if (wrote < 0)
        return -1;
    pos += wrote;
    for (unsigned i = 0; i < count && (size_t)pos < size; ++i) {
        if (field == 3)
            wrote = snprintf(buf + pos, size - (size_t)pos, "%s%c", i ? "," : "", items[i].kind);
        else {
            long v = field == 0 ? items[i].active_ms :
                     field == 1 ? items[i].flip_ms : items[i].settle_ms;
            wrote = snprintf(buf + pos, size - (size_t)pos, "%s%ld", i ? "," : "", v);
        }
        if (wrote < 0)
            return -1;
        pos += wrote;
    }
    return pos;
}

static inline int lm_format(struct launch_metrics *m, char *buf, size_t size) {
    lm_finish_launch(m);
    long act[LM_MAX_LAUNCHES], flp[LM_MAX_LAUNCHES], stl[LM_MAX_LAUNCHES];
    unsigned ln = m->launch_stored;
    unsigned cold = 0, resume = 0, sw = 0;
    for (unsigned i = 0; i < ln; ++i) {
        act[i] = m->launches[i].active_ms;
        flp[i] = m->launches[i].flip_ms;
        stl[i] = m->launches[i].settle_ms;
        if (m->launches[i].kind == 'c')
            ++cold;
        else if (m->launches[i].kind == 'r')
            ++resume;
        else if (m->launches[i].kind == 'w')
            ++sw;
    }
    long act_p50 = lm_percentile(act, ln, 50);
    long flp_p50 = lm_percentile(flp, ln, 50);
    long stl_p50 = lm_percentile(stl, ln, 50);
    long resp_p50 = lm_percentile(m->responses, m->resp_stored, 50);
    long resp_p95 = lm_percentile(m->responses, m->resp_stored, 95);
    long resp_max = lm_percentile(m->responses, m->resp_stored, 100);
    int pos = snprintf(buf, size,
                       "WM launch n=%u cold=%u resume=%u switch=%u "
                       "active_p50=%ld flip_p50=%ld settle_p50=%ld\n",
                       ln, cold, resume, sw, act_p50, flp_p50, stl_p50);
    if (pos < 0 || (size_t)pos >= size)
        return pos;
    if (ln > 0) {
        pos = lm_append_list(buf, size, pos, "WM launch_ms k=", m->launches, ln, 3);
        pos = lm_append_list(buf, size, pos, " a=", m->launches, ln, 0);
        pos = lm_append_list(buf, size, pos, " f=", m->launches, ln, 1);
        pos = lm_append_list(buf, size, pos, " s=", m->launches, ln, 2);
        if (pos >= 0 && (size_t)pos < size) {
            int wrote = snprintf(buf + pos, size - (size_t)pos, "\n");
            if (wrote < 0)
                return -1;
            pos += wrote;
        }
    }
    if (pos >= 0 && (size_t)pos < size) {
        int wrote = snprintf(buf + pos, size - (size_t)pos,
                             "WM response n=%u p50=%ld p95=%ld max=%ld\n",
                             m->resp_count, resp_p50, resp_p95, resp_max);
        if (wrote < 0)
            return -1;
        pos += wrote;
    }
    return pos;
}

#endif
