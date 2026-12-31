// SPDX-License-Identifier: GPL-2.0-or-later
use super::{
    BufWriter, boost_format_summary, boost_latency_us, lm_format,
};
use super::boost::{
    BOOST_IDLE, BOOST_INTERACT, BOOST_LATENCY_US, BOOST_LAUNCH, BOOST_OFF_GPU, BOOST_OFF_UCLAMP,
    BoostInputs, BoostState, Hardware, parse_cgroup_is_apps, parse_cgroup_kind,
    parse_cpu_stat_usage, pick_gpu_freq,
};
use super::focus::{BOOST_FOCUS_RETRIES, FocusIo, FocusState, IoErr, apply_focus};
use super::metrics::{LM_MAX_LAUNCHES, LM_TAP_SLOP_PX, LaunchMetrics, percentile};
use super::pid_cache::{PID_CACHE_CAP, PidCache};
use core::ffi::{CStr, c_char};
use core::mem::MaybeUninit;
use std::fmt::Write as _;

#[derive(Default)]
struct FakeHw {
    uclamp_calls: u32,
    qos_calls: u32,
    gpu_calls: u32,
    fail_uclamp_nonidle: bool,
    fail_qos: bool,
    fail_gpu_enable: bool,
    fail_gpu_disable_once: bool,
    last_uclamp: i32,
    last_qos_on: bool,
    last_qos_us: i32,
    last_gpu_on: bool,
    usage_us: u64,
    usage_reads: u32,
    fail_usage: bool,
}

impl Hardware for FakeHw {
    fn set_uclamp(&mut self, _applied: i32, level: i32) -> Option<bool> {
        self.uclamp_calls += 1;
        if level != BOOST_IDLE && self.fail_uclamp_nonidle {
            return Some(false);
        }
        self.last_uclamp = level;
        Some(true)
    }

    fn set_qos(&mut self, enable: bool, latency_us: i32) -> Option<bool> {
        self.qos_calls += 1;
        if enable && self.fail_qos {
            return Some(false);
        }
        self.last_qos_on = enable;
        self.last_qos_us = latency_us;
        Some(true)
    }

    fn set_gpu(&mut self, enable: bool) -> Option<bool> {
        self.gpu_calls += 1;
        if enable && self.fail_gpu_enable {
            return Some(false);
        }
        if !enable && self.fail_gpu_disable_once {
            self.fail_gpu_disable_once = false;
            return Some(false);
        }
        self.last_gpu_on = enable;
        Some(true)
    }

    fn read_apps_usage_us(&mut self) -> Option<Result<u64, ()>> {
        self.usage_reads += 1;
        if self.fail_usage {
            Some(Err(()))
        } else {
            Some(Ok(self.usage_us))
        }
    }
}

#[test]
fn boost_parsers_match_c_semantics() {
    let a630 = b"257000000 342000000 414000000 520000000 596000000 675000000 710000000\n";
    assert_eq!(pick_gpu_freq(a630, 710_000_000), 710_000_000);
    assert_eq!(pick_gpu_freq(a630, 651_000_000), 596_000_000);
    assert_eq!(pick_gpu_freq(b"600 400 900 500", 580), 500);
    assert_eq!(pick_gpu_freq(b"600 700", 500), 0);
    assert_eq!(pick_gpu_freq(b"600MHz", 710), 0);
    assert_eq!(pick_gpu_freq(b"", 710_000_000), 0);
    assert_eq!(pick_gpu_freq(a630, 0), 0);
    assert_eq!(pick_gpu_freq(b"600 bad 500\n", 710), 0);
    assert_eq!(pick_gpu_freq(b"99999999999999999999999999 500", 710), 0);

    assert_eq!(parse_cgroup_kind(b"0::/ui\n"), 1);
    assert_eq!(parse_cgroup_kind(b"0::/ui/sub"), 1);
    assert_eq!(parse_cgroup_kind(b"0::/apps\n"), 2);
    assert_eq!(parse_cgroup_kind(b"0::/fg\n"), 2);
    assert_eq!(parse_cgroup_kind(b"0::/fg/sub\n"), 2);
    assert_eq!(parse_cgroup_kind(b"0::/ui2\n"), 0);
    assert_eq!(parse_cgroup_kind(b"0::/\n"), 0);
    assert_eq!(parse_cgroup_is_apps(b"0::/apps\n"), 1);
    assert_eq!(parse_cgroup_is_apps(b"0::/apps"), 1);
    assert_eq!(parse_cgroup_is_apps(b"0::/apps/sub\n"), 0);
    assert_eq!(parse_cgroup_is_apps(b"0::/fg\n"), 0);

    assert_eq!(
        parse_cpu_stat_usage(b"usage_usec 123456\nuser_usec 100\n"),
        Some(123_456)
    );
    assert_eq!(parse_cpu_stat_usage(b"usage_usec abc\n"), None);
    assert_eq!(
        parse_cpu_stat_usage(b"usage_usec 99999999999999999999999999\n"),
        None
    );
    assert_eq!(parse_cpu_stat_usage(b"user_usec 100\n"), None);
}

