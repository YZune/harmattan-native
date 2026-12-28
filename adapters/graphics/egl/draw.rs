// SPDX-License-Identifier: GPL-2.0-or-later
//! Draw bounds on the client side of the ARM32 wire protocol.
#![forbid(unsafe_code)]

use super::buffers::Client;

pub const VECTOR: u32 = 65536;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Draw {
    pub required: u32,
    pub bytes: u32,
    pub offset: u32,
}

impl Draw {
    pub fn arrays(first: u32, count: u32) -> Option<Self> {
        if first > VECTOR || count > VECTOR {
            return None;
        }
        Some(Self {
            required: first + count,
            ..Self::default()
        })
    }

    // An index may start on an odd byte. Read the same little-endian
    // representation from a CPU array or the bound element buffer.
    fn limit(bytes: usize, width: usize, read: impl Fn(usize) -> u8) -> Option<u32> {
        let high = if width == 1 {
            u32::from((0..bytes).map(read).max()?)
        } else {
            u32::from(
                (0..bytes)
                    .step_by(2)
                    .map(|i| u16::from_le_bytes([read(i), read(i + 1)]))
                    .max()?,
            )
        };
        Some(high + 1)
    }

    pub fn elements(
        client: &Client,
        token: u32,
        count: u32,
        kind: u32,
        address: usize,
        read: impl Fn(usize) -> u8,
    ) -> Option<Self> {
        let c = client.context(token)?;
        if !(1..=VECTOR).contains(&count) {
            return None;
        }
        let width = match kind {
            0x1401 => 1,
            0x1403 => 2,
            _ => return None,
        };
        let bytes = count as usize * width;
        if let Some(data) = client.indices(c) {
            let src = data.get(address..address.checked_add(bytes)?)?;
            Some(Self {
                required: Self::limit(bytes, width, |i| src[i])?,
                bytes: 0,
                offset: address as u32,
            })
        } else if address != 0 {
            Some(Self {
                required: Self::limit(bytes, width, read)?,
                bytes: bytes as u32,
                offset: 0,
            })
        } else {
            None
        }
    }
}
