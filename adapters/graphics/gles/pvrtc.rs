// SPDX-License-Identifier: GPL-2.0-or-later
//! Square, level-zero PVRTC1 4 bpp textures used by MProgressIndicator.
//! The original shaders consume RGBA with the original texture coordinates.
#![forbid(unsafe_code)]

use super::objects::Error;
use alloc::vec::Vec;

type Pixel = [u8; 4];

struct Block {
    // Both endpoints fit in one vector of eight 16-bit channels.
    colors: [u16; 8],
    punch: bool,
    weights: u32,
}

// PVRTC interleaves block coordinates, with the low bit coming from y.
fn spread(mut v: usize) -> usize {
    v = (v | v << 8) & 0x00ff_00ff;
    v = (v | v << 4) & 0x0f0f_0f0f;
    v = (v | v << 2) & 0x3333_3333;
    (v | v << 1) & 0x5555_5555
}

fn endpoint(b: u16, first: bool) -> [u16; 4] {
    // The first endpoint shares its low bit with the modulation mode.
    if b & 0x8000 != 0 {
        let blue = if first {
            (b & 30) | (b >> 4 & 1)
        } else {
            b & 31
        };
        [b >> 10 & 31, b >> 5 & 31, blue, 15]
    } else {
        let blue = if first {
            (b << 1 & 28) | (b >> 2 & 3)
        } else {
            (b << 1 & 30) | (b >> 3 & 1)
        };
        [
            (b >> 7 & 30) | (b >> 11 & 1),
            (b >> 3 & 30) | (b >> 7 & 1),
            blue,
            b >> 11 & 14,
        ]
    }
}

impl Block {
    fn from_bytes([w, x, y, z, a, b, c, d]: [u8; 8]) -> Self {
        let p = endpoint(u16::from_le_bytes([a, b]), true);
        let q = endpoint(u16::from_le_bytes([c, d]), false);
        Self {
            colors: [p[0], p[1], p[2], p[3], q[0], q[1], q[2], q[3]],
            punch: a & 1 != 0,
            weights: u32::from_le_bytes([w, x, y, z]),
        }
    }

    fn blend(&self, colors: [u16; 8], px: usize, py: usize, rgba: bool) -> Pixel {
        let code = (self.weights >> (2 * (px & 3) + 8 * (py & 3))) & 3;
        const WEIGHTS: [[u16; 4]; 2] = [[0, 3, 5, 8], [0, 4, 4, 8]];
        let weight = WEIGHTS[self.punch as usize][code as usize];
        let mut pixel = core::array::from_fn(|c| {
            let a = expand(colors[c], c == 3);
            let b = expand(colors[c + 4], c == 3);
            (((8 - weight) * a + weight * b) >> 3) as u8
        });
        if !rgba {
            pixel[3] = 255;
        } else if self.punch && code == 2 {
            pixel[3] = 0;
        }
        pixel
    }
}

// Keep the 5:5:5:4 endpoint precision through both bilinear passes.
// The largest intermediate is 31 * 4 * 4.
fn interpolate(a: &[u16; 8], b: &[u16; 8], fraction: usize) -> [u16; 8] {
    let f = fraction as u16;
    core::array::from_fn(|i| (4 - f) * a[i] + f * b[i])
}

fn expand(value: u16, alpha: bool) -> u16 {
    if alpha {
        value + (value >> 4)
    } else {
        (value >> 1) + (value >> 6)
    }
}

pub fn decode(
    width: u32,
    bytes: u32,
    rgba: bool,
    read: impl Fn(usize) -> [u8; 8],
) -> Result<Vec<Pixel>, Error> {
    if !(8..=2048).contains(&width) || !width.is_power_of_two() || bytes != width * width / 2 {
        return Err(Error::Invalid);
    }
    let side = width as usize;
    let mut pixels = Vec::new();
    pixels
        .try_reserve_exact(side * side)
        .map_err(|_| Error::NoMemory)?;
    pixels.resize(side * side, [0; 4]);
    let blocks = side / 4;
    let mask = blocks - 1;
    let fetch = |x, y| {
        let index = (spread(x & mask) << 1) | spread(y & mask);
        Block::from_bytes(read(8 * index))
    };
    // Each 4x4 region straddles four blocks. The right pair and its
    // vertical interpolation become the next region's left column.
    let column = |pair: &[Block; 2]| -> [[u16; 8]; 4] {
        core::array::from_fn(|v| interpolate(&pair[0].colors, &pair[1].colors, v))
    };
    for y in 0..blocks {
        let mut prev = [fetch(0, y), fetch(0, y + 1)];
        let mut left = column(&prev);
        for x in 0..blocks {
            let next = [fetch(x + 1, y), fetch(x + 1, y + 1)];
            let right = column(&next);
            for v in 0..4 {
                // Block centres are two pixels in from each edge.
                let py = (4 * y + v + 2) & (side - 1);
                for u in 0..4 {
                    let px = (4 * x + u + 2) & (side - 1);
                    let block = if u < 2 { &prev[v / 2] } else { &next[v / 2] };
                    let colors = interpolate(&left[v], &right[v], u);
                    pixels[py * side + px] = block.blend(colors, px, py, rgba);
                }
            }
            prev = next;
            left = right;
        }
    }
    Ok(pixels)
}