#[test]
fn sustained_flips_need_no_touch_and_expire_from_the_last_real_page() {
    let mut state = BoostState::default();
    let mut hw = FakeHw::default();
    let mut input = BoostInputs {
        has_frame: 1,
        ..BoostInputs::default()
    };

    // Sparse updates and multiple observations of a single flip stay idle.
    for stamp in [0, 1000, 2000, 3000, 3017] {
        input.last_frame_ms = stamp;
        for now in stamp..stamp + 5 {
            assert_eq!(state.step(now, &input, Some(&mut hw)), 0);
            assert_eq!(state.level, BOOST_IDLE);
        }
    }
    input.last_frame_ms = 3034;
    assert_eq!(state.step(3036, &input, Some(&mut hw)), 3134);
    assert_eq!(state.level, BOOST_INTERACT);
    for now in (3051..10_000).step_by(17) {
        input.last_frame_ms = now;
        assert_eq!(state.step(now, &input, Some(&mut hw)), now + 100);
    }
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (1, 1, 1));
    assert_eq!(hw.usage_reads, 0);
    let end = input.last_frame_ms + 100;
    assert_eq!(state.step(end, &input, Some(&mut hw)), 0);
    assert_eq!(state.level, BOOST_IDLE);
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (2, 2, 2));
    // No old stamp, time reversal or two isolated frames can re-arm it.
    for stamp in [end + 3000, end + 10, end + 9, end + 42, end + 99, end + 140] {
        input.last_frame_ms = stamp;
        state.step(stamp.min(end + 140), &input, Some(&mut hw));
        assert_eq!(state.level, BOOST_IDLE);
    }
}

#[test]
fn frame_pacing_outlives_launch_without_keeping_unfocused_apps_boosted() {
    let mut state = BoostState::default();
    let mut hw = FakeHw::default();
    let mut input = BoostInputs {
        has_release: 1,
        has_frame: 1,
        ..BoostInputs::default()
    };
    // At 20 Hz a stream can cross both the release and recency boundaries.
    // Changing only the CPU groups must not bounce GPU or latency requests.
    for now in (0..=5500).step_by(50) {
        input.last_frame_ms = now;
        hw.usage_us = now.min(400) as u64 * 250;
        let deadline = state.step(now, &input, Some(&mut hw));
        if now < 100 {
            assert_eq!(state.level, BOOST_INTERACT);
            assert_eq!(deadline, 100);
        } else if now < 500 {
            assert_eq!(state.level, BOOST_LAUNCH);
        } else {
            assert_eq!(state.level, BOOST_INTERACT);
            assert_eq!(deadline, now + 100);
        }
    }
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (3, 1, 1));
    assert_eq!(state.step(5600, &input, Some(&mut hw)), 0);
    assert_eq!(state.level, BOOST_IDLE);
    for now in [5601, 5652, 5703] {
        input.last_frame_ms = now;
        assert_eq!(state.step(now, &input, Some(&mut hw)), 0);
    }
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (4, 2, 2));
}

#[test]
fn quiet_release_keeps_only_display_and_foreground_active_for_half_a_second() {
    let mut state = BoostState::default();
    let mut hw = FakeHw::default();
    let mut input = BoostInputs {
        has_release: 1,
        last_release_ms: 5000,
        ..BoostInputs::default()
    };
    assert_eq!(state.step(5000, &input, Some(&mut hw)), 5100);
    assert_eq!(state.level, BOOST_INTERACT);
    assert_eq!(state.step(5499, &input, Some(&mut hw)), 5500);
    assert_eq!(state.level, BOOST_INTERACT);
    assert_eq!(state.step(5500, &input, Some(&mut hw)), 0);
    assert_eq!(state.level, BOOST_IDLE);
    input.has_frame = 1;
    input.last_frame_ms = 5600;
    assert_eq!(state.step(5600, &input, Some(&mut hw)), 5700);
    assert_eq!(state.level, BOOST_INTERACT);
}

