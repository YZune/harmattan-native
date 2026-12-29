// SPDX-License-Identifier: GPL-2.0-or-later
//! Only the isolated PR1.3 replay can answer the original flight-mode dialog.
//! Match glyph contours and both complete button interiors at 1x.
//! Leave the animated backdrop and the charging banner out of the comparison.
use crate::geometry::{HEIGHT, WIDTH};

type Frame = [[[u8; 4]; WIDTH as usize]; HEIGHT as usize];

fn ink(word: u32) -> u32 {
    // Antialiased Chinese edges differed by one shade between captures.
    // Require the same bright glyphs at every position, across all RGB channels.
    if word & 0x808080 == 0x808080 {
        0xffffff
    } else {
        0
    }
}

fn region(frame: &Frame, x: usize, y: usize, w: usize, h: usize, map: fn(u32) -> u32) -> u32 {
    frame[y..y + h]
        .iter()
        .flat_map(|row| &row[x..x + w])
        .fold(2166136261, |hash, pixel| {
            (hash ^ map(u32::from_le_bytes(*pixel) & 0xffffff)).wrapping_mul(16777619)
        })
}

fn matches(title: u32, buttons: u32) -> bool {
    title == 0x158d_aa07 && buttons == 0x0933_f801
}

#[derive(Default)]
#[repr(C)]
pub struct Startup {
    next: i64,
    owner: u64,
    answered_at: i64,
}

impl Startup {
    // Positive PID requests one No tap, -1 fails closed, -2 releases the
    // ordinary Home replay only after the genuine SIM error banner appears.
    fn poll(
        &mut self,
        ms: i64,
        mut dialog: impl FnMut() -> u64,
        banner: impl FnOnce() -> bool,
    ) -> i64 {
        let answered = self.answered_at > 0;
        if (!answered && ms >= 4500) || (answered && ms - self.answered_at >= 6000) {
            return -1;
        }
        if ms < self.next {
            return 0;
        }
        self.next = ms + 80;
        if answered {
            return if banner() { -2 } else { 0 };
        }
        let pid = dialog();
        if (2..=i32::MAX as u64).contains(&pid) && pid == self.owner {
            self.answered_at = ms;
            return pid as i64;
        }
        self.owner = pid;
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn offline_step(
    startup: &mut Startup,
    ms: i64,
    frame: &Frame,
    owner: extern "C" fn() -> u64,
) -> i64 {
    startup.poll(
        ms,
        || {
            if matches(
                region(frame, 20, 312, 440, 84, ink),
                region(frame, 85, 444, 310, 105, core::convert::identity),
            ) {
                owner()
            } else {
                0
            }
        },
        || region(frame, 20, 47, 135, 56, ink) == 0xd998_01db,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_response_needs_two_stable_samples_and_real_banner() {
        let mut s = Startup::default();
        for (ms, pid) in [
            (0, 1),
            (80, 1),
            (160, 4),
            (240, 0),
            (320, 4),
            (400, 5),
            (470, 5),
        ] {
            assert_eq!(s.poll(ms, || pid, || panic!()), 0);
        }
        assert_eq!(s.poll(480, || 5, || panic!()), 5);
        assert_eq!(s.poll(600, || panic!(), || false), 0);
        assert_eq!(s.poll(700, || panic!(), || true), -2);
        assert_eq!(s.poll(6480, || panic!(), || true), -1);
        assert_eq!(Startup::default().poll(4500, || 5, || true), -1);
    }

    #[test]
    fn both_dialog_regions_must_match() {
        assert_eq!(ink(0xfafafa), ink(0xfbfbfb));
        assert_eq!(ink(0x222222), ink(0x232323));
        assert_ne!(ink(0xfafafa), ink(0x222222));
        assert!(matches(0x158d_aa07, 0x0933_f801));
        assert!(!matches(0x158d_aa06, 0x0933_f801));
        assert!(!matches(0x158d_aa07, 0x0933_f800));
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        extern "C" fn owner() -> u64 {
            5
        }
        let mut state = Startup::default();
        for ms in [0, 100] {
            assert_eq!(offline_step(&mut state, ms, frame, owner), 0);
        }
        frame[312][20] = [0x33, 0x22, 0x11, 0x99];
        assert_eq!(
            region(frame, 20, 312, 1, 1, core::convert::identity),
            (2166136261u32 ^ 0x112233).wrapping_mul(16777619)
        );
    }
}
