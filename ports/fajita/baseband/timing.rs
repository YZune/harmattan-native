// SPDX-License-Identifier: GPL-2.0-or-later
//! Keep the paired ARM client and hardware observer on the same timeline.
//! Bound the paired session separately from IPC and WDS transactions.
//! The daily desktop never places a deadline on network registration.
#[cfg(mobile_live)]
pub const EXTRA_MS: i64 = match i64::from_str_radix(env!("FAJITA_MOBILE_EXTRA_MS"), 10) {
    Ok(ms) => ms,
    Err(_) => panic!("invalid mobile session duration"),
};

#[cfg(not(mobile_live))]
pub const EXTRA_MS: i64 = if cfg!(inbound) { 180_000 } else { 0 };

// The deployment bounds the lifetime of the session, never the timeout
// of an individual request. A partition boot has no paired return timer.
pub const fn session_end(base: i64) -> i64 {
    if cfg!(resident) {
        i64::MAX
    } else {
        base + EXTRA_MS
    }
}

// Leave room to release the call and both PDNs before the paired RAM timer.
#[cfg(any(daily, all(test, pr13_upstart)))]
pub const LIVE_END: i64 = session_end(200_000);

// Keep the measured browser open past a slow first HTTP response. Do
// not move the late radio checks or shorten the interactive data window.
#[cfg(any(all(data, not(daily)), all(mobile, not(data))))]
pub const PAGE_WAIT_MS: i64 = if cfg!(all(mobile, not(mobile_live))) {
    18_000
} else {
    0
};

// The Ring activation wait must also fit the existing phone startup budget.
#[cfg(phone)]
pub const PHONE_READY_MS: i64 = 24_000;

#[cfg(any(test, voice))]
pub fn next_transaction(previous: u16) -> Option<u16> {
    previous
        .checked_add(1)
        .or_else(|| cfg!(resident).then_some(1))
}

#[test]
fn transaction_wraps_only_for_local_service() {
    assert_eq!(next_transaction(0), Some(1));
    assert_eq!(next_transaction(65534), Some(65535));
    assert_eq!(next_transaction(65535), cfg!(resident).then_some(1));
}

#[cfg(all(test, daily))]
#[test]
fn lifetime_is_separate_from_request_timeouts() {
    if cfg!(resident) {
        assert_eq!(LIVE_END, i64::MAX);
        assert!(session_end(218_000) > 7 * 24 * 60 * 60 * 1000);
        assert_eq!(LIVE_END.saturating_add(10_000), i64::MAX);
    } else {
        assert_eq!(LIVE_END, 200_000 + EXTRA_MS);
        assert_eq!(session_end(218_000), LIVE_END.saturating_add(18_000));
    }
}
