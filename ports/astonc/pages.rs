// SPDX-License-Identifier: GPL-2.0-only
//! Check the same 37 x 36 RGB grid used by the existing GLES client.
//! On the launcher, also compare all 480 x 854 source pixel centres on
//! the active page and retain only that known PR1.3 image for the owner.
#![forbid(unsafe_code)]
use crate::{
    gui::{self, geometry},
    xroot::{self, windows::Swap},
};

const W: usize = geometry::W as usize;
const TOP: usize = geometry::TOP as usize;
const VIEW: usize = geometry::VIEW as usize;
const WIDTH: usize = geometry::WIDTH as usize;
const HEIGHT: usize = geometry::HEIGHT as usize;

// Entire XRGB root on the locked, Chinese Blanco session, with the factory
// calendar icon. No masks for the icons, their labels or the status area.
pub const HOME: u64 = 0xb771d911353f311d;
pub const CALC: u64 = 0x264e894bfde05d82;

fn src(data: &[u8], x: usize, y: usize) -> u32 {
    let at = 4 * (y + xroot::WIDTH * (WIDTH - 1 - x));
    u32::from_le_bytes([data[at], data[at + 1], data[at + 2], 0])
}

fn centre(x: usize, y: usize) -> (usize, usize) {
    (
        (2 * x + 1) * W / (2 * WIDTH),
        TOP + (2 * y + 1) * VIEW / (2 * HEIGHT),
    )
}

fn pixel(data: &[u32], stride: usize, x: usize, y: usize) -> u32 {
    let (col, row) = centre(x, y);
    data[row * stride + col] & 0xffffff
}

pub fn grid(data: &[u8]) -> (u32, u32) {
    let mut tag = 2166136261u32;
    let mut sum = 0u32;
    for y in (42..HEIGHT).step_by(23) {
        for x in (1..WIDTH).step_by(13) {
            let p = src(data, x, y);
            tag = (tag ^ p).wrapping_mul(16777619);
            sum += (p & 255) + ((p >> 8) & 255) + (p >> 16);
        }
    }
    (tag, sum)
}

pub fn matched(data: &[u8], swap: Swap) -> bool {
    swap.number != 0 && grid(data) == (swap.grid, swap.sum)
}

pub fn check(page: &[u32], stride: usize, root: &[u8], all: bool) -> bool {
    if stride < W || page.len() / stride < geometry::H as usize || root.len() != xroot::BYTES {
        return false;
    }
    for y in [0, TOP - 1, TOP + VIEW, geometry::H as usize - 1] {
        if [0, W / 2, W - 1]
            .iter()
            .any(|&x| page[y * stride + x] & 0xffffff != 0)
        {
            return false;
        }
    }
    if all {
        (0..HEIGHT).all(|y| (0..WIDTH).all(|x| pixel(page, stride, x, y) == src(root, x, y)))
    } else {
        (42..HEIGHT).step_by(23).all(|y| {
            (1..WIDTH)
                .step_by(13)
                .all(|x| pixel(page, stride, x, y) == src(root, x, y))
        })
    }
}

pub fn read_home(page: &[u32], stride: usize, root: &[u8]) -> Option<Vec<u8>> {
    if gui::signature(root) != HOME || !check(page, stride, root, true) {
        return None;
    }
    let mut data = Vec::with_capacity(WIDTH * HEIGHT * 3);
    for y in 0..HEIGHT {
        for x in 0..WIDTH {
            let bytes = pixel(page, stride, x, y).to_be_bytes();
            data.extend_from_slice(&bytes[1..]);
        }
    }
    Some(data)
}

#[derive(Default)]
pub struct Travel {
    pub points: u32,
    pub min: u32,
    pub max: u32,
    pub elapsed: u32,
    pub gap: u32,
    last: Option<(Swap, u64)>,
}

impl Travel {
    // Record real translations of the full application quad on distinct
    // active pages only. No threshold here affects gesture processing.
    pub fn observe(&mut self, event: Swap, flip_us: u64) {
        if !(1..480000).contains(&event.dx) {
            return;
        }
        let x = event.dx as u32;
        if let Some((prev, t)) = self.last {
            if prev.number >= event.number || prev.dx == event.dx || flip_us <= t {
                return;
            }
            let gap = (flip_us - t) as u32;
            self.gap = self.gap.max(gap);
            self.elapsed += gap;
            self.min = self.min.min(x);
        } else {
            self.min = x;
        }
        self.max = self.max.max(x);
        self.points += 1;
        self.last = Some((event, flip_us));
    }
    pub fn moved(&self) -> bool {
        self.points >= 2 && self.min < self.max && self.elapsed > 0
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn round_trip_every_n9_pixel_and_boundaries() {
        let root: Vec<_> = (0..(xroot::BYTES / 4) as u32)
            .flat_map(u32::to_le_bytes)
            .collect();
        let stride = W + 16;
        let mut page = vec![0; stride * geometry::H as usize];
        gui::paint(&mut page, stride, &root);
        assert!(check(&page, stride, &root, true));
        for (x, y) in [(0, 0), (1, 42), (479, 853), (203, 665)] {
            let (u, v) = centre(x, y);
            assert_eq!(gui::landscape(u, v), Some((y, WIDTH - 1 - x)));
            page[v * stride + u] ^= 8;
            assert!(!check(&page, stride, &root, true));
            if (x, y) == (1, 42) {
                assert!(!check(&page, stride, &root, false));
            }
            page[v * stride + u] ^= 8;
        }
        assert_eq!(grid(&vec![0; xroot::BYTES]), (2228549333, 0));
        assert_eq!(grid(&vec![255; xroot::BYTES]), (2637219393, 1018980));
        assert!(read_home(&page, stride, &root).is_none());
    }
    #[test]
    fn intermediate_frames_must_be_distinct_and_ordered() {
        let mut m = Travel::default();
        for (n, dx, t) in [
            (1, 0, 2),
            (2, -10, 3),
            (3, 480000, 4),
            (4, 120, 5),
            (4, 150, 6),
            (5, 120, 7),
            (6, 40, 4),
        ] {
            m.observe(
                Swap {
                    number: n,
                    dx,
                    ..Default::default()
                },
                t,
            );
        }
        assert!(!m.moved());
        m.observe(
            Swap {
                number: 7,
                dx: 457000,
                ..Default::default()
            },
            30005,
        );
        assert!(m.moved());
        assert_eq!(
            (m.points, m.min, m.max, m.elapsed, m.gap),
            (2, 120, 457000, 30000, 30000)
        );
    }
}