#[test]
fn launch_floor_requires_cpu_time_after_the_latest_release() {
    let mut state = BoostState::default();
    let mut hw = FakeHw::default();
    let mut input = BoostInputs {
        has_release: 1,
        last_release_ms: 10,
        ..BoostInputs::default()
    };
    assert_eq!(state.step(10, &input, Some(&mut hw)), 110);
    hw.usage_us = 19_999;
    assert_eq!(state.step(110, &input, Some(&mut hw)), 210);
    assert_eq!(state.level, BOOST_INTERACT);
    hw.usage_us += 20_000;
    assert_eq!(state.step(210, &input, Some(&mut hw)), 310);
    assert_eq!(state.level, BOOST_LAUNCH);
    // No delta or busy flag from the previous launch survives another release.
    input.last_release_ms = 230;
    hw.usage_us += 30_000;
    assert_eq!(state.step(230, &input, Some(&mut hw)), 330);
    assert_eq!(state.level, BOOST_INTERACT);
    hw.usage_us += 20_000;
    assert_eq!(state.step(329, &input, Some(&mut hw)), 330);
    assert_eq!(state.level, BOOST_INTERACT);
    assert_eq!(state.step(330, &input, Some(&mut hw)), 430);
    assert_eq!(state.level, BOOST_LAUNCH);
    assert_eq!(state.step(430, &input, Some(&mut hw)), 530);
    assert_eq!(state.level, BOOST_INTERACT);
    assert_eq!((hw.gpu_calls, hw.qos_calls), (1, 1));
}

#[test]
fn boost_transitions_busy_normalization_and_deadlines() {
    let mut hw = FakeHw::default();
    let mut s = BoostState::default();
    let mut input = BoostInputs::default();

    assert_eq!(s.step(100, &input, Some(&mut hw)), 0);
    assert_eq!(s.level, BOOST_IDLE);
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (0, 0, 0));

    input.touching = 1;
    assert_eq!(s.step(200, &input, Some(&mut hw)), 0);
    assert_eq!((s.level, s.uclamp_applied), (BOOST_INTERACT, BOOST_INTERACT));
    assert_eq!(hw.last_uclamp, BOOST_INTERACT);
    assert!(hw.last_qos_on && hw.last_gpu_on);
    assert_eq!(hw.last_qos_us, BOOST_LATENCY_US);
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (1, 1, 1));

    // Staying INTERACT emits no writes.
    assert_eq!(s.step(300, &input, Some(&mut hw)), 0);
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (1, 1, 1));

    // Keep the foreground floor during the first CPU measurement.
    input.touching = 0;
    input.has_release = 1;
    input.last_release_ms = 500;
    hw.usage_us = 100_000;
    assert_eq!(s.step(500, &input, Some(&mut hw)), 600);
    assert_eq!((s.level, hw.uclamp_calls), (BOOST_INTERACT, 1));
    hw.usage_us = 120_000;
    assert_eq!(s.step(600, &input, Some(&mut hw)), 700);
    assert_eq!((s.level, s.uclamp_applied), (BOOST_LAUNCH, BOOST_LAUNCH));
    assert_eq!(hw.last_uclamp, BOOST_LAUNCH);
    assert_eq!((hw.uclamp_calls, hw.qos_calls, hw.gpu_calls), (2, 1, 1));

    hw.usage_us = 180_000;
    assert_eq!(s.step(900, &input, Some(&mut hw)), 1000);
    assert_eq!(s.level, BOOST_LAUNCH);

    // 30 ms over 100 ms (30%) keeps LAUNCH alive.
    hw.usage_us = 210_000;
    assert_eq!(s.step(1000, &input, Some(&mut hw)), 1100);
    assert_eq!(s.level, BOOST_LAUNCH);

    // Elapsed-time normalization: 25 ms over 500 ms (5%) drops to IDLE.
    hw.usage_us = 235_000;
    assert_eq!(s.step(1500, &input, Some(&mut hw)), 0);
    assert_eq!((s.apps_busy, s.level, s.uclamp_applied), (0, BOOST_IDLE, BOOST_IDLE));
    assert_eq!((s.qos_applied, s.gpu_applied), (0, 0));

    // Elapsed-time normalization: 100 ms over 500 ms (20%) stays busy.
    hw.usage_us = 335_000;
    assert_eq!(s.step(2000, &input, Some(&mut hw)), 2100);
    assert_eq!((s.apps_busy, s.level), (1, BOOST_LAUNCH));

    // Cap expires at 4500 ms -> IDLE and restores every knob.
    assert_eq!(s.step(4500, &input, Some(&mut hw)), 0);
    assert_eq!(s.level, BOOST_IDLE);
    assert_eq!(hw.last_uclamp, BOOST_IDLE);
    assert!(!hw.last_qos_on && !hw.last_gpu_on);

    let mut summary = String::new();
    s.format_summary(&mut summary).unwrap();
    assert_eq!(
        summary,
        "WM boost idle=600 act=400 launch=3400 tr=5 pro=0 dem=0 qos=2 gpu=2 err=0 off=0\n"
    );
}

