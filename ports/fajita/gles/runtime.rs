// SPDX-License-Identifier: GPL-2.0-or-later
//! Reuse the worker's libc. No second CRT, threads or unwinding across C.
use core::alloc::{GlobalAlloc, Layout};
use core::ffi::c_void;

unsafe extern "C" {
    fn malloc(size: usize) -> *mut c_void;
    fn free(ptr: *mut c_void);
    fn abort() -> !;
}

#[global_allocator]
static ALLOCATOR: Musl = Musl;

struct Musl;

// SAFETY: malloc is aligned to at least 16 bytes on AArch64 musl and the
// 64-bit Darwin host. Refuse over-aligned layouts. GlobalAlloc only receives
// nonzero sizes. All allocation errors propagate via try_reserve or null.
unsafe impl GlobalAlloc for Musl {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        if layout.align() > 16 {
            return core::ptr::null_mut();
        }
        // SAFETY: size is nonzero and fits in isize.
        unsafe { malloc(layout.size()).cast() }
    }

    unsafe fn dealloc(&self, p: *mut u8, _: Layout) {
        // SAFETY: the allocator contract requires a live allocation from us.
        unsafe { free(p.cast()) }
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // SAFETY: libc abort has no preconditions. Only an internal invariant
    // failure reaches this point, never a recoverable GL allocation error.
    unsafe { abort() }
}
