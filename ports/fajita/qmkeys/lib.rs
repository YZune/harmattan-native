// SPDX-License-Identifier: GPL-2.0-or-later
//! Reattach only the existing QmKeys connection, on its own Qt event loop.
#![cfg_attr(not(test), no_std)]

const FIRST: i32 = 25;
const MAX_TICKS: u32 = 16;

#[repr(C)]
#[derive(Default)]
pub struct Retry {
    ticks: u32,
}

// Positive delays arm a single Qt timer. Zero means idle. A negative delay
// stops this attempt. Never open a second socket or connect while closing.
#[unsafe(no_mangle)]
pub extern "C" fn key_interval() -> i32 {
    FIRST
}

#[unsafe(no_mangle)]
pub extern "C" fn key_tick(
    retry: &mut Retry,
    state: i32,
    peer: i32,
    uid: u32,
    gid: u32,
    dial: &mut bool,
) -> i32 {
    *dial = false;
    // Qt 4.7 QLocalSocket::LocalSocketState
    if state == 3 {
        retry.ticks = 0;
        return if peer > 1 && uid == 1000 && gid == 1000 {
            0
        } else {
            -1
        };
    }
    if !matches!(state, 0 | 2 | 6) || retry.ticks >= MAX_TICKS {
        retry.ticks = 0;
        return -1;
    }
    *dial = state == 0;
    let delay = FIRST << retry.ticks.min(3);
    retry.ticks += 1;
    delay
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    unsafe { abort() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_only_when_idle_and_stop_when_connected() {
        let mut r = Retry::default();
        let mut dial = false;
        for (state, again, step) in [
            (0, true, 25),
            (2, false, 50),
            (6, false, 100),
            (0, true, 200),
            (3, false, 0),
            (0, true, 25),
        ] {
            assert_eq!(key_tick(&mut r, state, 40, 1000, 1000, &mut dial), step);
            assert_eq!(dial, again);
        }
    }

    #[test]
    fn retries_are_bounded_and_private_to_a_client() {
        let mut r = Retry::default();
        let mut dial = false;
        let mut elapsed = key_interval();
        for _ in 0..MAX_TICKS {
            let delay = key_tick(&mut r, 0, 0, 0, 0, &mut dial);
            assert!(dial && (25..=200).contains(&delay));
            elapsed += delay;
        }
        assert!(elapsed <= 3000);
        assert_eq!(key_tick(&mut r, 0, 0, 0, 0, &mut dial), -1);
        assert!(!dial);
        assert_eq!(
            key_tick(&mut Retry::default(), 0, 0, 0, 0, &mut dial),
            FIRST
        );
    }

    #[test]
    fn reject_wrong_peers_and_states() {
        for (s, p, u, g) in [
            (3, 1, 1000, 1000),
            (3, 2, 0, 1000),
            (3, 2, 1000, 0),
            (4, 2, 1000, 1000),
        ] {
            let mut dial = true;
            assert_eq!(key_tick(&mut Retry::default(), s, p, u, g, &mut dial), -1);
            assert!(!dial);
        }
    }
}
