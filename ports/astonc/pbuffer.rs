// SPDX-License-Identifier: GPL-2.0-or-later
//! Convert EGL bottom-up RGBA8 to the existing X shared segment's BGRA8.
//! The window size is the PR1.3 virtual X screen, never the KMS mode.
#![cfg_attr(not(test), no_std)]
#![forbid(unsafe_op_in_unsafe_fn)]

const WIDTH: usize = 854;
const HEIGHT: usize = 480;
type Page = [[u32; WIDTH]; HEIGHT];

fn copy<const W: usize, const H: usize>(dst: &mut [[u32; W]; H], src: &[[u32; W]; H]) {
    for (out, row) in dst.iter_mut().zip(src.iter().rev()) {
        for (d, &s) in out.iter_mut().zip(row) {
            *d = (s & 0xff00ff00) | ((s & 255) << 16) | ((s >> 16) & 255);
        }
    }
}

/// Both pages have GL_BYTES aligned storage. The worker supplies a private
/// readback and an independent SysV segment, used synchronously during swap.
#[unsafe(no_mangle)]
pub extern "C" fn astonc_readback(dst: &mut Page, src: &Page) {
    copy(dst, src)
}

#[test]
fn preserve_alpha_and_reverse_scanlines_only() {
    let mut dst = [[0; 2]; 3];
    copy(
        &mut dst,
        &[[0x76543210, 0xff00aaff], [1, 2], [0x80ff0000, 0xff0000ff]],
    );
    assert_eq!(
        dst,
        [
            [0x800000ff, 0xffff0000],
            [0x10000, 0x20000],
            [0x76103254, 0xffffaa00]
        ]
    );
}
