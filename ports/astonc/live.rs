// SPDX-License-Identifier: GPL-2.0-only
//! Compare the original Qt decoder's 84 x 84 frames in X and on each
//! newly active KMS page. No timer or frame synthesis drives the movie.
#![forbid(unsafe_code)]

use crate::{aa551, gui, xroot};
use std::thread::sleep;
use std::time::{Duration, Instant};

// FNV-1a of the XRGB bytes returned by PR1.3 Xorg for each frame of the
// Maps calibration GIF in qt-gui.cpp. Two non-adjacent frames are identical.
const REFERENCE: [u64; 35] = [
    0x7956fd532d4b12fd,
    0x38bb3a70a9d304c0,
    0x77b54b8c63e61301,
    0xe40da7a3fa1fc820,
    0x3461c77f9d6462cd,
    0x2f33ed39f990ffdf,
    0xa3ed00d678ea94a8,
    0xe4f53b942f8f430d,
    0x4776cabef018cf2f,
    0x9793fad2f1f529b5,
    0x9ccbcda468dfcecb,
    0x486414be2c4cc310,
    0xba338d02ec7aaefc,
    0x91f3f6e3bec1b261,
    0x443fec879ae91f0d,
    0x9745df541f4cd6fd,
    0x1b9e2f5743bad778,
    0x5e0d1abde4dd62a9,
    0x47c3ad9586d0d587,
    0x6e3755f8fa9c3d54,
    0x731e3e9bf20b4323,
    0xcf472dd44d72d3a0,
    0x31de7e2b703cf7af,
    0xcabbe70aa4fb97bb,
    0xb1b41f500032053f,
    0x234024d079932f80,
    0x4776cabef018cf2f,
    0xc45bf897fad7461e,
    0x1f0f700de940dd3c,
    0x178d99b8ad9f44dc,
    0xce27a649fa1a7f22,
    0xecf76ee826e1aeb3,
    0xfa462f5471beaaed,
    0x641fbc99bad11807,
    0x62c64326a5a1cf5c,
];

#[derive(Default)]
pub struct Motion {
    previous: Option<u64>,
    possible: u64,
    streak: u32,
    longest: u32,
    breaks: u32,
    count: u32,
    time_ms: u64,
    gap_ms: u64,
    step: u8,
    error: i32,
}

fn signature(frame: &[u8]) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    for y in 198..282 {
        for &byte in &frame[(854 * y + 385) * 4..(854 * y + 469) * 4] {
            hash = (hash ^ byte as u64).wrapping_mul(0x100000001b3);
        }
    }
    hash
}

impl Motion {
    fn changed(&mut self, hash: u64) -> Result<bool, (u8, i32)> {
        if self.previous == Some(hash) {
            return Ok(false);
        }
        let mut slots = 0;
        for (i, &value) in REFERENCE.iter().enumerate() {
            if hash == value {
                slots |= 1 << i;
            }
        }
        if slots == 0 {
            return Err((3, 1003));
        }
        let next = slots & ((self.possible << 1) | (self.possible >> (REFERENCE.len() - 1)));
        if next == 0 {
            self.possible = slots;
            self.streak = 1;
            if self.previous.is_some() {
                self.breaks += 1;
            }
        } else {
            self.possible = next;
            self.streak += 1;
        }
        self.previous = Some(hash);
        Ok(true)
    }

    fn complete(&self) -> bool {
        // Require at least two uninterrupted loops and measure the original
        // 80 ms average interval from completed page flips, not poll times.
        self.count >= 106
            && self.longest >= 71
            && self.breaks == 0
            && self.gap_ms > 0
            && self.gap_ms <= 160
            && (72..=88).contains(&(self.time_ms / (self.count - 1) as u64))
    }

    fn capture(
        &mut self,
        session: &mut gui::Session,
        screen: &mut aa551::Scanout,
        notify: &mut impl FnMut(u8),
    ) -> Result<(), (u8, i32)> {
        let mut reader = xroot::Reader::open().map_err(|_| (1, 1001))?;
        let mut root = vec![0u8; xroot::BYTES];
        // Initialize both full pages before the first timed sample. This
        // leaves only the original movie's damage to update on each flip.
        screen.prepare(|pixels, stride| session.paint(pixels, stride))?;
        let start = Instant::now();
        while !session.playing() {
            if !session.alive() || screen.expired() || start.elapsed() >= Duration::from_secs(1) {
                return Err((2, 1002));
            }
            sleep(Duration::from_millis(6));
        }
        while start.elapsed() < Duration::from_secs(35) && !screen.expired() {
            if !session.alive() {
                return Err((2, 1002));
            }
            reader.pixels(&mut root).map_err(|_| (1, 1002))?;
            // A mapped GIF plugin can precede Qt's first expose. Only
            // accept the exact original wallpaper during this interval.
            if self.count == 0
                && start.elapsed() < Duration::from_secs(1)
                && session.is_wallpaper(&root)
            {
                sleep(Duration::from_millis(6));
                continue;
            }
            if !self.changed(signature(&root))? {
                sleep(Duration::from_millis(6));
                continue;
            }
            screen.present(|pixels, stride| patch(pixels, stride, &root))?;
            screen.inspect(|pixels, stride| matches_page(pixels, stride, &root))?;
            self.count += 1;
            self.longest = self.longest.max(self.streak);
            self.time_ms = (screen.clock.last_us - screen.clock.first_us) / 1000;
            self.gap_ms = screen.clock.longest_us.div_ceil(1000);
            if self.count == 1 {
                notify(26);
            }
            if self.count == 71 {
                notify(27);
            }
            if self.count % 35 == 0 && !screen.healthy() {
                return Err((17, 1017));
            }
        }
        if !screen.healthy() || !session.playing() {
            return Err((17, 1017));
        }
        if !self.complete() {
            return Err((18, 1018));
        }
        Ok(())
    }