#[test]
fn boost_rollback_retry_recency_and_read_failure_reset() {
    // Partial uclamp failure rolls back immediately.
    let mut s = BoostState::default();
    let mut hw = FakeHw::default();
    let mut input = BoostInputs {
        touching: 1,
        ..BoostInputs::default()
    };
    s.step(100, &input, Some(&mut hw));
    assert_eq!(s.uclamp_applied, BOOST_INTERACT);
    hw.fail_uclamp_nonidle = true;
    input.touching = 0;
    input.has_release = 1;
    input.last_release_ms = 200;
    s.step(200, &input, Some(&mut hw));
    hw.usage_us = 20_000;
    s.step(300, &input, Some(&mut hw));
    assert_eq!((s.off, s.errors, s.uclamp_applied, hw.last_uclamp), (BOOST_OFF_UCLAMP, 1, BOOST_IDLE, BOOST_IDLE));

    // Failed GPU disable marks -1 and retries on restore_idle.
    let mut s = BoostState::default();
    let mut hw = FakeHw {
        fail_gpu_disable_once: true,
        ..FakeHw::default()
    };
    let mut input = BoostInputs {
        touching: 1,
        ..BoostInputs::default()
    };
    s.step(100, &input, Some(&mut hw));
    assert_eq!(s.gpu_applied, 1);
    input.touching = 0;
    s.step(200, &input, Some(&mut hw));
    assert_eq!((s.level, s.gpu_applied, s.errors, hw.last_gpu_on), (BOOST_IDLE, -1, 1, true));
    s.restore_idle(300, Some(&mut hw));
    assert_eq!((s.gpu_applied, hw.last_gpu_on), (0, false));

    // Frame extension gated by 5 s recency rule.
    let input = BoostInputs {
        has_release: 1,
        last_release_ms: 1000,
        has_frame: 1,
        last_frame_ms: 5950,
        ..BoostInputs::default()
    };
    let mut s = BoostState::default();
    let mut hw = FakeHw::default();
    assert_eq!(s.step(5980, &input, Some(&mut hw)), 6000);
    assert_eq!(s.level, BOOST_INTERACT);
    assert_eq!(s.step(6000, &input, Some(&mut hw)), 0);
    assert_eq!(s.level, BOOST_IDLE);

    // Read failure resets sampling baseline so steady 12% CPU never spikes.
    let mut s = BoostState::default();
    let mut hw = FakeHw::default();
    let input = BoostInputs {
        has_release: 1,
        last_release_ms: 0,
        ..BoostInputs::default()
    };
    s.step(100, &input, Some(&mut hw));
    assert_eq!((s.apps_busy, s.busy_primed, s.errors), (0, 1, 0));
    hw.fail_usage = true;
    hw.usage_us = 12_000;
    s.step(200, &input, Some(&mut hw));
    assert_eq!((s.apps_busy, s.busy_primed, s.errors), (0, 0, 1));
    hw.fail_usage = false;
    hw.usage_us = 36_000;
    s.step(300, &input, Some(&mut hw));
    assert_eq!((s.apps_busy, s.busy_primed, s.errors), (0, 1, 1));
    hw.usage_us = 48_000;
    s.step(400, &input, Some(&mut hw));
    assert_eq!((s.apps_busy, s.errors), (0, 1));
    assert_eq!(s.step(2000, &input, Some(&mut hw)), 0);
    assert_eq!(s.level, BOOST_IDLE);

    // Failure to enable GPU isolates only GPU.
    let mut s = BoostState::default();
    let mut hw = FakeHw {
        fail_gpu_enable: true,
        ..FakeHw::default()
    };
    let mut input = BoostInputs {
        touching: 1,
        ..BoostInputs::default()
    };
    s.step(100, &input, Some(&mut hw));
    assert_eq!((s.off, s.errors, s.qos_applied, s.uclamp_applied), (BOOST_OFF_GPU, 1, 1, BOOST_INTERACT));
    input.touching = 0;
    s.step(200, &input, Some(&mut hw));
    assert_eq!((s.qos_applied, s.uclamp_applied, s.gpu_applied), (0, BOOST_IDLE, 0));
}

#[test]
fn buf_writer_truncates_and_nul_terminates() {
    let mut raw = [MaybeUninit::<u8>::uninit(); 6];
    let mut writer = BufWriter::new(&mut raw);
    writer.write_str("abcdefghij").unwrap();
    let total = writer.finish();
    assert_eq!(total, 10);
    // SAFETY: all 6 bytes were initialized by `write_str` (first 5) and `finish` (trailing NUL).
    let initialized = unsafe { raw.map(|b| b.assume_init()) };
    assert_eq!(&initialized, b"abcde\0");

    let mut single = [MaybeUninit::<u8>::uninit(); 1];
    let mut writer = BufWriter::new(&mut single);
    writer.write_str("hi").unwrap();
    assert_eq!(writer.finish(), 2);
    // SAFETY: `finish` initialized byte 0 with NUL.
    assert_eq!(unsafe { single[0].assume_init() }, 0);
}

