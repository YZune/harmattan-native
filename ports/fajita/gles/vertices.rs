// SPDX-License-Identifier: GPL-2.0-or-later
//! Vertex array state is local to one context. Only VBO storage is shared.
//! Names may be reused while a sibling still draws from the earlier instance.
#![forbid(unsafe_code)]

use super::{ContextId, Error, Real, Result, Store, buffers::Buffers, reserve};
use alloc::vec::Vec;

pub const ATTRS: usize = 16;
const VECTOR: u32 = 65536;
pub const DATA: u32 = 0;
pub const VBO: u32 = 1;
pub const META: u32 = 2;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Format {
    pub size: u32,
    pub kind: u32,
    pub normalized: u32,
    pub stride: u32,
}

impl Format {
    fn element(self) -> Result<u32> {
        if !(1..=4).contains(&self.size) || self.normalized > 255 || self.stride > VECTOR {
            return Err(Error::Invalid);
        }
        let width = match self.kind {
            0x1400 | 0x1401 => 1, // byte
            0x1402 | 0x1403 => 2, // short
            0x1406 | 0x140c => 4, // float, fixed
            _ => return Err(Error::Invalid),
        };
        Ok(width * self.size)
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct Input {
    pub index: u32,
    pub format: Format,
    pub mode: u32,
    pub offset: u32,
}

#[derive(Clone, Copy, Default)]
enum Source {
    #[default]
    Missing,
    Client(u32),
    Buffer(Real, u32),
    // The client sends a new copy for every draw. Never draw stale bytes
    // after a failed copy, even when the previous allocation was large enough.
    Failed,
}

#[derive(Default)]
struct Attribute {
    format: Format,
    element: u32,
    source: Source,
    // Word alignment for Mesa, byte lengths for bounds. Keep capacity for
    // subsequent draws in this context, including across metadata updates.
    words: Vec<u32>,
}

#[derive(Default)]
pub(super) struct Arrays {
    enabled: u16,
    attrs: [Attribute; ATTRS],
}

pub enum Pointer<'a> {
    Client(&'a [u32]),
    Buffer(u32),
    Missing,
}

#[repr(u32)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Draw {
    Invalid = 0,
    Direct = 1,
    IndexedBuffer = 2,
    NoMemory = 3,
    OutOfRange = 4,
}

impl Arrays {
    pub(super) fn buffer(&self, slot: usize) -> Option<Real> {
        match self.attrs.get(slot)?.source {
            Source::Buffer(real, _) => Some(real),
            _ => None,
        }
    }

    pub(super) fn holds(&self, id: Real) -> bool {
        self.attrs
            .iter()
            .any(|a| matches!(a.source, Source::Buffer(r, _) if r == id))
    }

    pub(super) fn detach(&mut self, id: Real) -> u32 {
        let mut mask = 0;
        for (i, attr) in self.attrs.iter_mut().enumerate() {
            if matches!(attr.source, Source::Buffer(r, _) if r == id) {
                attr.source = Source::Missing;
                mask |= 1 << i;
            }
        }
        mask
    }

    fn check(&self, buffers: &Buffers, required: u32, draw: Draw) -> Draw {
        if required == 0 {
            return draw;
        }
        let mut active = self.enabled;
        while active != 0 {
            let a = &self.attrs[active.trailing_zeros() as usize];
            active &= active - 1;
            let (offset, available) = match a.source {
                Source::Missing => return Draw::Invalid,
                Source::Failed => return Draw::NoMemory,
                Source::Client(bytes) => (0, bytes as usize),
                Source::Buffer(real, off) => {
                    let Some(data) = buffers.storage(real) else {
                        return Draw::Invalid;
                    };
                    (off, data.len())
                }
            };
            let step = if a.format.stride == 0 {
                a.element
            } else {
                a.format.stride
            };
            // A stride can be smaller than the element. The final element
            // needs its full byte width, without any trailing padding.
            let end = u64::from(offset)
                + u64::from(required - 1) * u64::from(step)
                + u64::from(a.element);
            if end > available as u64 {
                return match a.source {
                    Source::Buffer(..) => Draw::OutOfRange,
                    _ => Draw::Invalid,
                };
            }
        }
        draw
    }
}

// Both inline indices and the private EBO shadow follow the little-endian
// wire format. The byte reader also handles an odd base address or offset.
pub(super) fn required(bytes: usize, width: usize, read: impl Fn(usize) -> u8) -> Option<u32> {
    match width {
        1 => (0..bytes).map(read).max().map(|v| u32::from(v) + 1),
        2 if bytes.is_multiple_of(2) => (0..bytes)
            .step_by(2)
            .map(|i| u16::from_le_bytes([read(i), read(i + 1)]))
            .max()
            .map(|v| u32::from(v) + 1),
        _ => None,
    }
}

impl Store {
    pub fn enable_array(&mut self, id: ContextId, index: u32, enable: bool) -> Result<()> {
        let bit = 1u16.checked_shl(index).ok_or(Error::Invalid)?;
        let (i, j) = self.locate(id)?;
        let mask = &mut self.groups[i].contexts[j].arrays.enabled;
        if enable {
            *mask |= bit;
        } else {
            *mask &= !bit;
        }
        Ok(())
    }

