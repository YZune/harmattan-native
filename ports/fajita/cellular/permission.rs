// SPDX-License-Identifier: GPL-2.0-or-later
//! The 6T has Unix peer credentials but no N9 Aegis kernel. The isolated
//! phone image reserves GID 6086 for the original telephony clients.
//! Mission Control still performs its own ACL checks. Never confer the
//! right on the desktop user, the adapter, or every client of the bus.
#![no_std]
use core::ffi::{CStr, c_char, c_void};
#[cfg(acl_peer)]
use core::ptr::null_mut;
type Ptr = *mut c_void;
type Str = *const c_char;
#[cfg(early_account)]
#[path = "../uim/timing.rs"]
mod timing;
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
    #[cfg(early_account)]
    {
        unsafe extern "C" {
            fn access(path: Str, mode: i32) -> i32;
            fn poll(fds: Ptr, count: usize, timeout: i32) -> i32;
        }
        // The board atomically renames the completed CSD snapshot. Check
        // only its existence. A missing sample cannot disable non-SIM accounts.
        // SAFETY: fixed NUL-terminated path and zero poll descriptors.
        timing::before_accounts(
            || unsafe { access(c"/run/csd-uim".as_ptr(), 0) == 0 },
            |ms| unsafe { poll(core::ptr::null_mut(), 0, ms as i32) == 0 },
        );
    }
}
fn next(name: &CStr) -> Ptr {
    unsafe { dlsym((-1isize) as Ptr, name.as_ptr()) }
}
// A boosted application cannot choose a primary group. Match the same
// root-owned executable and mappings used by launch_process.h on the
// live Unix peer. No command line, caller-supplied name or window title.
#[cfg(all(acl_peer, daily))]
fn boosted_cellular(pid: i32) -> bool {
    unsafe extern "C" {
        fn snprintf(buf: *mut c_char, len: usize, format: Str, ...) -> i32;
        fn readlink(path: Str, buf: *mut c_char, len: usize) -> isize;
        fn fopen(path: Str, mode: Str) -> Ptr;
        fn fgets(buf: *mut c_char, len: i32, file: Ptr) -> *mut c_char;
        fn fclose(file: Ptr) -> i32;
        fn strstr(s: Str, needle: Str) -> Str;
        fn strchr(s: Str, c: i32) -> Str;
        fn strcmp(a: Str, b: Str) -> i32;
    }
    let mut path = [0; 48];
    let mut line = [0; 512];
    // SAFETY: both formatted paths fit even for a ten digit PID. readlink
    // leaves the last zero in place. fgets terminates every successful read.
    unsafe {
        snprintf(path.as_mut_ptr(), 48, c"/proc/%d/exe".as_ptr(), pid);
        if readlink(path.as_ptr(), line.as_mut_ptr(), 511) < 0
            || strcmp(line.as_ptr(), c"/usr/bin/applauncherd.bin".as_ptr()) != 0
        {
            return false;
        }
        snprintf(path.as_mut_ptr(), 48, c"/proc/%d/maps".as_ptr(), pid);
        let f = fopen(path.as_ptr(), c"r".as_ptr());
        if f.is_null() {
            return false;
        }
        let mut app = false;
        let mut booster = false;
        while !fgets(line.as_mut_ptr(), 512, f).is_null() {
            let name = strchr(line.as_ptr(), b'/' as i32);
            if name.is_null() || strstr(line.as_ptr(), c" r-xp ".as_ptr()).is_null() {
                continue;
            }
            app |= strcmp(name, c"/usr/bin/messaging-ui\n".as_ptr()) == 0
                || strcmp(name, c"/usr/bin/call-ui\n".as_ptr()) == 0;
            booster |= strcmp(name, c"/usr/lib/applauncherd/libmbooster.so\n".as_ptr()) == 0;
            if app && booster {
                break;
            }
        }
        fclose(f);
        app && booster
    }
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
    #[cfg(daily)]
    let cellular_client = p.uid == 1000 && p.gid == 1000 && boosted_cellular(p.pid);
    #[cfg(not(daily))]
    let cellular_client = false;
    if p.uid != 1000 || (p.gid != 6086 && !cellular_client) {
        let orig = next(c"creds_getpeer");
        if orig.is_null() {
            return null_mut();
        }
        return unsafe { core::mem::transmute::<Ptr, unsafe extern "C" fn(i32) -> Ptr>(orig)(fd) };
    }
    // The session-local Cellular label is shared by the verified Messaging
    // booster and CallUi. This does not change either process's Linux groups.
    let mut set = null_mut();
    if unsafe { creds_add(&mut set, 1, p.uid as i32) } != 0
        || unsafe { creds_add(&mut set, 2, 6086) } != 0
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
