// SPDX-License-Identifier: GPL-2.0-or-later
// Include beside the port's display geometry. Keeping these module names
// in place preserves the existing Rust symbols in the display bridge.
pub mod contacts;
pub mod mtev;
pub mod touch;

#[cfg(test)]
#[path = "tests.rs"]
mod touch_tests;
