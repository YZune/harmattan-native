// SPDX-License-Identifier: GPL-2.0-or-later
//! Pixel centres shared by the panel scaler and physical input.
#![forbid(unsafe_code)]

// The port supplies the portrait panel size. The X canvas stays at 854 by 480.
pub const W: i32 = super::PANEL_SIZE.0;
pub const H: i32 = super::PANEL_SIZE.1;
pub const WIDTH: i32 = 480;
pub const HEIGHT: i32 = 854;
pub const VIEW: i32 = (W * HEIGHT + WIDTH / 2) / WIDTH;
pub const TOP: i32 = (H - VIEW) / 2;
pub const BOTTOM: i32 = TOP + VIEW - 1;

// Width fit with vertical margins. Reject panels needing a different fit
// or dimensions that could overflow the pixel-centre products.
const _: () = {
    assert!(W > 0 && H >= VIEW);
    assert!(2 * W as i64 * WIDTH as i64 <= i32::MAX as i64);
    assert!(2 * VIEW as i64 * HEIGHT as i64 <= i32::MAX as i64);
};

pub fn source_y(y: i32) -> i32 {
    ((2 * (y - TOP) + 1) * HEIGHT) / (2 * VIEW)
}

pub fn in_view(x: i32, y: i32) -> bool {
    (0..W).contains(&x) && (TOP..=BOTTOM).contains(&y)
}

// Xorg sees the landscape canvas. Sample pixel centres as in the display scaler.
pub fn landscape(x: i32, y: i32) -> (i32, i32) {
    let u = ((2 * x + 1) * WIDTH) / (2 * W);
    (source_y(y), WIDTH - 1 - u)
}
