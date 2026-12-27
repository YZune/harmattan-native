// SPDX-License-Identifier: GPL-2.0-or-later
//! Split the independent X root copy across a producer and one helper.
//! The caller holds the native mutex for each state transition. Neither
//! participant can return the source to Xorg until join finishes.
use crate::geometry::HEIGHT;

// Keep the split on a full 16-texel boundary of the landscape input.
const SPLIT: i32 = (HEIGHT / 2) & !15;
const WAIT: i32 = -1;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u32)]
pub enum Rotation {
    #[default]
    Idle,
    Offered,
    Reading,
    Stopped,
}

const _: () = {
    assert!(size_of::<Rotation>() == 4 && align_of::<Rotation>() == 4);
    assert!(SPLIT > 0 && SPLIT < HEIGHT && SPLIT % 16 == 0);
};

/// Return the producer's first output row. If a helper could not start,
/// the producer rotates the whole image without publishing a job.
#[unsafe(no_mangle)]
pub extern "C" fn rotation_offer(state: &mut Rotation, available: bool) -> i32 {
    if available && *state == Rotation::Idle {
        *state = Rotation::Offered;
        SPLIT
    } else {
        0
    }
}

/// The first caller takes [0, SPLIT). A late helper never reads a stale
/// pointer. If it already started, the producer waits for the last store.
/// A negative result means to sleep on the condition and check again.
#[unsafe(no_mangle)]
pub extern "C" fn rotation_take(state: &mut Rotation, helper: bool) -> i32 {
    match (*state, helper) {
        (Rotation::Offered, _) => {
            *state = if helper { Rotation::Reading } else { Rotation::Idle };
            SPLIT
        }
        (Rotation::Idle, true) | (Rotation::Reading, _) => WAIT,
        (Rotation::Idle, false) | (Rotation::Stopped, _) => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn rotation_done(state: &mut Rotation) {
    if *state == Rotation::Reading {
        *state = Rotation::Idle;
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn rotation_stop(state: &mut Rotation) {
    if *state == Rotation::Idle {
        *state = Rotation::Stopped;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn both_completion_orders_cover_every_row_once() {
        let mut state = Rotation::default();
        for round in 0..1000 {
            assert_eq!(rotation_take(&mut state, true), WAIT);
            let start = rotation_offer(&mut state, true);
            let helper_first = round % 3 != 0;
            let end = rotation_take(&mut state, helper_first);
            assert_eq!(end, start);
            assert_eq!(end, SPLIT);
            if helper_first {
                if round % 3 == 1 {
                    // Spurious wakes cannot let either endpoint run the band twice.
                    for _ in 0..2 {
                        assert_eq!(rotation_take(&mut state, false), WAIT);
                    }
                }
                rotation_done(&mut state);
                assert_eq!(rotation_take(&mut state, false), 0);
            }
            assert_eq!(state, Rotation::Idle);
        }
        rotation_stop(&mut state);
        assert_eq!(rotation_take(&mut state, true), 0);
    }

    #[test]
    fn failed_creation_and_shutdown_leave_no_loan() {
        let mut state = Rotation::default();
        assert_eq!(rotation_offer(&mut state, false), 0);
        assert_eq!(state, Rotation::Idle);
        rotation_stop(&mut state);
        assert_eq!(rotation_offer(&mut state, true), 0);
        assert_eq!(rotation_take(&mut state, false), 0);
        assert_eq!(rotation_take(&mut state, true), 0);
    }
}
