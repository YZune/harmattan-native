// SPDX-License-Identifier: GPL-2.0-or-later
//! The 6T controller reports contacts only. Preserve its existing adapter
//! for the MSC_GESTURE input expected by PR1.3 MCE in standby.
#![forbid(unsafe_code)]

use super::touch::{Action, DOWN, IGNORED, Touch, UP};

#[derive(Default)]
#[repr(C)]
pub struct Taps {
    down: i64,
    last: i64,
    x: i32,
    y: i32,
}

impl Taps {
    fn near(&self, a: Action, limit: u32) -> bool {
        a.x.abs_diff(self.x) <= limit && a.y.abs_diff(self.y) <= limit
    }

    // Measure the gap from the first release to the next press. If the
    // gap or distance is too large, this press can still start a new pair.
    pub fn contact(&mut self, a: Action, t: &Touch, now: i64) -> bool {
        if t.state == IGNORED {
            *self = Self::default();
        } else if a.kind == DOWN {
            if !(30..=400).contains(&now.saturating_sub(self.last)) || !self.near(a, 108) {
                self.last = 0;
            }
            (self.x, self.y, self.down) = (a.x, a.y, now);
        } else if self.down == 0
            || !(0..=300).contains(&now.saturating_sub(self.down))
            || !self.near(a, 36)
        {
            *self = Self::default();
        } else if a.kind == UP {
            let paired = self.last != 0;
            self.last = if paired { 0 } else { now };
            self.down = 0;
            return paired;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::input::touch::MOVE;

    fn tap(pair: &mut Taps, at: i64, duration: i64, x: i32, y: i32, drift: i32) -> bool {
        let finger = Touch::default();
        assert!(!pair.contact(Action { kind: DOWN, x, y }, &finger, at));
        let up = Action {
            kind: UP,
            x: x + drift,
            y: y - drift,
        };
        pair.contact(up, &finger, at + duration)
    }

    #[test]
    fn both_taps_use_inclusive_release_gap_duration_and_axis_limits() {
        for gap in [29, 30, 400, 401] {
            for hold in [0, 300, 301] {
                for dx in [-109i32, -108, 0, 108, 109] {
                    for drift in [-37i32, -36, 0, 36, 37] {
                        let mut pair = Taps::default();
                        assert!(!tap(&mut pair, 1000, 300, 500, 800, 36));
                        let second = tap(&mut pair, 1300 + gap, hold, 500 + dx, 800 - dx, drift);
                        assert_eq!(
                            second,
                            (30..=400).contains(&gap)
                                && hold <= 300
                                && dx.abs() <= 108
                                && drift.abs() <= 36
                        );
                        assert_eq!(pair.down, 0);
                        assert_eq!(pair.last != 0, !second && hold <= 300 && drift.abs() <= 36);
                    }
                }
            }
        }
    }

    #[test]
    fn one_bad_move_or_a_clock_reversal_breaks_the_whole_pair() {
        for (x, y, at) in [
            (537, 800, 1210),
            (500, 763, 1210),
            (500, 800, 1199),
            (500, 800, 1501),
        ] {
            let mut pair = Taps::default();
            let finger = Touch::default();
            assert!(!tap(&mut pair, 1000, 40, 500, 800, 0));
            let down = Action {
                kind: DOWN,
                x: 500,
                y: 800,
            };
            assert!(!pair.contact(down, &finger, 1200));
            assert!(!pair.contact(Action { kind: MOVE, x, y }, &finger, at));
            assert_eq!((pair.down, pair.last), (0, 0));
            assert!(!pair.contact(Action { kind: UP, ..down }, &finger, at + 20));
            assert!(!tap(&mut pair, 1600, 40, 500, 800, 0));
            assert!(tap(&mut pair, 1700, 40, 500, 800, 0));
            assert!(!tap(&mut pair, 1800, 40, 500, 800, 0));
        }
    }
}
