// SPDX-License-Identifier: GPL-2.0-or-later
//! Generic interaction governor state machine for Linux 7.3.9 xbridge.
//! Decisions use only touch state, changed frames, cgroup membership and
//! aggregate apps CPU usage. No app names, window classes or scene labels.
#![forbid(unsafe_code)]

use core::fmt::{self, Write};

pub const BOOST_LATENCY_US: i32 = 1000;

pub const BOOST_IDLE: i32 = 0;
pub const BOOST_INTERACT: i32 = 1;
pub const BOOST_LAUNCH: i32 = 2;

pub const BOOST_LAUNCH_MS: i64 = 2000;
pub const BOOST_LAUNCH_CAP_MS: i64 = 4000;
pub const BOOST_INTERACT_TAIL_MS: i64 = 300;
pub const BOOST_FRAME_TAIL_MS: i64 = 100;
pub const BOOST_FRAME_RECENT_MS: i64 = 5000;
pub const BOOST_BUSY_INTERVAL_MS: i64 = 100;

pub const BOOST_OFF_UCLAMP: u32 = 1;
pub const BOOST_OFF_QOS: u32 = 2;
pub const BOOST_OFF_GPU: u32 = 4;
pub const BOOST_OFF_CGROUP: u32 = 8;

/// Hardware callback boundary. `None` means the caller did not supply that
/// callback; `Some(true)` / `Some(Ok(v))` reports success; `Some(false)` /
/// `Some(Err(()))` reports a failure.
pub trait Hardware {
    fn set_uclamp(&mut self, level: i32) -> Option<bool>;
    fn set_qos(&mut self, enable: bool, latency_us: i32) -> Option<bool>;
    fn set_gpu(&mut self, enable: bool) -> Option<bool>;
    fn read_apps_usage_us(&mut self) -> Option<Result<u64, ()>>;
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct BoostInputs {
    pub last_release_ms: i64,
    pub last_frame_ms: i64,
    pub last_activation_ms: i64,
    pub touching: i32,
    pub has_release: i32,
    pub has_frame: i32,
    pub has_activation: i32,
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct BoostState {
    pub last_ms: i64,
    pub idle_ms: i64,
    pub interact_ms: i64,
    pub launch_ms: i64,
    pub last_busy_ms: i64,
    pub last_usage_us: u64,
    pub level: i32,
    pub uclamp_applied: i32,
    pub qos_applied: i32,
    pub gpu_applied: i32,
    pub initialized: i32,
    pub busy_primed: i32,
    pub apps_busy: i32,
    pub transitions: u32,
    pub promotions: u32,
    pub demotions: u32,
    pub qos_hits: u32,
    pub gpu_hits: u32,
    pub errors: u32,
    pub off: u32,
}

pub fn parse_cgroup_kind(bytes: &[u8]) -> i32 {
    for line in bytes.split(|&b| b == b'\n') {
        if let Some(rest) = line.strip_prefix(b"0::/ui")
            && (rest.is_empty() || rest[0] == b'/')
        {
            return 1;
        }
        if let Some(rest) = line.strip_prefix(b"0::/apps")
            && (rest.is_empty() || rest[0] == b'/')
        {
            return 2;
        }
        if let Some(rest) = line.strip_prefix(b"0::/fg")
            && (rest.is_empty() || rest[0] == b'/')
        {
            return 2;
        }
    }
    0
}

pub fn parse_cgroup_is_apps(bytes: &[u8]) -> i32 {
    for line in bytes.split(|&b| b == b'\n') {
        if line == b"0::/apps" {
            return 1;
        }
    }
    0
}

pub(super) fn parse_u64_prefix(bytes: &[u8]) -> Option<(u64, &[u8])> {
    let mut digits = 0usize;
    let mut val = 0u64;
    let mut overflow = false;
    while digits < bytes.len() && bytes[digits].is_ascii_digit() {
        let d = u64::from(bytes[digits] - b'0');
        match val.checked_mul(10).and_then(|v| v.checked_add(d)) {
            Some(next) => val = next,
            None => overflow = true,
        }
        digits += 1;
    }
    if digits == 0 || overflow {
        return None;
    }
    Some((val, &bytes[digits..]))
}

pub fn parse_cpu_stat_usage(bytes: &[u8]) -> Option<u64> {
    for line in bytes.split(|&b| b == b'\n') {
        if let Some(rest) = line.strip_prefix(b"usage_usec ") {
            return parse_u64_prefix(rest).map(|(v, _)| v);
        }
    }
    None
}

pub fn pick_gpu_freq(bytes: &[u8], max_freq: u64) -> u64 {
    if max_freq == 0 {
        return 0;
    }
    let target = max_freq.saturating_mul(3).saturating_add(4) / 5;
    let mut best = 0u64;
    let mut rest = bytes;
    while !rest.is_empty() {
        let skip = rest
            .iter()
            .position(|b| !matches!(b, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c));
        let Some(pos) = skip else {
            break;
        };
        rest = &rest[pos..];
        let Some((freq, next)) = parse_u64_prefix(rest) else {
            break;
        };
        if freq >= target && (best == 0 || freq < best) {
            best = freq;
        }
        rest = next;
    }
    best
}

fn min_deadline(best: &mut i64, candidate: i64, now_ms: i64) {
    if candidate <= now_ms {
        return;
    }
    if *best == 0 || candidate < *best {
        *best = candidate;
    }
}

pub fn target_level(now_ms: i64, input: &BoostInputs, apps_busy: bool) -> i32 {
    let has_rel = input.has_release != 0 && now_ms >= input.last_release_ms;
    if has_rel
        && (now_ms < input.last_release_ms.saturating_add(BOOST_LAUNCH_MS)
            || (now_ms < input.last_release_ms.saturating_add(BOOST_LAUNCH_CAP_MS) && apps_busy))
    {
        return BOOST_LAUNCH;
    }
    let recent = (has_rel && now_ms < input.last_release_ms.saturating_add(BOOST_FRAME_RECENT_MS))
        || (input.has_activation != 0
            && now_ms >= input.last_activation_ms
            && now_ms < input.last_activation_ms.saturating_add(BOOST_FRAME_RECENT_MS));
    let frame_active = input.has_frame != 0
        && now_ms >= input.last_frame_ms
        && now_ms < input.last_frame_ms.saturating_add(BOOST_FRAME_TAIL_MS)
        && recent;
    if input.touching != 0
        || (has_rel && now_ms < input.last_release_ms.saturating_add(BOOST_INTERACT_TAIL_MS))
        || frame_active
    {
        return BOOST_INTERACT;
    }
    BOOST_IDLE
}

impl BoostState {
    pub fn configure(&mut self, groups: bool, gpu: bool) {
        if !groups {
            self.off |= BOOST_OFF_CGROUP | BOOST_OFF_UCLAMP;
        }
        if !gpu {
            self.off |= BOOST_OFF_GPU;
        }
    }

    pub fn account_time(&mut self, now_ms: i64) {
        if self.initialized == 0 {
            self.initialized = 1;
            self.last_ms = now_ms;
            return;
        }
        let dt = (now_ms - self.last_ms).max(0);
        self.last_ms = now_ms;
        if self.level == BOOST_LAUNCH {
            self.launch_ms += dt;
        } else if self.level == BOOST_INTERACT {
            self.interact_ms += dt;
        } else {
            self.idle_ms += dt;
        }
    }

    pub fn sample_busy<'a>(
        &mut self,
        now_ms: i64,
        input: &BoostInputs,
        hw: Option<&mut (dyn Hardware + 'a)>,
    ) {
        let in_launch_window = input.has_release != 0
            && now_ms >= input.last_release_ms
            && now_ms < input.last_release_ms.saturating_add(BOOST_LAUNCH_CAP_MS);
        if !in_launch_window || self.off & BOOST_OFF_CGROUP != 0 {
            self.busy_primed = 0;
            self.apps_busy = 0;
            return;
        }
        let Some(hw) = hw else {
            self.apps_busy = 0;
            return;
        };
        let elapsed_ms = now_ms - self.last_busy_ms;
        if self.busy_primed != 0 && elapsed_ms < BOOST_BUSY_INTERVAL_MS {
            return;
        }
        let Some(result) = hw.read_apps_usage_us() else {
            self.apps_busy = 0;
            return;
        };
        let Ok(usage) = result else {
            // Drop the previous baseline so the next successful read cannot
            // attribute multiple intervals of CPU time to a single elapsed_ms.
            self.busy_primed = 0;
            self.apps_busy = 0;
            self.last_busy_ms = now_ms;
            self.errors += 1;
            return;
        };
        if self.busy_primed == 0 || elapsed_ms <= 0 {
            self.busy_primed = 1;
            self.last_usage_us = usage;
            self.last_busy_ms = now_ms;
            self.apps_busy = 0;
            return;
        }
        let delta = usage.saturating_sub(self.last_usage_us);
        self.last_usage_us = usage;
        self.last_busy_ms = now_ms;
        // Normalize CPU time by the actual elapsed interval: >= 20% utilization.
        self.apps_busy = i32::from(delta.saturating_mul(5) >= (elapsed_ms as u64).saturating_mul(1000));
    }

    /// Always attempt to restore every subsystem whose applied state is not
    /// IDLE, even if `self.off` has disabled future boosts.
    pub fn restore_subsystems<'a>(&mut self, hw: &mut (dyn Hardware + 'a)) {
        if self.uclamp_applied != BOOST_IDLE
            && let Some(ok) = hw.set_uclamp(BOOST_IDLE)
        {
            if ok {
                self.uclamp_applied = BOOST_IDLE;
            } else {
                self.uclamp_applied = -1;
                self.errors += 1;
            }
        }
        if self.qos_applied != 0
            && let Some(ok) = hw.set_qos(false, 0)
        {
            if ok {
                self.qos_applied = 0;
            } else {
                self.qos_applied = -1;
                self.errors += 1;
            }
        }
        if self.gpu_applied != 0
            && let Some(ok) = hw.set_gpu(false)
        {
            if ok {
                self.gpu_applied = 0;
            } else {
                self.gpu_applied = -1;
                self.errors += 1;
            }
        }
    }

