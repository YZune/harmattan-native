// SPDX-License-Identifier: GPL-2.0-or-later
//! Fixed observations for the paired offline media replay only.
#![cfg_attr(not(test), no_std)]

fn route(args: &[u8]) -> i32 {
    // Only the tail of the previously authenticated invoker is relevant.
    // Do not export its arguments or treat an incomplete read as a match.
    if args.ends_with(b"\0/usr/bin/gallery\0-service\0") {
        1
    } else if args.ends_with(b"\0/usr/bin/gallery\0") {
        2
    } else {
        0
    }
}

#[cfg(not(test))]
#[unsafe(no_mangle)]
unsafe extern "C" fn gallery_route(args: *const u8, len: usize) -> i32 {
    // SAFETY: the adapter bounds len by the bytes read into its local buffer.
    route(unsafe { core::slice::from_raw_parts(args, len) })
}

#[test]
fn distinguish_open_service_from_the_plain_application() {
    assert_eq!(route(b"invoker\0--type=m\0/usr/bin/gallery\0-service\0"), 1);
    assert_eq!(route(b"invoker\0--type=m\0/usr/bin/gallery\0"), 2);
    for args in [
        b"".as_slice(),
        b"invoker\0/usr/bin/gallery\0-service",
        b"invoker\0/usr/bin/gallery\0-service\0extra\0",
        b"invoker\0/x/usr/bin/gallery\0-service\0",
        b"invoker\0/usr/bin/music-suite\0-service\0",
    ] {
        assert_eq!(route(args), 0);
    }
}
