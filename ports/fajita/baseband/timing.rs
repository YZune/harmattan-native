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
pub const EXTRA_MS: i64 = if cfg!(inbound) { 180_000 } else { 0 };

// Leave room to release the call and both PDNs before the paired RAM timer.
#[cfg(daily)]
pub const LIVE_END: i64 = 200_000 + EXTRA_MS;

// Keep the measured browser open past a slow first HTTP response. Do
// not move the late radio checks or shorten the interactive data window.
#[cfg(any(all(data, not(daily)), all(mobile, not(data))))]
pub const PAGE_WAIT_MS: i64 = if cfg!(all(mobile, not(mobile_live))) {
    18_000
} else {
    0
};