    pub fn apply_level<'a>(&mut self, next: i32, hw: Option<&mut (dyn Hardware + 'a)>) {
        if next == self.level {
            if next == BOOST_IDLE
                && (self.uclamp_applied != BOOST_IDLE
                    || self.qos_applied != 0
                    || self.gpu_applied != 0)
                && let Some(hw) = hw
            {
                self.restore_subsystems(hw);
            }
            return;
        }
        self.level = next;
        self.transitions += 1;
        let Some(hw) = hw else {
            return;
        };
        if next == BOOST_IDLE {
            self.restore_subsystems(hw);
            return;
        }
        if (self.off & BOOST_OFF_UCLAMP) == 0
            && self.uclamp_applied != next
            && let Some(ok) = hw.set_uclamp(next)
        {
            if ok {
                self.uclamp_applied = next;
            } else {
                self.off |= BOOST_OFF_UCLAMP;
                self.errors += 1;
                self.uclamp_applied = if hw.set_uclamp(BOOST_IDLE) == Some(true) {
                    BOOST_IDLE
                } else {
                    -1
                };
            }
        }
        if (self.off & BOOST_OFF_QOS) == 0
            && self.qos_applied != 1
            && let Some(ok) = hw.set_qos(true, BOOST_LATENCY_US)
        {
            if ok {
                self.qos_applied = 1;
                self.qos_hits += 1;
            } else {
                self.off |= BOOST_OFF_QOS;
                self.errors += 1;
            }
        }
        if (self.off & BOOST_OFF_GPU) == 0
            && self.gpu_applied != 1
            && let Some(ok) = hw.set_gpu(true)
        {
            if ok {
                self.gpu_applied = 1;
                self.gpu_hits += 1;
            } else {
                self.off |= BOOST_OFF_GPU;
                self.errors += 1;
                self.gpu_applied = if hw.set_gpu(false) == Some(true) { 0 } else { -1 };
            }
        }
    }

    /// Advances the state machine and returns the next deadline timestamp (ms),
    /// or `0` if no timer wakeup is required.
    pub fn step<'a>(
        &mut self,
        now_ms: i64,
        input: &BoostInputs,
        mut hw: Option<&mut (dyn Hardware + 'a)>,
    ) -> i64 {
        self.account_time(now_ms);
        self.sample_busy(
            now_ms,
            input,
            match hw {
                Some(ref mut h) => Some(&mut **h),
                None => None,
            },
        );
        let target = target_level(now_ms, input, self.apps_busy != 0);
        self.apply_level(target, hw);

        let mut deadline = 0i64;
        let has_rel = input.has_release != 0 && now_ms >= input.last_release_ms;
        if target == BOOST_LAUNCH {
            if has_rel && now_ms < input.last_release_ms.saturating_add(BOOST_LAUNCH_MS) {
                min_deadline(
                    &mut deadline,
                    input.last_release_ms.saturating_add(BOOST_LAUNCH_MS),
                    now_ms,
                );
                min_deadline(
                    &mut deadline,
                    input
                        .last_release_ms
                        .saturating_add(BOOST_LAUNCH_MS - BOOST_BUSY_INTERVAL_MS),
                    now_ms,
                );
            } else if has_rel && now_ms < input.last_release_ms.saturating_add(BOOST_LAUNCH_CAP_MS)
            {
                min_deadline(
                    &mut deadline,
                    input.last_release_ms.saturating_add(BOOST_LAUNCH_CAP_MS),
                    now_ms,
                );
                min_deadline(
                    &mut deadline,
                    self.last_busy_ms.saturating_add(BOOST_BUSY_INTERVAL_MS),
                    now_ms,
                );
            }
        } else if target == BOOST_INTERACT && input.touching == 0 {
            if has_rel {
                min_deadline(
                    &mut deadline,
                    input.last_release_ms.saturating_add(BOOST_INTERACT_TAIL_MS),
                    now_ms,
                );
            }
            if input.has_frame != 0 && now_ms >= input.last_frame_ms {
                min_deadline(
                    &mut deadline,
                    input.last_frame_ms.saturating_add(BOOST_FRAME_TAIL_MS),
                    now_ms,
                );
            }
            if has_rel {
                min_deadline(
                    &mut deadline,
                    input.last_release_ms.saturating_add(BOOST_FRAME_RECENT_MS),
                    now_ms,
                );
            }
            if input.has_activation != 0 && now_ms >= input.last_activation_ms {
                min_deadline(
                    &mut deadline,
                    input
                        .last_activation_ms
                        .saturating_add(BOOST_FRAME_RECENT_MS),
                    now_ms,
                );
            }
        }
        deadline
    }

    pub fn restore_idle<'a>(&mut self, now_ms: i64, hw: Option<&mut (dyn Hardware + 'a)>) {
        self.account_time(now_ms);
        if self.level != BOOST_IDLE {
            self.level = BOOST_IDLE;
            self.transitions += 1;
        }
        if let Some(hw) = hw {
            self.restore_subsystems(hw);
        }
    }

    pub fn format_summary(&self, out: &mut impl Write) -> fmt::Result {
        writeln!(
            out,
            "WM boost idle={} act={} launch={} tr={} pro={} dem={} qos={} gpu={} err={} off={}",
            self.idle_ms,
            self.interact_ms,
            self.launch_ms,
            self.transitions,
            self.promotions,
            self.demotions,
            self.qos_hits,
            self.gpu_hits,
            self.errors,
            self.off
        )
    }
}
