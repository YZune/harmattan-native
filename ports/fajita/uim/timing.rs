// SPDX-License-Identifier: GPL-2.0-or-later
// Ten-second refresh, five-second transaction timeout, one second to
// deliver the change. Never reuse a previous registration after expiry.
pub const VALID_MS: i64 = 16_000;
pub const INTERVAL_MS: u32 = 250;

// Paired early radio only. Let CSD publish the first complete sample
// before Mission Control asks the session bus to activate Ring. Never
// require a particular SIM state or IMS registration to start the daemon.
#[cfg(any(test, early_account))]
pub fn before_accounts(mut published: impl FnMut() -> bool, mut wait: impl FnMut(u32) -> bool) {
    for _ in 0..VALID_MS / i64::from(INTERVAL_MS) {
        if published() || !wait(INTERVAL_MS) {
            break;
        }
    }
}

#[test]
fn account_handoff_is_bounded_even_if_cellular_is_unavailable() {
    use core::cell::Cell;
    for (after, expected) in [(0, 0), (2, 500), (100, VALID_MS)] {
        let elapsed = Cell::new(0);
        before_accounts(
            || elapsed.get() >= after * i64::from(INTERVAL_MS),
            |ms| {
                elapsed.set(elapsed.get() + i64::from(ms));
                true
            },
        );
        assert_eq!(elapsed.get(), expected);
    }
    let mut attempts = 0;
    before_accounts(
        || false,
        |_| {
            attempts += 1;
            false
        },
    );
    assert_eq!(attempts, 1);
}