#[test]
fn uninit_c_buffers_and_latency_accessor_are_sound() {
    assert_eq!(boost_latency_us(), BOOST_LATENCY_US);

    let s = BoostState {
        idle_ms: 12,
        errors: 0,
        ..BoostState::default()
    };
    let mut boost_buf = [MaybeUninit::<c_char>::uninit(); 128];
    // SAFETY: `boost_buf` is valid for writes of 128 bytes.
    let len = unsafe { boost_format_summary(&s, boost_buf.as_mut_ptr().cast::<c_char>(), boost_buf.len()) };
    assert!(len > 0 && (len as usize) < boost_buf.len());
    // SAFETY: `boost_format_summary` initialized a NUL-terminated string within `boost_buf`.
    let text = unsafe { CStr::from_ptr(boost_buf.as_ptr().cast::<c_char>()) }.to_str().unwrap();
    assert!(text.starts_with("WM boost idle=12 "));

    let mut m = LaunchMetrics::default();
    let mut lm_buf = [MaybeUninit::<c_char>::uninit(); 256];
    // SAFETY: `lm_buf` is valid for writes of 256 bytes.
    let len = unsafe { lm_format(&mut m, lm_buf.as_mut_ptr().cast::<c_char>(), lm_buf.len()) };
    assert!(len > 0 && (len as usize) < lm_buf.len());
    // SAFETY: `lm_format` initialized a NUL-terminated string within `lm_buf`.
    let text = unsafe { CStr::from_ptr(lm_buf.as_ptr().cast::<c_char>()) }.to_str().unwrap();
    assert!(text.contains("WM launch n=0 ") && text.contains("WM response n=0 "));
}

#[test]
fn pid_cache_tracks_watches_invalidates_xid_reuse_and_refuses_unwatched() {
    let mut cache = PidCache::default();
    cache.begin_scan();
    let first = cache.prepare_lookup(100);
    assert_eq!((first.pid, first.need_watch, first.cacheable), (0, 1, 1));
    cache.store(100, 0); // never cache 0
    assert_eq!(cache.prepare_lookup(100).pid, 0);
    cache.store(100, 4242);
    let hit = cache.prepare_lookup(100);
    assert_eq!((hit.pid, hit.need_watch, hit.cacheable), (4242, 0, 1));

    // PropertyNotify keeps the watch slot while dropping the cached PID.
    cache.invalidate_property(100);
    let miss = cache.prepare_lookup(100);
    assert_eq!((miss.pid, miss.need_watch, miss.cacheable), (0, 0, 1));
    cache.store(100, 4343);
    assert_eq!(cache.prepare_lookup(100).pid, 4343);

    // Destroy/Create invalidates both cache and watch slot (XID reuse).
    cache.invalidate_window(100);
    let reused = cache.prepare_lookup(100);
    assert_eq!((reused.pid, reused.need_watch, reused.cacheable), (0, 1, 1));
    cache.store(100, 5000);
    cache.end_scan();

    // An empty scan sweeps stale window 100 and frees all watch slots.
    cache.begin_scan();
    cache.end_scan();

    // Fill the entire watch table; an extra window must NOT be cached or served stale.
    cache.begin_scan();
    for i in 1..=(PID_CACHE_CAP as u64) {
        let look = cache.prepare_lookup(i);
        assert_eq!(look.cacheable, 1);
        cache.store(i, 1000 + i);
    }
    let overflow_win = (PID_CACHE_CAP as u64) + 1;
    let ov = cache.prepare_lookup(overflow_win);
    assert_eq!((ov.pid, ov.need_watch, ov.cacheable), (0, 0, 0));
    cache.store(overflow_win, 9999); // refused because not watched
    assert_eq!(cache.prepare_lookup(overflow_win).pid, 0);
    cache.end_scan();
    assert_eq!(cache.prepare_lookup(1).pid, 1001);
}

struct FakeFocus {
    fg_procs: &'static [u8],
    proc_cg: &'static [u8],
    read_fg_err: Option<IoErr>,
    read_cg_err: Option<IoErr>,
    apps_err: Option<IoErr>,
    fg_err: Option<IoErr>,
    demoted: Vec<u64>,
    promoted: Vec<u64>,
}

impl FocusIo for FakeFocus {
    fn read_fg_procs(&mut self, buf: &mut [u8]) -> Result<usize, IoErr> {
        if let Some(err) = self.read_fg_err {
            return Err(err);
        }
        let n = self.fg_procs.len().min(buf.len());
        buf[..n].copy_from_slice(&self.fg_procs[..n]);
        Ok(n)
    }

    fn move_to_apps(&mut self, pid: u64) -> Result<(), IoErr> {
        if let Some(err) = self.apps_err {
            return Err(err);
        }
        self.demoted.push(pid);
        Ok(())
    }

    fn read_proc_cgroup(&mut self, _pid: u64, buf: &mut [u8]) -> Result<usize, IoErr> {
        if let Some(err) = self.read_cg_err {
            return Err(err);
        }
        let n = self.proc_cg.len().min(buf.len());
        buf[..n].copy_from_slice(&self.proc_cg[..n]);
        Ok(n)
    }

