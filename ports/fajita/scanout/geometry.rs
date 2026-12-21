// SPDX-License-Identifier: GPL-2.0-or-later
//! Pixel centres shared by the panel scaler and physical input.
#![forbid(unsafe_code)]

pub const W: i32 = 1080;
pub const H: i32 = 2340;
pub const WIDTH: i32 = 480;
pub const HEIGHT: i32 = 854;
pub const VIEW: i32 = (W * HEIGHT + WIDTH / 2) / WIDTH;
pub const TOP: i32 = (H - VIEW) / 2;
pub const BOTTOM: i32 = TOP + VIEW - 1;

pub fn source_y(y: i32) -> i32 {
    ((2 * (y - TOP) + 1) * HEIGHT) / (2 * VIEW)
}
