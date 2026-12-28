// SPDX-License-Identifier: GPL-2.0-only
//! Unprivileged ARMv7 helper. Only the original PR1.3 loader, SHA256 and
//! zlib are needed. The parent seals the input before starting this process.
#![no_std]
#![deny(unsafe_op_in_unsafe_fn)]

use core::ptr;

unsafe extern "C" {
    fn lseek(fd: i32, offset: i32, whence: i32) -> i32;
    fn mmap(p: *mut u8, n: usize, prot: i32, flags: i32, fd: i32, offset: i32) -> *mut u8;
    fn SHA256(src: *const u8, size: usize, dst: *mut u8) -> *mut u8;
    fn uncompress(dst: *mut u8, size: *mut usize, src: *const u8, n: usize) -> i32;
}

fn mapping(fd: i32, writable: bool, limit: i32) -> Option<(*mut u8, usize)> {
    // Both inherited files are RAM descriptors of fixed length. MAP_SHARED
    // lets the parent read the result only after the child has exited.
    let size = unsafe { lseek(fd, 0, 2) };
    if size <= 0 || size > limit {
        return None;
    }
    let prot = if writable { 3 } else { 1 };
    let p = unsafe { mmap(ptr::null_mut(), size as usize, prot, 1, fd, 0) };
    (!p.is_null() && p as usize != usize::MAX).then_some((p, size as usize))
}

fn matches(bytes: *const u8, n: usize, expected: &[u8; 32]) -> bool {
    let mut actual = [0u8; 32];
    let p = unsafe { SHA256(bytes, n, actual.as_mut_ptr()) };
    p == actual.as_mut_ptr() && actual == *expected
}

#[unsafe(no_mangle)]
pub extern "C" fn main() -> i32 {
    let Some((input, len)) = mapping(0, false, (48 << 20) + 64) else {
        return 1;
    };
    if len <= 64 {
        return 1;
    }
    // The first 64 bytes came from the built-in plan, never the serial port.
    let digests = unsafe { &*input.cast::<[[u8; 32]; 2]>() };
    let compressed = unsafe { input.add(64) };
    if !matches(compressed, len - 64, &digests[0]) {
        return 2;
    }
    let Some((output, n)) = mapping(1, true, 128 << 20) else {
        return 3;
    };
    let mut written = n;
    if unsafe { uncompress(output, &mut written, compressed, len - 64) } != 0 || written != n {
        return 4;
    }
    if !matches(output, written, &digests[1]) {
        return 5;
    }
    0
}