    pub fn run(
        session: &mut gui::Session,
        screen: &mut aa551::Scanout,
        mut notify: impl FnMut(u8),
    ) -> Self {
        let mut status = Self::default();
        (status.step, status.error) = match status.capture(session, screen, &mut notify) {
            Ok(()) => (20, 0),
            Err(reason) => reason,
        };
        status
    }
    pub fn ok(&self) -> bool {
        self.step == 20 && self.error == 0 && self.complete()
    }
    pub fn summary(&self) -> String {
        format!(
            " V{}.{} R{}.{}.{} J{}.{}",
            self.step, self.error, self.count, self.longest, self.breaks, self.time_ms, self.gap_ms
        )
    }
}

fn colour(root: &[u8], x: usize, y: usize) -> u32 {
    if let Some((u, v)) = gui::landscape(x, y) {
        let i = 4 * (u + 854 * v);
        u32::from_le_bytes([root[i], root[i + 1], root[i + 2], 0])
    } else {
        0
    }
}

// After both pages have been painted completely, only the movie can change.
// Round its footprint outwards. This shortcut never applies to desktop frames.
fn patch(dst: &mut [u32], stride: usize, root: &[u8]) {
    for y in 1276..1504 {
        for x in 518..746 {
            dst[y * stride + x] = colour(root, x, y);
        }
    }
}

fn matches_page(src: &[u32], stride: usize, root: &[u8]) -> bool {
    // Sample every logical movie pixel and the static background and margins.
    for y in (1276..1504).step_by(2) {
        for x in (518..746).step_by(2) {
            if src[y * stride + x] != colour(root, x, y) {
                return false;
            }
        }
    }
    [0, 264, 265, 720, 2100, 2513, 2514, 2779]
        .into_iter()
        .all(|y| {
            [0, 350, 632, 1060, 1263]
                .into_iter()
                .all(|x| src[y * stride + x] == colour(root, x, y))
        })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn two_equal_positions_do_not_break_the_cycle() {
        for start in 0..35 {
            let mut m = Motion::default();
            for &frame in REFERENCE.iter().cycle().skip(start).take(112) {
                assert!(m.changed(frame).unwrap());
                assert!(!m.changed(frame).unwrap());
            }
            assert_eq!((m.streak, m.breaks), (112, 0));
            assert!(m.changed(0).is_err());
        }
    }

    #[test]
    fn require_complete_ordered_active_flips() {
        let mut m = Motion::default();
        for i in [0, 1, 3, 4] {
            m.changed(REFERENCE[i]).unwrap();
        }
        assert_eq!((m.streak, m.breaks), (2, 1));
        m.count = 141;
        m.longest = 120;
        m.time_ms = 11200;
        m.gap_ms = 82;
        assert!(!m.complete());
        m.breaks = 0;
        assert!(m.complete());
        m.time_ms = 4000;
        assert!(!m.complete());
        m.time_ms = 11200;
        m.gap_ms = 350;
        assert!(!m.complete());
    }

    #[test]
    fn centred_damage_matches_full_repaint_and_checks_both_margins() {
        let mut root: Vec<_> = (0..854 * 480u32).flat_map(u32::to_le_bytes).collect();
        let stride = 1280;
        let mut initial = vec![u32::MAX; stride * 2780];
        gui::paint(&mut initial, stride, &root);
        let mut full = initial.clone();
        for y in 198..282 {
            for x in 385..469 {
                root[(y * 854 + x) * 4] ^= 0xff;
            }
        }
        assert!(!matches_page(&initial, stride, &root));
        gui::paint(&mut full, stride, &root);
        patch(&mut initial, stride, &root);
        assert!(initial == full && matches_page(&initial, stride, &root));
        for at in [0, 264 * stride + 1263, 2514 * stride + 632, 2779 * stride] {
            initial[at] ^= 1;
            assert!(!matches_page(&initial, stride, &root));
            initial[at] ^= 1;
        }
        let mut visited = std::collections::BTreeSet::new();
        for y in (1276..1504).step_by(2) {
            for x in (518..746).step_by(2) {
                visited.insert(gui::landscape(x, y).unwrap());
            }
        }
        for y in 198..282 {
            for x in 385..469 {
                assert!(visited.contains(&(x, y)));
            }
        }
    }
}
