// SPDX-License-Identifier: GPL-2.0-or-later
//! Private governor and launch-metrics ABI for Linux 7.3.9 xbridge.
//! All state belongs to the display thread; no references escape a call.
#![deny(unsafe_op_in_unsafe_fn)]

mod boost;
mod metrics;
#[cfg(test)]
mod tests;

use boost::{BOOST_INTERACT, BOOST_LAUNCH, BoostInputs, BoostState, Hardware};
use core::ffi::{CStr, c_char, c_void};
use core::fmt::{self, Write};
use core::slice;
use metrics::{LaunchMetrics, LmLaunch};

#[repr(C)]
#[derive(Clone, Copy)]
pub struct BoostUclamp {
    pub ui: *const c_char,
    pub fg: *const c_char,
    pub apps: *const c_char,
}

#[repr(C)]
pub struct BoostOps {
    pub ctx: *mut c_void,
    pub set_uclamp: Option<unsafe extern "C" fn(*mut c_void, BoostUclamp) -> i32>,
    pub set_qos: Option<unsafe extern "C" fn(*mut c_void, i32, i32) -> i32>,
    pub set_gpu: Option<unsafe extern "C" fn(*mut c_void, i32) -> i32>,
    pub read_apps_usage_us: Option<unsafe extern "C" fn(*mut c_void, *mut u64) -> i32>,
}

const _: () = {
    assert!(size_of::<BoostUclamp>() == 3 * size_of::<*const c_char>());
    assert!(align_of::<BoostUclamp>() == align_of::<*const c_char>());
    assert!(size_of::<BoostInputs>() == 40 && align_of::<BoostInputs>() == 8);
    assert!(size_of::<BoostOps>() == 5 * size_of::<*const c_void>());
    assert!(align_of::<BoostOps>() == align_of::<*const c_void>());
    assert!(size_of::<BoostState>() == 104 && align_of::<BoostState>() == 8);
    assert!(size_of::<LmLaunch>() == 32 && align_of::<LmLaunch>() == 8);
    assert!(size_of::<LaunchMetrics>() == 2424 && align_of::<LaunchMetrics>() == 8);
};

fn uclamp_for(level: i32) -> BoostUclamp {
    if level == BOOST_LAUNCH {
        BoostUclamp {
            ui: c"40.00".as_ptr(),
            fg: c"60.00".as_ptr(),
            apps: c"60.00".as_ptr(),
        }
    } else if level == BOOST_INTERACT {
        BoostUclamp {
            ui: c"40.00".as_ptr(),
            fg: c"40.00".as_ptr(),
            apps: c"0".as_ptr(),
        }
    } else {
        BoostUclamp {
            ui: c"0".as_ptr(),
            fg: c"0".as_ptr(),
            apps: c"0".as_ptr(),
        }
    }
}

struct COps<'a>(&'a BoostOps);

impl Hardware for COps<'_> {
    fn set_uclamp(&mut self, level: i32) -> Option<bool> {
        let cb = self.0.set_uclamp?;
        // SAFETY: the caller supplies a valid C callback and ctx pointer for the call duration.
        Some(unsafe { cb(self.0.ctx, uclamp_for(level)) } == 0)
    }

    fn set_qos(&mut self, enable: bool, latency_us: i32) -> Option<bool> {
        let cb = self.0.set_qos?;
        // SAFETY: the caller supplies a valid C callback and ctx pointer for the call duration.
        Some(unsafe { cb(self.0.ctx, i32::from(enable), latency_us) } == 0)
    }

    fn set_gpu(&mut self, enable: bool) -> Option<bool> {
        let cb = self.0.set_gpu?;
        // SAFETY: the caller supplies a valid C callback and ctx pointer for the call duration.
        Some(unsafe { cb(self.0.ctx, i32::from(enable)) } == 0)
    }

    fn read_apps_usage_us(&mut self) -> Option<Result<u64, ()>> {
        let cb = self.0.read_apps_usage_us?;
        let mut usage = 0u64;
        // SAFETY: `usage` is a valid aligned stack slot and callback borrows it for the call.
        if unsafe { cb(self.0.ctx, &mut usage) } != 0 {
            Some(Ok(usage))
        } else {
            Some(Err(()))
        }
    }
}

pub(crate) struct BufWriter<'a> {
    buf: &'a mut [u8],
    written: usize,
    total: usize,
}

impl<'a> BufWriter<'a> {
    pub(crate) fn new(buf: &'a mut [u8]) -> Self {
        Self {
            buf,
            written: 0,
            total: 0,
        }
    }

    pub(crate) fn finish(self) -> usize {
        if !self.buf.is_empty() {
            let end = self.written.min(self.buf.len() - 1);
            self.buf[end] = 0;
        }
        self.total
    }
}

impl Write for BufWriter<'_> {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        let bytes = s.as_bytes();
        self.total = self.total.saturating_add(bytes.len());
        if self.buf.len() > 1 && self.written < self.buf.len() - 1 {
            let avail = (self.buf.len() - 1) - self.written;
            let n = bytes.len().min(avail);
            self.buf[self.written..self.written + n].copy_from_slice(&bytes[..n]);
            self.written += n;
        }
        Ok(())
    }
}

