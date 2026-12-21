// SPDX-License-Identifier: GPL-2.0-or-later
//! Use the original ARM32 libc for all fallible client allocations.
use core::alloc::{GlobalAlloc, Layout};

unsafe extern "C" {
    fn malloc(size: usize) -> *mut u8;
    fn free(p: *mut u8);
    fn abort() -> !;
}

struct Libc;

#[global_allocator]
static ALLOCATOR: Libc = Libc;

// SAFETY: ARMv7 malloc provides at least 8-byte alignment. Reject larger
// alignments. GlobalAlloc receives only nonzero sizes and our own pointers.
unsafe impl GlobalAlloc for Libc {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        if layout.align() > 8 {
            return core::ptr::null_mut();
        }
        // SAFETY: size is nonzero and fits in isize.
        unsafe { malloc(layout.size()) }
    }

    unsafe fn dealloc(&self, p: *mut u8, _: Layout) {
        // SAFETY: p is a live allocation from malloc.
        unsafe { free(p) }
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // SAFETY: only an internal invariant failure reaches libc abort.
    unsafe { abort() }
}
