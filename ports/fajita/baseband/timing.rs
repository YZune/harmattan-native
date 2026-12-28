// SPDX-License-Identifier: GPL-2.0-or-later
//! Keep the paired ARM client and hardware observer on the same timeline.
//! Extend only the connected window. Registration, IPC and WDS timeouts
//! are unchanged for the interactive desktop.
#[cfg(mobile_live)]
pub const EXTRA_MS: i64 = match i64::from_str_radix(env!("FAJITA_MOBILE_EXTRA_MS"), 10) {
    Ok(ms) => ms,
    Err(_) => panic!("invalid mobile session duration"),
};

#[cfg(not(mobile_live))]
pub const EXTRA_MS: i64 = 0;
