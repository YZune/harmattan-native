// SPDX-License-Identifier: GPL-2.0-or-later
//! 1× XRGB image to the portrait panel. Motion and Settings sample the same
//! filter as the CPU readback check and fallback, without scaling a full page.
#![forbid(unsafe_code)]

use crate::geometry::{BOTTOM, HEIGHT, TOP, VIEW, W, WIDTH};
use core::mem::MaybeUninit;

pub type Line = [[u8; 4]; WIDTH as usize];
pub type Output = [MaybeUninit<[u8; 4]>; W as usize];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Taps {
    first: u16,
    last: u16,
    weight: u32,
}

fn axis(p: i32, count: i32, span: i32) -> Taps {
    // Map pixel centres to Q8 before clamping to the first and last texels.
    let fixed = ((2 * p + 1) * count * 128 + span / 2) / span - 128;
    let limit = (count - 1) * 256;
    let clamped = fixed.clamp(0, limit);
    let first = (clamped >> 8) as u16;
    Taps {
        first,
        last: first + u16::from(0 < fixed && fixed < limit),
        weight: (clamped & 255) as u32,
    }
}

struct Row<'a> {
    top: &'a Line,
    bottom: &'a Line,
    weight: u32,
}

impl<'a> Row<'a> {
    fn new(source: impl Fn(usize) -> &'a Line, y: i32) -> Self {
        let v = axis(y, HEIGHT, VIEW);
        Self {
            top: source(v.first as usize),
            bottom: source(v.last as usize),
            weight: v.weight,
        }
    }

    #[inline]
    fn filter(&self, x: Taps) -> [u8; 4] {
        let left = x.first as usize;
        let right = x.last as usize;
        let mut pixel = [255; 4];
        for (c, out) in pixel[..3].iter_mut().enumerate() {
            let mix = |line: &Line| {
                u32::from(line[left][c]) * (256 - x.weight) + u32::from(line[right][c]) * x.weight
            };
            // Keep all 16 fractional bits until the final channel rounding.
            let sum = mix(self.top) * (256 - self.weight) + mix(self.bottom) * self.weight;
            *out = ((sum + 32768) >> 16) as u8;
        }
        pixel
    }
}

pub fn pixel<'a>(source: impl Fn(usize) -> &'a Line, x: i32, y: i32) -> u32 {
    if !(0..W).contains(&x) || !(TOP..=BOTTOM).contains(&y) {
        return 0;
    }
    let row = Row::new(source, y - TOP);
    u32::from_le_bytes(row.filter(axis(x, WIDTH, W)))
}

pub fn scale<'a, 'b>(
    source: impl Fn(usize) -> &'a Line,
    target: impl Iterator<Item = &'b mut Output>,
) {
    let columns: [Taps; W as usize] = core::array::from_fn(|x| axis(x as i32, WIDTH, W));
    for (y, out) in target.take(VIEW as usize).enumerate() {
        let row = Row::new(&source, y as i32);
        for (p, &x) in out.iter_mut().zip(&columns) {
            p.write(row.filter(x));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_centre_has_bounded_taps_and_the_nearest_q8_weight() {
        for (count, span) in [(WIDTH, W), (HEIGHT, VIEW)] {
            for p in 0..span {
                let t = axis(p, count, span);
                assert!(t.first <= t.last && t.last <= t.first + 1 && i32::from(t.last) < count);
                assert!(t.weight < 256);
                let centre = ((p as f64 + 0.5) * count as f64 / span as f64 - 0.5)
                    .clamp(0.0, (count - 1) as f64);
                assert_eq!(
                    u32::from(t.first) * 256 + t.weight,
                    (centre * 256.0).round() as u32
                );
            }
        }
    }

    #[test]
    fn a_quarter_of_one_does_not_round_up_twice() {
        let mut top = [[0; 4]; WIDTH as usize];
        top[1] = [1, 2, 255, 0];
        let bottom = [[0; 4]; WIDTH as usize];
        let row = Row {
            top: &top,
            bottom: &bottom,
            weight: 128,
        };
        assert_eq!(
            row.filter(Taps {
                first: 0,
                last: 1,
                weight: 128
            }),
            [0, 1, 64, 255]
        );
    }

    #[test]
    fn margins_do_not_read_source_memory() {
        for (x, y) in [
            (-1, TOP),
            (W, TOP),
            (0, TOP - 1),
            (0, BOTTOM + 1),
            (0, i32::MIN),
        ] {
            assert_eq!(pixel(|_| unreachable!(), x, y), 0);
        }
    }
}