    pub fn vertex_format(&self, id: ContextId, index: u32) -> Option<Format> {
        let (i, j) = self.locate(id).ok()?;
        Some(
            self.groups[i].contexts[j]
                .arrays
                .attrs
                .get(index as usize)?
                .format,
        )
    }

    pub fn vertex_pointer(
        &mut self,
        id: ContextId,
        input: Input,
        bytes: u32,
        fail: bool,
        copy: impl FnOnce(&mut [u32]),
    ) -> Result<Pointer<'_>> {
        let element = input.format.element()?;
        let (i, j) = self.locate(id)?;
        let ctx = &mut self.groups[i].contexts[j];
        let attr = ctx
            .arrays
            .attrs
            .get_mut(input.index as usize)
            .ok_or(Error::Invalid)?;
        let (source, pointer) = match input.mode {
            META if bytes == 0 && input.offset == 0 => (Source::Missing, Pointer::Missing),
            VBO if bytes == 0 => {
                let buffer = ctx.buffers[0].ok_or(Error::Invalid)?;
                (
                    Source::Buffer(buffer, input.offset),
                    Pointer::Buffer(buffer.0.get()),
                )
            }
            DATA if (1..=4 * VECTOR).contains(&bytes)
                && input.offset == 0
                && !matches!(attr.source, Source::Buffer(..)) =>
            {
                let words = (bytes as usize).div_ceil(4);
                let extra = words.saturating_sub(attr.words.len());
                if fail || reserve(&mut attr.words, extra, 8).is_err() {
                    attr.source = Source::Failed;
                    return Err(Error::NoMemory);
                }
                attr.words.resize(words, 0);
                copy(&mut attr.words);
                (Source::Client(bytes), Pointer::Client(&attr.words))
            }
            _ => return Err(Error::Invalid),
        };
        attr.format = input.format;
        attr.element = element;
        attr.source = source;
        Ok(pointer)
    }

    pub fn draw_arrays(&self, id: ContextId, first: u32, count: u32) -> Draw {
        if first > VECTOR || count > VECTOR {
            return Draw::Invalid;
        }
        let Ok((i, j)) = self.locate(id) else {
            return Draw::Invalid;
        };
        let group = &self.groups[i];
        group.contexts[j]
            .arrays
            .check(&group.buffers, first + count, Draw::Direct)
    }

    pub fn draw_elements(
        &self,
        id: ContextId,
        args: Elements,
        bytes: u32,
        read: impl Fn(usize) -> u8,
    ) -> Draw {
        if args.count > VECTOR {
            return Draw::Invalid;
        }
        let width = match args.kind {
            0x1401 => 1,
            0x1403 => 2,
            _ => return Draw::Invalid,
        };
        let Ok((i, j)) = self.locate(id) else {
            return Draw::Invalid;
        };
        let group = &self.groups[i];
        let ctx = &group.contexts[j];
        let (n, draw) = if ctx.buffers[1].is_some() {
            if bytes != 0 {
                return Draw::Invalid;
            }
            (
                self.vertices(id, args.offset as usize, args.count as usize, width),
                Draw::IndexedBuffer,
            )
        } else {
            if bytes as usize != args.count as usize * width || args.offset != 0 {
                return Draw::Invalid;
            }
            if args.count == 0 {
                return Draw::Direct;
            }
            (required(bytes as usize, width, read), Draw::Direct)
        };
        let Some(n) = n else { return Draw::Invalid };
        if args.expected != 0 && args.expected != n {
            return Draw::Invalid;
        }
        ctx.arrays.check(&group.buffers, n, draw)
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct Elements {
    pub count: u32,
    pub kind: u32,
    pub offset: u32,
    pub expected: u32,
}
