// SPDX-License-Identifier: GPL-2.0-or-later
//! Private ABI of the ARM64 display bridge. C locks the queue throughout
//! each borrow. Input belongs to the display thread alone.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

mod damage;
mod geometry;
mod input;
mod pages;
mod queue;
#[cfg(test)]
mod tests;

use queue::{Decision, Queue, Rows};

const _: () = {
    assert!(size_of::<Queue>() == 12 && align_of::<Queue>() == 4);
    assert!(size_of::<Decision>() == 8 && size_of::<Rows>() == 8);
};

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

#[unsafe(no_mangle)]
pub extern "C" fn scanout_complete(q: &mut Queue, index: u32, gpu_ok: bool, written: bool) -> bool {
    q.complete(index, gpu_ok, written)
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

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    // SAFETY: only an internal invariant failure reaches this libc call.
    unsafe { abort() }
}
