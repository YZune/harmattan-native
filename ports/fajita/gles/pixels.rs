// SPDX-License-Identifier: GPL-2.0-or-later
//! Pixel store belongs to a context, even when its textures are shared.
#![forbid(unsafe_code)]

use super::{ContextId, Store};

pub const IMAGE: u32 = 0;
pub const SUB_IMAGE: u32 = 1;
pub const READ: u32 = 2;

const MAX_SIDE: u32 = 4096;
const MAX_UPLOAD: u32 = 8 * 1024 * 1024 - 48; // One batch minus its packet header.
const MAX_REPLY: u32 = 854 * 480 * 4;

pub(super) struct PixelStore {
    pack: u32,
    unpack: u32,
}

impl Default for PixelStore {
    fn default() -> Self {
        Self { pack: 4, unpack: 4 }
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct Rect {
    pub width: u32,
    pub height: u32,
    pub format: u32,
    pub kind: u32,
}

impl Rect {
    fn span(self, alignment: u32) -> Option<u32> {
        // Match the ARM32 wire layout. Mesa still checks legal format/type pairs.
        let bytes = match self.kind {
            0x1401 => match self.format {
                0x1908 | 0x80e1 => 4, // RGBA, BGRA
                0x1907 => 3,          // RGB
                0x190a => 2,          // luminance + alpha
                0x1906 | 0x1909 => 1, // alpha, luminance
                _ => return None,
            },
            0x8033 | 0x8034 | 0x8363 => 2, // packed 4444, 5551, 565
            _ => return None,
        };
        // Both dimensions are bounded by MAX_SIDE before entering here.
        // Only the gaps between rows participate in the transfer.
        let row = self.width * bytes;
        let stride = row.next_multiple_of(alignment);
        Some(if self.height == 0 {
            0
        } else {
            stride * (self.height - 1) + row
        })
    }
}

impl Store {
    pub fn pixel_store(&mut self, id: ContextId, name: u32, value: u32) -> bool {
        let Ok((i, j)) = self.locate(id) else {
            return false;
        };
        // Invalid calls must reach Mesa for glGetError without changing
        // either packing mode in the worker.
        let state = &mut self.groups[i].contexts[j].pixels;
        if matches!(value, 1 | 2 | 4 | 8) {
            match name {
                0x0d05 => state.pack = value,
                0x0cf5 => state.unpack = value,
                _ => {}
            }
        }
        true
    }

    pub fn pixel_bytes(&self, id: ContextId, op: u32, rect: Rect, payload: u32) -> Option<u32> {
        let (i, j) = self.locate(id).ok()?;
        let state = &self.groups[i].contexts[j].pixels;
        if rect.width > MAX_SIDE || rect.height > MAX_SIDE {
            return None;
        }
        match op {
            // glTexImage2D also allocates storage with a null data pointer.
            IMAGE if payload == 0 => Some(0),
            IMAGE | SUB_IMAGE => {
                let n = rect.span(state.unpack)?;
                (n == payload && n <= MAX_UPLOAD).then_some(n)
            }
            READ if payload == 0 => rect.span(state.pack).filter(|&n| n <= MAX_REPLY),
            _ => None,
        }
    }
}
