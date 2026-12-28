// SPDX-License-Identifier: GPL-2.0-or-later
//! The same layout check runs before exporting a GBM object, mapping it in
//! Xorg and importing it as a read-only Turnip storage buffer.
#![deny(unsafe_op_in_unsafe_fn)]

const WIDTH: u32 = 854;
const HEIGHT: u32 = 480;
const MAX_STRIDE: u32 = WIDTH * 8;

pub fn screen_layout(pitch: u32, bytes: i64) -> u32 {
    if !pitch.is_multiple_of(4) || !(WIDTH * 4..=MAX_STRIDE).contains(&pitch) {
        return 0;
    }
    // Include row padding in the view. The allocation can also include
    // allocator padding, but never import an unbounded external allocation.
    let length = pitch * HEIGHT;
    if (i64::from(length)..=i64::from(MAX_STRIDE * (HEIGHT + 32))).contains(&bytes) {
        length
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn linear_view_never_uses_allocator_padding() {
        assert_eq!(screen_layout(3584, 3584 * 512), 3584 * 480);
        assert_eq!(screen_layout(3416, 3416 * 480), 3416 * 480);
        for (stride, length) in [
            (0, 0),
            (3412, 3416 * 480),
            (3417, 3584 * 480),
            (3584, 3584 * 480 - 1),
            (3584, -1),
            (3584, i64::MAX),
            (u32::MAX, 0),
        ] {
            assert_eq!(screen_layout(stride, length), 0);
        }
    }
}