    fn move_to_fg(&mut self, pid: u64) -> Result<(), IoErr> {
        if let Some(err) = self.fg_err {
            return Err(err);
        }
        self.promoted.push(pid);
        Ok(())
    }
}

#[test]
fn focus_policy_demotes_promotes_errors_and_retries() {
    let mut s = BoostState::default();
    let mut io = FakeFocus {
        fg_procs: b"100\n200\n",
        proc_cg: b"0::/apps\n",
        read_fg_err: None,
        read_cg_err: None,
        apps_err: None,
        fg_err: None,
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(apply_focus(200, &mut s, &mut io));
    assert_eq!(io.demoted, vec![100]);
    assert_eq!(io.promoted, vec![200]);
    assert_eq!((s.promotions, s.demotions, s.errors), (1, 1, 0));

    // ESRCH is ignored without incrementing errors or requesting retry.
    let mut io_gone = FakeFocus {
        fg_procs: b"300\n",
        proc_cg: b"0::/apps\n",
        read_fg_err: None,
        read_cg_err: None,
        apps_err: Some(IoErr::Gone),
        fg_err: Some(IoErr::Gone),
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(apply_focus(400, &mut s, &mut io_gone));
    assert_eq!((s.promotions, s.demotions, s.errors), (1, 1, 0));

    // Non-ESRCH write errors increment `errors` and return false.
    let mut io_fail = FakeFocus {
        fg_procs: b"300\n",
        proc_cg: b"0::/apps\n",
        read_fg_err: None,
        read_cg_err: None,
        apps_err: Some(IoErr::Failed),
        fg_err: Some(IoErr::Failed),
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(!apply_focus(400, &mut s, &mut io_fail));
    assert_eq!((s.promotions, s.demotions, s.errors), (1, 1, 2));

    // read_fg_procs failure (both promotion and Home return) records error and requests retry.
    let mut s2 = BoostState::default();
    let mut io_fg_read_fail = FakeFocus {
        fg_procs: b"",
        proc_cg: b"0::/apps\n",
        read_fg_err: Some(IoErr::Failed),
        read_cg_err: None,
        apps_err: None,
        fg_err: None,
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(!apply_focus(500, &mut s2, &mut io_fg_read_fail));
    assert_eq!((s2.promotions, s2.demotions, s2.errors), (1, 0, 1));
    assert!(!apply_focus(0, &mut s2, &mut io_fg_read_fail));
    assert_eq!((s2.promotions, s2.demotions, s2.errors), (1, 0, 2));

    // read_proc_cgroup real failure records error and returns false; Gone returns true cleanly.
    let mut s3 = BoostState::default();
    let mut io_cg_fail = FakeFocus {
        fg_procs: b"100\n",
        proc_cg: b"",
        read_fg_err: None,
        read_cg_err: Some(IoErr::Failed),
        apps_err: None,
        fg_err: None,
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(!apply_focus(600, &mut s3, &mut io_cg_fail));
    assert_eq!((s3.promotions, s3.demotions, s3.errors), (0, 1, 1));
    // Retry succeeds cleanly once readable.
    io_cg_fail.fg_procs = b"";
    io_cg_fail.read_cg_err = None;
    io_cg_fail.proc_cg = b"0::/apps\n";
    assert!(apply_focus(600, &mut s3, &mut io_cg_fail));
    assert_eq!((s3.promotions, s3.demotions, s3.errors), (1, 1, 1));

    let mut s4 = BoostState::default();
    let mut io_cg_gone = FakeFocus {
        fg_procs: b"100\n",
        proc_cg: b"",
        read_fg_err: None,
        read_cg_err: Some(IoErr::Gone),
        apps_err: None,
        fg_err: None,
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    assert!(apply_focus(700, &mut s4, &mut io_cg_gone));
    assert_eq!((s4.promotions, s4.demotions, s4.errors), (0, 1, 0));

    // FocusState bounds retries to BOOST_FOCUS_RETRIES and stops after success.
    let mut f = FocusState::default();
    let mut s5 = BoostState::default();
    let mut io_retry = FakeFocus {
        fg_procs: b"",
        proc_cg: b"0::/apps\n",
        read_fg_err: Some(IoErr::Failed),
        read_cg_err: None,
        apps_err: None,
        fg_err: None,
        demoted: Vec::new(),
        promoted: Vec::new(),
    };
    f.request(0);
    assert_eq!(f.retries, BOOST_FOCUS_RETRIES);
    for _ in 0..BOOST_FOCUS_RETRIES {
        assert!(f.service(&mut s5, &mut io_retry));
    }
    assert_eq!((f.retries, s5.errors), (0, BOOST_FOCUS_RETRIES as u32));
    assert!(!f.service(&mut s5, &mut io_retry));
    assert_eq!(s5.errors, BOOST_FOCUS_RETRIES as u32);
}

#[test]
fn launch_metrics_attribution_caps_and_formatting() {
    let mut m = LaunchMetrics::default();
    let mut out = String::new();
    m.format(&mut out).unwrap();
    assert_eq!(
        out,
        "WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0 incomplete=0\n\
WM response n=0 p50=0 p95=0 max=0\n"
    );

    // Activation without prior release is skipped, though PID is remembered.
    assert_eq!(m.active_window(1000, 123), 1);
    m.flip(1005, 1020);
    m.tick(1500);
    assert_eq!(m.launch_stored, 0);
    assert_eq!(m.active_window(1600, 123), 0);
    assert_eq!(m.active_window(1700, 0), -1);
    assert_eq!(m.active_window(1800, 0), 0);

    // Frame read starting before touch-down must be ignored.
    m.touch_pos(2000, true, false, 0, 0);
    m.touch_pos(2020, true, false, 0, 0);
    m.flip(1990, 2001);
    assert_eq!((m.resp_pending, m.resp_count), (1, 0));
    m.flip(2005, 2018);
    assert_eq!((m.resp_pending, m.resp_count, m.responses[0]), (0, 1, 18));
    m.touch_pos(2060, false, false, 0, 0);
    m.touch_pos(2070, false, false, 0, 0);

    // Cold launch of PID 456.
    assert_eq!(m.active_window(2200, 456), 1);
    m.flip(2190, 2210);
    assert_eq!(m.launch_first_flip_ms, -1);
    m.flip(2205, 2250);
    m.flip(2260, 2310);
    m.flip(2320, 2400);
    // Second activation without a new release must not create another launch.
    assert_eq!(m.active_window(2350, 555), 1);
    assert_eq!(m.launch_stored, 1);
    assert_eq!(m.launches[0].kind, b'c');
    assert_eq!(
        (m.launches[0].active_ms, m.launches[0].flip_ms, m.launches[0].settle_ms),
        (140, 190, 340)
    );
    assert_eq!(m.launch_active, 0);

    // Switch ('w') and resume ('r').
    m.touch_pos(3000, true, false, 0, 0);
    m.flip(3000, 3015);
    m.touch_pos(3050, false, false, 0, 0);
    assert_eq!(m.active_window(3150, 456), 1);
    m.flip(3155, 3200);
    m.tick(3450);
    assert_eq!((m.launch_stored, m.launches[1].kind), (2, b'w'));

    assert_eq!(m.active_window(4000, 0), -1);
    m.touch_pos(4100, true, false, 0, 0);
    m.flip(4100, 4116);
    m.touch_pos(4120, false, false, 0, 0);
    assert_eq!(m.active_window(4200, 456), 1);
    m.flip(4210, 4240);
    m.tick(4500);
    assert_eq!((m.launch_stored, m.launches[2].kind), (3, b'r'));

    // Release older than 5 s is skipped.
    assert_eq!(m.active_window(9121, 789), 1);
    m.flip(9130, 9150);
    m.tick(9500);
    assert_eq!(m.launch_stored, 3);

    // Response cap at 1000 ms on tick.
    m.touch_pos(14000, true, false, 0, 0);
    m.tick(14999);
    assert_eq!(m.resp_count, 3);
    m.tick(15000);
    assert_eq!((m.resp_count, m.responses[3]), (4, 1000));
    m.touch_pos(15050, false, false, 0, 0);

    // Launch settle cap at 5000 ms.
    assert_eq!(m.active_window(15200, 999), 1);
    m.flip(15200, 15260);
    for t in (15400..=20500).step_by(150) {
        m.flip(t - 10, t);
    }
    assert_eq!((m.launch_stored, m.launches[3].kind), (4, b'c'));
    assert_eq!(
        (m.launches[3].active_ms, m.launches[3].flip_ms, m.launches[3].settle_ms),
        (150, 210, 5000)
    );

    out.clear();
    m.format(&mut out).unwrap();
    assert!(out.contains("WM launch n=4 cold=2 resume=1 switch=1 "));
    assert!(out.contains("WM launch_ms k=c,w,r,c a=140,100,80,150 f=190,150,120,210 s=340,150,120,5000\n"));

    // Cap at 24 launches and print every stored launch.
    let mut m = LaunchMetrics::default();
    for i in 0..30u64 {
        let base = 1000 + (i as i64) * 1000;
        m.touch_pos(base, true, false, 0, 0);
        m.touch_pos(base + 10, false, false, 0, 0);
        m.active_window(base + 50, 1000 + i);
        m.flip(base + 55, base + 90);
        m.tick(base + 500);
    }
    assert_eq!(m.launch_stored as usize, LM_MAX_LAUNCHES);
    out.clear();
    m.format(&mut out).unwrap();
    assert!(out.contains("WM launch n=24 cold=24 resume=0 switch=0 "));
    let k_part = out
        .split("WM launch_ms k=")
        .nth(1)
        .unwrap()
        .split(' ')
        .next()
        .unwrap();
    assert_eq!(k_part.matches(',').count(), LM_MAX_LAUNCHES - 1);
}

#[test]
fn launch_metrics_tap_slop_dismiss_cancel_and_percentile() {
    // Stationary tap within LM_TAP_SLOP_PX arms launch.
    let mut m = LaunchMetrics::default();
    m.touch_pos(1000, true, true, 200, 400);
    m.touch_pos(1020, true, true, 200 + 30, 400 + LM_TAP_SLOP_PX);
    m.touch_pos(1050, false, false, 0, 0);
    assert_eq!(m.active_window(1100, 500), 1);
    m.flip(1105, 1130);
    m.tick(1500);
    assert_eq!((m.launch_stored, m.launches[0].kind), (1, b'c'));

    // Drag beyond slop does not arm launch attribution.
    let mut m = LaunchMetrics::default();
    m.touch_pos(1000, true, true, 200, 400);
    m.touch_pos(1020, true, true, 200, 400 + LM_TAP_SLOP_PX + 1);
    m.touch_pos(1050, false, false, 0, 0);
    assert_eq!((m.has_release, m.release_consumed), (1, 1));
    assert_eq!(m.active_window(1100, 501), 1);
    m.flip(1105, 1130);
    m.tick(1500);
    assert_eq!(m.launch_stored, 0);

    // Home dismiss during touch and after lift blocks attribution.
    let mut m = LaunchMetrics::default();
    m.active_window(1000, 600);
    m.touch_pos(1200, true, true, 10, 500);
    assert_eq!(m.active_window(1250, 0), -1);
    m.touch_pos(1280, false, false, 0, 0);
    assert_eq!(m.release_consumed, 1);
    assert_eq!(m.active_window(1500, 601), 1);
    m.flip(1505, 1530);
    m.tick(2000);
    assert_eq!(m.launch_stored, 0);

    let mut m = LaunchMetrics::default();
    m.active_window(1000, 600);
    m.touch_pos(1200, true, true, 10, 500);
    m.touch_pos(1220, false, false, 0, 0);
    assert_eq!(m.active_window(1250, 0), -1);
    assert_eq!(m.release_consumed, 1);
    assert_eq!(m.active_window(1500, 602), 1);
    m.flip(1505, 1530);
    m.tick(2000);
    assert_eq!(m.launch_stored, 0);

    // Cancelled touch clears pending response and launch attribution.
    let mut m = LaunchMetrics::default();
    m.touch_pos(1000, true, true, 200, 400);
    m.touch_cancel();
    assert_eq!((m.release_consumed, m.touching, m.resp_pending), (1, 0, 0));
    assert_eq!(m.active_window(1100, 603), 1);
    m.flip(1105, 1130);
    m.tick(1500);
    assert_eq!(m.launch_stored, 0);

    // An ignored/unforwarded touch cancellation while idle must NOT clear a
    // prior valid tap's pending response or armed launch release.
    let mut m = LaunchMetrics::default();
    m.touch_pos(1000, true, true, 200, 400);
    m.touch_pos(1020, false, false, 0, 0);
    m.touch_cancel();
    assert_eq!((m.resp_pending, m.has_release, m.release_consumed), (1, 1, 0));
    assert_eq!(m.active_window(1100, 604), 1);
    m.flip(1105, 1130);
    m.tick(1500);
    assert_eq!((m.resp_count, m.launch_stored, m.launch_incomplete), (1, 1, 0));

    // Active window that returns Home before any flip counts as incomplete=1.
    let mut m = LaunchMetrics::default();
    m.touch_pos(2000, true, true, 200, 400);
    m.touch_pos(2020, false, false, 0, 0);
    assert_eq!(m.active_window(2080, 605), 1);
    assert_eq!(m.active_window(2118, 0), -1); // 38 ms with no flip
    assert_eq!((m.launch_stored, m.launch_incomplete), (0, 1));
    let mut inc_out = String::new();
    m.format(&mut inc_out).unwrap();
    assert!(inc_out.contains("WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0 incomplete=1\n"));

    // Nearest-rank P50 matches boost_report._p50 for odd and even counts.
    assert_eq!(percentile(&[], 50), 0);
    assert_eq!(percentile(&[42], 50), 42);
    assert_eq!(percentile(&[30, 10, 20], 50), 20);
    let twenty: [i64; 20] = [
        200, 190, 180, 170, 160, 150, 140, 130, 120, 110, 100, 90, 80, 70, 60, 50, 40, 30, 20, 10,
    ];
    assert_eq!(percentile(&twenty, 50), 100);
    assert_eq!(percentile(&twenty, 95), 190);
    assert_eq!(percentile(&twenty, 100), 200);
}
