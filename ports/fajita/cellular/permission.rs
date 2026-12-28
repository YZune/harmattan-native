// SPDX-License-Identifier: GPL-2.0-or-later
//! The 6T has Unix peer credentials but no N9 Aegis kernel. The isolated
//! phone image reserves an otherwise unused primary GID for the stock UI.
//! Mission Control still performs its own ACL checks. Never confer the
//! right on the desktop user, the adapter, or every client of the bus.
#![no_std]
use core::ffi::{CStr, c_char, c_void};
#[cfg(acl_peer)]
use core::ptr::null_mut;
type Ptr = *mut c_void;
type Str = *const c_char;
#[cfg(acl_peer)]
#[repr(C)]
#[derive(Default)]
struct Peer {
    pid: i32,
    uid: u32,
    gid: u32,
}
unsafe extern "C" {
    fn dlsym(handle: Ptr, symbol: Str) -> Ptr;
    #[cfg(acl_peer)]
    fn getsockopt(fd: i32, level: i32, opt: i32, data: *mut Peer, len: *mut u32) -> i32;
    #[cfg(acl_peer)]
    fn creds_add(set: *mut Ptr, kind: i32, value: i32) -> i32;
    fn unsetenv(key: Str) -> i32;
}
#[used]
#[unsafe(link_section = ".init_array")]
static INIT: extern "C" fn() = local;
extern "C" fn local() {
    unsafe {
        unsetenv(c"LD_PRELOAD".as_ptr());
    }
}
fn next(name: &CStr) -> Ptr {
    unsafe { dlsym((-1isize) as Ptr, name.as_ptr()) }
}
#[cfg(acl_peer)]
#[unsafe(no_mangle)]
unsafe extern "C" fn creds_getpeer(fd: i32) -> Ptr {
    let mut p = Peer::default();
    let mut n = size_of::<Peer>() as u32;
    if unsafe { getsockopt(fd, 1, 17, &mut p, &mut n) } != 0
        || n != size_of::<Peer>() as u32
        || p.pid <= 1
    {
        return null_mut();
    }
    if p.uid != 1000 || p.gid != 6086 {
        let orig = next(c"creds_getpeer");
        if orig.is_null() {
            return null_mut();
        }
        return unsafe { core::mem::transmute::<Ptr, unsafe extern "C" fn(i32) -> Ptr>(orig)(fd) };
    }
    // Report only the real, kernel-supplied UID and GID. No capability,
    // synthetic token, or system-wide change to any process.
    let mut set = null_mut();
    if unsafe { creds_add(&mut set, 1, p.uid as i32) } != 0
        || unsafe { creds_add(&mut set, 2, p.gid as i32) } != 0
    {
        return null_mut();
    }
    set
}
#[cfg(not(acl_peer))]
#[unsafe(no_mangle)]
unsafe extern "C" fn creds_str2creds(label: Str, value: *mut i32) -> i32 {
    if label.is_null() || value.is_null() {
        return -1;
    }
    let orig = next(c"creds_str2creds");
    if orig.is_null() {
        return -1;
    }
    let convert =
        unsafe { core::mem::transmute::<Ptr, unsafe extern "C" fn(Str, *mut i32) -> i32>(orig) };
    let name = unsafe { CStr::from_ptr(label) };
    let target = if name == c"Cellular" {
        c"GID::6086".as_ptr()
    } else {
        label
    };
    unsafe { convert(target, value) }
}