fn format_to_c_buf(
    buf: *mut c_char,
    size: usize,
    f: impl FnOnce(&mut BufWriter<'_>) -> fmt::Result,
) -> i32 {
    if buf.is_null() || size == 0 {
        return 0;
    }
    // SAFETY: caller guarantees `buf` is writable for `size` bytes; `c_char` and `u8` share layout.
    let slice = unsafe { slice::from_raw_parts_mut(buf.cast::<u8>(), size) };
    let mut writer = BufWriter::new(slice);
    if f(&mut writer).is_err() {
        return -1;
    }
    let total = writer.finish();
    i32::try_from(total).unwrap_or(i32::MAX)
}

unsafe fn cstr_bytes<'a>(ptr: *const c_char) -> Option<&'a [u8]> {
    if ptr.is_null() {
        return None;
    }
    // SAFETY: caller guarantees non-null `ptr` points to a NUL-terminated C string.
    Some(unsafe { CStr::from_ptr(ptr) }.to_bytes())
}

#[unsafe(no_mangle)]
pub extern "C" fn boost_uclamp_for(level: i32) -> BoostUclamp {
    uclamp_for(level)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn boost_parse_cgroup_kind(content: *const c_char) -> i32 {
    // SAFETY: null is checked by `cstr_bytes`; non-null must be a valid NUL-terminated string.
    let Some(bytes) = (unsafe { cstr_bytes(content) }) else {
        return 0;
    };
    boost::parse_cgroup_kind(bytes)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn boost_parse_cgroup_is_apps(content: *const c_char) -> i32 {
    // SAFETY: null is checked by `cstr_bytes`; non-null must be a valid NUL-terminated string.
    let Some(bytes) = (unsafe { cstr_bytes(content) }) else {
        return 0;
    };
    boost::parse_cgroup_is_apps(bytes)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn boost_parse_cpu_stat_usage(
    content: *const c_char,
    out: *mut u64,
) -> i32 {
    if out.is_null() {
        return 0;
    }
    // SAFETY: null is checked by `cstr_bytes`; non-null must be a valid NUL-terminated string.
    let Some(bytes) = (unsafe { cstr_bytes(content) }) else {
        return 0;
    };
    match boost::parse_cpu_stat_usage(bytes) {
        Some(v) => {
            // SAFETY: `out` is checked non-null and caller guarantees a valid writable `u64`.
            unsafe { *out = v };
            1
        }
        None => 0,
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn boost_pick_gpu_freq(avail_text: *const c_char, max_freq: u64) -> u64 {
    // SAFETY: null is checked by `cstr_bytes`; non-null must be a valid NUL-terminated string.
    let Some(bytes) = (unsafe { cstr_bytes(avail_text) }) else {
        return 0;
    };
    boost::pick_gpu_freq(bytes, max_freq)
}

#[unsafe(no_mangle)]
pub extern "C" fn boost_step(
    s: &mut BoostState,
    now_ms: i64,
    input: &BoostInputs,
    ops: Option<&BoostOps>,
) -> i64 {
    match ops {
        Some(ops) => {
            let mut hw = COps(ops);
            s.step(now_ms, input, Some(&mut hw))
        }
        None => s.step(now_ms, input, None),
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn boost_restore_idle(s: &mut BoostState, now_ms: i64, ops: Option<&BoostOps>) {
    match ops {
        Some(ops) => {
            let mut hw = COps(ops);
            s.restore_idle(now_ms, Some(&mut hw));
        }
        None => s.restore_idle(now_ms, None),
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn boost_format_summary(s: &BoostState, buf: *mut c_char, size: usize) -> i32 {
    format_to_c_buf(buf, size, |w| s.format_summary(w))
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn lm_percentile(values: *const i64, count: u32, pct: u32) -> i64 {
    if values.is_null() || count == 0 {
        return 0;
    }
    // SAFETY: caller guarantees `values` is valid for `count` contiguous `i64` elements.
    let slice = unsafe { slice::from_raw_parts(values, count as usize) };
    metrics::percentile(slice, pct)
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_touch_pos(
    m: &mut LaunchMetrics,
    now_ms: i64,
    touching: i32,
    has_pos: i32,
    x: i32,
    y: i32,
) {
    m.touch_pos(now_ms, touching != 0, has_pos != 0, x, y);
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_touch(m: &mut LaunchMetrics, now_ms: i64, touching: i32) {
    m.touch_pos(now_ms, touching != 0, false, 0, 0);
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_touch_cancel(m: &mut LaunchMetrics) {
    m.touch_cancel();
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_active_window(m: &mut LaunchMetrics, now_ms: i64, pid: u64) -> i32 {
    m.active_window(now_ms, pid)
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_flip(m: &mut LaunchMetrics, read_start_ms: i64, flip_done_ms: i64) {
    m.flip(read_start_ms, flip_done_ms);
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_tick(m: &mut LaunchMetrics, now_ms: i64) {
    m.tick(now_ms);
}

#[unsafe(no_mangle)]
pub extern "C" fn lm_format(m: &mut LaunchMetrics, buf: *mut c_char, size: usize) -> i32 {
    format_to_c_buf(buf, size, |w| m.format(w))
}
