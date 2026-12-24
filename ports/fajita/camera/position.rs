// SPDX-License-Identifier: GPL-2.0-only
//! The offline RAM camera has no GNSS. Qt Mobility probes positioningd
//! synchronously even before Camera asks about geotagging. Its default
//! source factory already allows a missing device. Bind this small part
//! with the booster, before Qt Location, and leave other clients alone.
#![cfg_attr(not(test), no_std)]

use core::ffi::{c_char, c_void};
use core::ptr::null_mut;

type Object = *mut c_void;
type Factory = unsafe extern "C" fn(Object) -> Object;
const FACTORY: &core::ffi::CStr =
    c"_ZN10QtMobility22QGeoPositionInfoSource19createDefaultSourceEP7QObject";
#[cfg(not(test))]
unsafe extern "C" {
    fn dlsym(handle: Object, symbol: *const c_char) -> Object;
    fn dlopen(name: *const c_char, flags: i32) -> Object;
    fn dlclose(handle: Object) -> i32;
}

// The launcher loads libfajita-camera.so only after dispatching Camera.
// Check the actual loaded adapter, not an environment variable or app name.
#[cfg_attr(
    not(test),
    unsafe(export_name = "_ZN10QtMobility22QGeoPositionInfoSource19createDefaultSourceEP7QObject")
)]
pub unsafe extern "C" fn position(parent: Object) -> Object {
    unsafe {
        if !dlsym(null_mut(), c"camera_make".as_ptr()).is_null() {
            return null_mut();
        }
        // Other applications retain the stock source. A local Qt plugin
        // may have loaded Qt Location outside the global search scope.
        let mut addr = dlsym(usize::MAX as Object, FACTORY.as_ptr());
        if addr.is_null() {
            let qt = dlopen(c"libQtLocation.so.1".as_ptr(), 5); // LAZY | NOLOAD
            if qt.is_null() {
                return null_mut();
            }
            addr = dlsym(qt, FACTORY.as_ptr());
            dlclose(qt);
        }
        if addr.is_null() || addr == position as *const () as Object {
            return null_mut();
        }
        let original: Factory = core::mem::transmute(addr);
        original(parent)
    }
}

#[cfg(test)]
use tests::{dlclose, dlopen, dlsym};

#[cfg(test)]
mod tests {
    use super::*;
    use core::ffi::CStr;
    use core::sync::atomic::{AtomicU8, Ordering::Relaxed};
    const CAMERA: u8 = 0;
    const GLOBAL: u8 = 1;
    const LOCAL: u8 = 2;
    const MISSING: u8 = 3;
    const SELF: u8 = 4;
    static MODE: AtomicU8 = AtomicU8::new(CAMERA);
    extern "C" fn original(parent: Object) -> Object {
        parent
    }
    pub(super) unsafe fn dlsym(handle: Object, name: *const c_char) -> Object {
        let mode = MODE.load(Relaxed);
        let key = unsafe { CStr::from_ptr(name) };
        if handle.is_null() {
            assert_eq!(key, c"camera_make");
            return if mode == CAMERA {
                1 as Object
            } else {
                null_mut()
            };
        }
        assert_ne!(mode, CAMERA);
        assert_eq!(key, FACTORY);
        if mode == SELF {
            position as *const () as Object
        } else if mode == GLOBAL || (mode == LOCAL && handle == 2 as Object) {
            original as *const () as Object
        } else {
            null_mut()
        }
    }
    pub(super) unsafe fn dlopen(name: *const c_char, flags: i32) -> Object {
        assert_eq!(unsafe { CStr::from_ptr(name) }, c"libQtLocation.so.1");
        assert_eq!(flags, 5);
        if MODE.load(Relaxed) == LOCAL {
            2 as Object
        } else {
            null_mut()
        }
    }
    pub(super) unsafe fn dlclose(handle: Object) -> i32 {
        assert_eq!(handle, 2 as Object);
        0
    }
    #[test]
    fn only_camera_declines_a_real_factory() {
        let parent = core::ptr::dangling_mut::<u8>().cast();
        for mode in [CAMERA, GLOBAL, LOCAL, MISSING, SELF] {
            MODE.store(mode, Relaxed);
            let expected = if mode == GLOBAL || mode == LOCAL {
                parent
            } else {
                null_mut()
            };
            assert_eq!(unsafe { position(parent) }, expected);
        }
    }
}
