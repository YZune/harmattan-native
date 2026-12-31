// SPDX-License-Identifier: GPL-2.0-or-later
//! Private ABI of the ARM64 display bridge. C locks the queue throughout
//! each borrow. Input belongs to the display thread alone.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

mod bilinear;
mod damage;
#[path = "../../../adapters/graphics/dmabuf.rs"]
mod dmabuf;
mod entry;
#[path = "../../../adapters/display/geometry.rs"]
mod geometry;
mod governor;
mod handoff;
mod imports;
mod input;
#[cfg(any(test, pr13_upstart))]
mod offline;
mod pages;
mod queue;
mod rotation;
mod startup;
#[cfg(test)]
mod tests;
mod timing;
mod wake;

const PANEL_SIZE: (i32, i32) = (1080, 2340);

use handoff::Withdrawal;
use queue::{Decision, Queue, Rows};
use timing::{Times, Totals};
use wake::{Channel, InputWait, WaitTotals};

const _: () = {
    assert!(size_of::<GpuCompletion>() == 8);
    assert!(size_of::<Queue>() == 12 && align_of::<Queue>() == 4);
    assert!(size_of::<Decision>() == 8 && size_of::<Rows>() == 8);
};

#[unsafe(no_mangle)]
pub extern "C" fn scanout_withdraw(state: &mut Withdrawal, window: u64, now_ms: i64) {
    handoff::withdraw(state, window, now_ms);
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_resume_root(state: &mut Withdrawal, now_ms: i64) -> bool {
    handoff::resume_root(state, now_ms)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_root_owner(state: &mut Withdrawal, window: u64) {
    handoff::root_owner(state, window);
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_overlay_released(state: &mut Withdrawal, now_ms: i64) {
    handoff::released(state, now_ms);
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_source_ready(
    state: &mut Withdrawal,
    published: u32,
    generation: u32,
) -> bool {
    handoff::source_ready(state, published, generation)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_depth(q: &Queue) -> u32 {
    q.depth()
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_pending(q: &Queue) -> u32 {
    q.pending()
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_reserve(q: &mut Queue) -> u32 {
    q.reserve().unwrap_or(2)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_submit(q: &mut Queue, index: u32, ok: bool) -> bool {
    q.submit(index, ok)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_claim(q: &mut Queue) -> u32 {
    q.claim().unwrap_or(2)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct GpuCompletion {
    result: i32,
    failure_step: i32,
}

// Called without the queue lock. A failed wait or reset leaves GPU memory
// unavailable. Compare only a completed slot with a requested reference.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_finish(
    result: i32,
    fence_step: i32,
    slot: u32,
    check: bool,
    matches: extern "C" fn(u32) -> bool,
) -> GpuCompletion {
    let failure_step = if result != 0 {
        fence_step
    } else if check && !matches(slot) {
        -1
    } else {
        0
    };
    GpuCompletion {
        result,
        failure_step,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_complete(
    q: &mut Queue,
    index: u32,
    gpu: GpuCompletion,
    written: bool,
) -> bool {
    q.complete(index, gpu.result == 0 && gpu.failure_step == 0, written)
}

#[unsafe(no_mangle)]
pub extern "C" fn input_wait_arm(
    wait: &mut InputWait,
    q: &Queue,
    open: extern "C" fn() -> Channel,
) -> i32 {
    wait.arm(q, || open())
}

#[unsafe(no_mangle)]
pub extern "C" fn input_wait_notify(wait: &mut InputWait, send: extern "C" fn(i32) -> bool) {
    wait.notify(|fd| send(fd));
}

#[unsafe(no_mangle)]
pub extern "C" fn input_wait_finish(
    wait: &mut InputWait,
    input: bool,
    poll_error: bool,
    receive: extern "C" fn(i32) -> bool,
) -> bool {
    wait.finish(input, poll_error, |fd| receive(fd))
}

#[unsafe(no_mangle)]
pub extern "C" fn input_wait_close(
    wait: &mut InputWait,
    release: extern "C" fn(i32) -> i32,
) -> WaitTotals {
    wait.close(|fd| {
        release(fd);
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn input_wait_timeout(deadline_us: i64) -> i32 {
    wake::timeout(deadline_us)
}

#[unsafe(no_mangle)]
pub extern "C" fn direct_deadline(
    phase: &mut i64,
    now: i64,
    sampled_us: i64,
    last_us: i64,
    depth: u32,
) -> i64 {
    timing::direct_deadline(phase, now, sampled_us, last_us, depth)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_deadline(
    phase: &mut i64,
    now: i64,
    last_us: i64,
    pending: u32,
    full_lead: i32,
    single_lead: i32,
) -> i64 {
    timing::deadline(phase, now, last_us, pending, full_lead, single_lead)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_record(
    totals: &mut Totals,
    last: &mut i64,
    t: &Times,
    bytes: i64,
    checked: bool,
    gpu: bool,
) -> i64 {
    totals.record(last, t, bytes, checked, gpu)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_ready(q: &Queue) -> bool {
    q.ready()
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_stop(q: &mut Queue) {
    q.stop();
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_retire(q: &mut Queue, keep: u32) -> Decision {
    q.retire(keep)
}

#[unsafe(no_mangle)]
pub extern "C" fn page_rows(missed: &mut Rows, change: Rows) -> Rows {
    missed.update(change)
}

// SAFETY: The caller lends initialized XRGB rows for the duration of the
// filter call. Borrow each row separately to avoid reading XImage padding.
unsafe fn source_lines<'a>(
    src: *const u8,
    pitch: i32,
) -> Option<impl Fn(usize) -> &'a bilinear::Line> {
    if src.is_null() || (pitch != 0 && pitch < size_of::<bilinear::Line>() as i32) {
        return None;
    }
    Some(move |y: usize| {
        assert!(y < geometry::HEIGHT as usize);
        // SAFETY: A line is byte-aligned. A zero pitch repeats the first row.
        unsafe { &*src.add(y * pitch as usize).cast::<bilinear::Line>() }
    })
}

/// # Safety
/// Supply a readable XRGB source as described in bilinear.h.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bilinear_pixel(src: *const u8, pitch: i32, x: i32, y: i32) -> u32 {
    // SAFETY: The source is borrowed only for this call.
    unsafe { source_lines(src, pitch) }.map_or(0, |source| bilinear::pixel(source, x, y))
}

/// # Safety
/// Supply a readable source and a disjoint, writable panel as in bilinear.h.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn scale_bilinear(dst: *mut u8, stride: i32, src: *const u8, pitch: i32) {
    if dst.is_null() || stride < size_of::<bilinear::Output>() as i32 {
        return;
    }
    // SAFETY: The source is borrowed only for this call.
    let Some(source) = (unsafe { source_lines(src, pitch) }) else {
        return;
    };
    let target = (geometry::TOP..=geometry::BOTTOM).map(|y| {
        // SAFETY: Each viewport row is yielded once. Stride keeps the rows
        // disjoint. Output has byte alignment and may be uninitialized.
        unsafe {
            &mut *dst
                .add(y as usize * stride as usize)
                .cast::<bilinear::Output>()
        }
    });
    bilinear::scale(source, target);
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    // SAFETY: only an internal invariant failure reaches this libc call.
    unsafe { abort() }
}
