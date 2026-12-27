// SPDX-License-Identifier: GPL-2.0-only
//! PR1.3 Qt Mobility default positioning device for providerless images.
//! The stock Maemo backend retries a missing D-Bus interface ten times
//! before returning null. The launcher build excludes this object if
//! positioningd or a source plugin is present. Named sources, location
//! permissions and all other Qt APIs remain with the original library.
#![cfg_attr(not(test), no_std)]

use core::ffi::c_void;

#[cfg_attr(
    not(test),
    unsafe(export_name = "_ZN10QtMobility22QGeoPositionInfoSource19createDefaultSourceEP7QObject")
)]
pub extern "C" fn position(_parent: *mut c_void) -> *mut c_void {
    core::ptr::null_mut()
}

#[test]
fn missing_source_never_takes_ownership_of_the_parent() {
    let mut sentinel = 42;
    assert!(position(core::ptr::null_mut()).is_null());
    assert!(position(core::ptr::from_mut(&mut sentinel).cast()).is_null());
    assert_eq!(sentinel, 42);
}
