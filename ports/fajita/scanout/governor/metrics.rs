// SPDX-License-Identifier: GPL-2.0-or-later
//! Generic launch and touch-response metrics for Linux 7.3.9 xbridge.
//! Pure no_std state machine with no X11, POSIX or app-specific dependencies.
#![forbid(unsafe_code)]

use core::fmt::{self, Write};

pub const LM_RELEASE_WINDOW_MS: i64 = 5000;
pub const LM_SETTLE_QUIET_MS: i64 = 250;
pub const LM_SETTLE_CAP_MS: i64 = 5000;
pub const LM_MAX_LAUNCHES: usize = 24;
pub const LM_SEEN_PIDS: usize = 64;
pub const LM_RESPONSE_CAP_MS: i64 = 1000;
pub const LM_MAX_RESPONSES: usize = 128;
pub const LM_TAP_SLOP_PX: i32 = 80;

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct LmLaunch {
    pub active_ms: i64,
    pub flip_ms: i64,
    pub settle_ms: i64,
    pub kind: u8,
    pub _pad: [u8; 7],
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct LaunchMetrics {
    pub last_release_ms: i64,
    pub resp_down_ms: i64,
    pub active_pid: u64,
    pub launch_release_ms: i64,
    pub launch_active_ms: i64,
    pub launch_first_flip_ms: i64,
    pub launch_last_flip_ms: i64,
    pub responses: [i64; LM_MAX_RESPONSES],
    pub seen_pids: [u64; LM_SEEN_PIDS],
    pub launches: [LmLaunch; LM_MAX_LAUNCHES],
    pub touching: i32,
    pub touch_has_start: i32,
    pub touch_start_x: i32,
    pub touch_start_y: i32,
    pub touch_moved: i32,
    pub touch_dismissed: i32,
    pub has_release: i32,
    pub release_consumed: i32,
    pub resp_pending: i32,
    pub launch_active: i32,
    pub resp_count: u32,
    pub resp_stored: u32,
    pub seen_pid_count: u32,
    pub launch_stored: u32,
    pub launch_incomplete: u32,
    pub launch_kind: u8,
    pub _pad: [u8; 3],
}

impl Default for LaunchMetrics {
    fn default() -> Self {
        Self {
            last_release_ms: 0,
            resp_down_ms: 0,
            active_pid: 0,
            launch_release_ms: 0,
            launch_active_ms: 0,
            launch_first_flip_ms: 0,
            launch_last_flip_ms: 0,
            responses: [0; LM_MAX_RESPONSES],
            seen_pids: [0; LM_SEEN_PIDS],
            launches: [LmLaunch::default(); LM_MAX_LAUNCHES],
            touching: 0,
            touch_has_start: 0,
            touch_start_x: 0,
            touch_start_y: 0,
            touch_moved: 0,
            touch_dismissed: 0,
            has_release: 0,
            release_consumed: 0,
            resp_pending: 0,
            launch_active: 0,
            resp_count: 0,
            resp_stored: 0,
            seen_pid_count: 0,
            launch_stored: 0,
            launch_incomplete: 0,
            launch_kind: 0,
            _pad: [0; 3],
        }
    }
}

fn sort_i64(values: &mut [i64]) {
    for i in 1..values.len() {
        let key = values[i];
        let mut j = i;
        while j > 0 && values[j - 1] > key {
            values[j] = values[j - 1];
            j -= 1;
        }
        values[j] = key;
    }
}

pub fn percentile(values: &[i64], pct: u32) -> i64 {
    let n = values.len().min(LM_MAX_RESPONSES);
    if n == 0 {
        return 0;
    }
    let mut sorted = [0i64; LM_MAX_RESPONSES];
    sorted[..n].copy_from_slice(&values[..n]);
    sort_i64(&mut sorted[..n]);
    let rank = ((n as u64).saturating_mul(u64::from(pct)).saturating_add(99)) / 100;
    let rank = (rank as usize).clamp(1, n);
    sorted[rank - 1]
}

impl LaunchMetrics {
    fn record_response(&mut self, elapsed_ms: i64) {
        let clamped = elapsed_ms.clamp(0, LM_RESPONSE_CAP_MS);
        let stored = self.resp_stored as usize;
        if stored < LM_MAX_RESPONSES {
            self.responses[stored] = clamped;
            self.resp_stored += 1;
        } else {
            self.responses[(self.resp_count as usize) % LM_MAX_RESPONSES] = clamped;
        }
        self.resp_count += 1;
    }

    fn seen_pid(&mut self, pid: u64) -> bool {
        let count = (self.seen_pid_count as usize).min(LM_SEEN_PIDS);
        if self.seen_pids[..count].contains(&pid) {
            return true;
        }
        if count < LM_SEEN_PIDS {
            self.seen_pids[count] = pid;
            self.seen_pid_count += 1;
        }
        false
    }

    fn finish_launch(&mut self) {
        if self.launch_active == 0 {
            return;
        }
        if self.launch_first_flip_ms >= 0 {
            let mut active_ms = (self.launch_active_ms - self.launch_release_ms).max(0);
            let mut flip_ms = (self.launch_first_flip_ms - self.launch_release_ms).max(active_ms);
            let settle_ms = (self.launch_last_flip_ms - self.launch_release_ms)
                .max(flip_ms)
                .min(LM_SETTLE_CAP_MS);
            if flip_ms > settle_ms {
                flip_ms = settle_ms;
            }
            if active_ms > flip_ms {
                active_ms = flip_ms;
            }
            let stored = self.launch_stored as usize;
            if stored < LM_MAX_LAUNCHES {
                self.launches[stored] = LmLaunch {
                    active_ms,
                    flip_ms,
                    settle_ms,
                    kind: self.launch_kind,
                    _pad: [0; 7],
                };
                self.launch_stored += 1;
            }
        } else {
            self.launch_incomplete += 1;
        }
        self.launch_active = 0;
        self.launch_kind = 0;
        self.launch_first_flip_ms = -1;
        self.launch_last_flip_ms = -1;
    }

    pub fn touch_pos(&mut self, now_ms: i64, touching: bool, has_pos: bool, x: i32, y: i32) {
        if touching && self.touching == 0 {
            self.resp_pending = 1;
            self.resp_down_ms = now_ms;
            self.touch_has_start = i32::from(has_pos);
            self.touch_start_x = x;
            self.touch_start_y = y;
            self.touch_moved = 0;
            self.touch_dismissed = 0;
        } else if touching && self.touching != 0 && has_pos {
            if self.touch_has_start == 0 {
                self.touch_has_start = 1;
                self.touch_start_x = x;
                self.touch_start_y = y;
            } else {
                let dx = x.wrapping_sub(self.touch_start_x).saturating_abs();
                let dy = y.wrapping_sub(self.touch_start_y).saturating_abs();
                if dx > LM_TAP_SLOP_PX || dy > LM_TAP_SLOP_PX {
                    self.touch_moved = 1;
                }
            }
        } else if !touching && self.touching != 0 {
            self.has_release = 1;
            self.last_release_ms = now_ms;
            // Only a stationary non-dismiss tap may arm launch attribution.
            // Boost still sees every release.
            self.release_consumed = i32::from(self.touch_moved != 0 || self.touch_dismissed != 0);
            self.touch_has_start = 0;
            self.touch_moved = 0;
            self.touch_dismissed = 0;
        }
        self.touching = i32::from(touching);
    }

    pub fn touch_cancel(&mut self) {
        if self.touching == 0 {
            // An ignored or never-forwarded touch must not clear a prior
            // valid tap's pending response or armed launch release.
            return;
        }
        self.touching = 0;
        self.resp_pending = 0;
        self.release_consumed = 1;
        self.touch_has_start = 0;
        self.touch_moved = 0;
        self.touch_dismissed = 0;
    }

    /// Returns `1` when a new non-zero app PID became active (promote),
    /// `-1` when returning to Home / no active app (demote), or `0` otherwise.
    pub fn active_window(&mut self, now_ms: i64, pid: u64) -> i32 {
        if pid == self.active_pid {
            return 0;
        }
        let prev = self.active_pid;
        self.active_pid = pid;
        if pid == 0 {
            self.finish_launch();
            if prev != 0 {
                self.release_consumed = 1;
                if self.touching != 0 {
                    self.touch_dismissed = 1;
                }
                return -1;
            }
            return 0;
        }
        self.finish_launch();
        let seen = self.seen_pid(pid);
        if self.has_release != 0
            && self.release_consumed == 0
            && now_ms >= self.last_release_ms
            && now_ms - self.last_release_ms <= LM_RELEASE_WINDOW_MS
        {
            self.release_consumed = 1;
            self.launch_active = 1;
            self.launch_kind = if !seen {
                b'c'
            } else if prev == 0 {
                b'r'
            } else {
                b'w'
            };
            self.launch_release_ms = self.last_release_ms;
            self.launch_active_ms = now_ms;
            self.launch_first_flip_ms = -1;
            self.launch_last_flip_ms = -1;
        }
        1
    }

    pub fn flip(&mut self, read_start_ms: i64, flip_done_ms: i64) {
        // Require the frame read to start at or after touch-down so an
        // already-in-flight frame is never misattributed as touch response.
        if self.resp_pending != 0
            && read_start_ms >= self.resp_down_ms
            && flip_done_ms >= self.resp_down_ms
        {
            self.record_response(flip_done_ms - self.resp_down_ms);
            self.resp_pending = 0;
        }
        if self.launch_active == 0 {
            return;
        }
        if read_start_ms < self.launch_active_ms || flip_done_ms < self.launch_active_ms {
            return;
        }
        if self.launch_first_flip_ms < 0 {
            self.launch_first_flip_ms = flip_done_ms;
            self.launch_last_flip_ms = flip_done_ms;
            return;
        }
        if flip_done_ms - self.launch_last_flip_ms >= LM_SETTLE_QUIET_MS {
            self.finish_launch();
            return;
        }
        if flip_done_ms - self.launch_release_ms >= LM_SETTLE_CAP_MS {
            self.launch_last_flip_ms = self.launch_release_ms + LM_SETTLE_CAP_MS;
            self.finish_launch();
            return;
        }
        if flip_done_ms > self.launch_last_flip_ms {
            self.launch_last_flip_ms = flip_done_ms;
        }
    }

    pub fn tick(&mut self, now_ms: i64) {
        if self.resp_pending != 0 && now_ms - self.resp_down_ms >= LM_RESPONSE_CAP_MS {
            self.record_response(LM_RESPONSE_CAP_MS);
            self.resp_pending = 0;
        }
        if self.launch_active == 0 {
            return;
        }
        if self.launch_first_flip_ms >= 0
            && now_ms - self.launch_last_flip_ms >= LM_SETTLE_QUIET_MS
        {
            self.finish_launch();
        } else if now_ms - self.launch_release_ms >= LM_SETTLE_CAP_MS {
            self.finish_launch();
        }
    }

    pub fn format(&mut self, out: &mut impl Write) -> fmt::Result {
        self.finish_launch();
        let ln = (self.launch_stored as usize).min(LM_MAX_LAUNCHES);
        let mut act = [0i64; LM_MAX_LAUNCHES];
        let mut flp = [0i64; LM_MAX_LAUNCHES];
        let mut stl = [0i64; LM_MAX_LAUNCHES];
        let mut cold = 0u32;
        let mut resume = 0u32;
        let mut sw = 0u32;
        for (i, item) in self.launches[..ln].iter().enumerate() {
            act[i] = item.active_ms;
            flp[i] = item.flip_ms;
            stl[i] = item.settle_ms;
            match item.kind {
                b'c' => cold += 1,
                b'r' => resume += 1,
                b'w' => sw += 1,
                _ => {}
            }
        }
        let act_p50 = percentile(&act[..ln], 50);
        let flp_p50 = percentile(&flp[..ln], 50);
        let stl_p50 = percentile(&stl[..ln], 50);
        let resp_stored = (self.resp_stored as usize).min(LM_MAX_RESPONSES);
        let resp_p50 = percentile(&self.responses[..resp_stored], 50);
        let resp_p95 = percentile(&self.responses[..resp_stored], 95);
        let resp_max = percentile(&self.responses[..resp_stored], 100);
        writeln!(
            out,
            "WM launch n={ln} cold={cold} resume={resume} switch={sw} active_p50={act_p50} flip_p50={flp_p50} settle_p50={stl_p50} incomplete={}",
            self.launch_incomplete
        )?;
        if ln > 0 {
            write!(out, "WM launch_ms k=")?;
            for (i, item) in self.launches[..ln].iter().enumerate() {
                if i > 0 {
                    out.write_str(",")?;
                }
                out.write_char(item.kind as char)?;
            }
            write!(out, " a=")?;
            for (i, item) in self.launches[..ln].iter().enumerate() {
                if i > 0 {
                    out.write_str(",")?;
                }
                write!(out, "{}", item.active_ms)?;
            }
            write!(out, " f=")?;
            for (i, item) in self.launches[..ln].iter().enumerate() {
                if i > 0 {
                    out.write_str(",")?;
                }
                write!(out, "{}", item.flip_ms)?;
            }
            write!(out, " s=")?;
            for (i, item) in self.launches[..ln].iter().enumerate() {
                if i > 0 {
                    out.write_str(",")?;
                }
                write!(out, "{}", item.settle_ms)?;
            }
            out.write_str("\n")?;
        }
        writeln!(
            out,
            "WM response n={} p50={resp_p50} p95={resp_p95} max={resp_max}",
            self.resp_count
        )
    }
}
