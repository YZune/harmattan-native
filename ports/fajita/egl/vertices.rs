// SPDX-License-Identifier: GPL-2.0-or-later
//! An attribute captures the current VBO at pointer definition time.
//! For a client array, only the draw reads the application's memory.
#![forbid(unsafe_code)]

use super::buffers::{Client, Id};
use super::draw::VECTOR;

pub const ATTRS: usize = 16;
const DATA: u32 = 0;
const VBO: u32 = 1;
const META: u32 = 2;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Format {
    pub size: u32,
    pub kind: u32,
    pub normalized: u32,
    pub stride: u32,
}

impl Format {
    fn width(self) -> Option<u32> {
        if !(1..=4).contains(&self.size) || self.stride > VECTOR || self.normalized > 255 {
            return None;
        }
        let component = match self.kind {
            0x1400 | 0x1401 => 1,
            0x1402 | 0x1403 => 2,
            0x1406 | 0x140c => 4,
            _ => return None,
        };
        Some(component * self.size)
    }

    fn bytes(self, required: u32) -> Option<u32> {
        let width = self.width()?;
        let stride = if self.stride == 0 { width } else { self.stride };
        let end = (required.checked_sub(1)?)
            .checked_mul(stride)?
            .checked_add(width)?;
        (end <= VECTOR * 4).then_some(end)
    }
}

#[derive(Clone, Copy, Default)]
enum Source {
    #[default]
    Missing,
    Client,
    Buffer(Id),
}

#[derive(Clone, Copy, Default)]
struct Attribute {
    source: Source,
    format: Format,
    pointer: *const u8,
}

#[repr(C)]
#[derive(Debug)]
pub struct Packet {
    pub args: [u32; 7],
    pub bytes: u32,
    pub data: *const u8,
}

impl Attribute {
    fn packet(&self, index: u32, mode: u32, bytes: u32) -> Packet {
        let Format {
            size,
            kind,
            normalized,
            stride,
        } = self.format;
        let offset = if mode == VBO {
            self.pointer.addr() as u32
        } else {
            0
        };
        Packet {
            args: [index, size, kind, normalized, stride, mode, offset],
            bytes,
            data: if mode == DATA {
                self.pointer
            } else {
                core::ptr::null()
            },
        }
    }
}

#[derive(Default)]
pub struct Arrays {
    enabled: u16,
    attributes: [Attribute; ATTRS],
}

impl Arrays {
    pub fn enable(&mut self, index: u32, enabled: bool) -> Option<()> {
        let bit = 1u16.checked_shl(index)?;
        if enabled {
            self.enabled |= bit;
        } else {
            self.enabled &= !bit;
        }
        Some(())
    }

    pub fn pointer(&self, index: u32) -> Option<*const u8> {
        Some(self.attributes.get(index as usize)?.pointer)
    }

    pub fn holds(&self, id: Id) -> bool {
        self.attributes
            .iter()
            .any(|a| matches!(a.source, Source::Buffer(b) if b == id))
    }

    pub fn detach(&mut self, id: Id) {
        for a in &mut self.attributes {
            if matches!(a.source, Source::Buffer(b) if b == id) {
                // The saved offset is still queryable. Never reinterpret it
                // as an application address when its VBO disappears.
                a.source = Source::Missing;
            }
        }
    }

    pub fn upload(&self, required: u32, mut emit: impl FnMut(Packet)) -> Option<()> {
        let mut active = self.enabled;
        while active != 0 {
            let i = active.trailing_zeros();
            active &= active - 1;
            let a = &self.attributes[i as usize];
            match a.source {
                Source::Buffer(_) => continue, // checked independently by the worker
                Source::Client if !a.pointer.is_null() => {
                    emit(a.packet(i, DATA, a.format.bytes(required)?));
                }
                _ => return None,
            }
        }
        Some(())
    }
}

impl Client {
    pub fn define(
        &mut self,
        token: u32,
        index: u32,
        format: Format,
        pointer: *const u8,
    ) -> Option<Packet> {
        format.width()?;
        let c = self.context_mut(token)?;
        let a = c.arrays.attributes.get_mut(index as usize)?;
        let old = a.source;
        a.source = c.vertex.map_or(Source::Client, Source::Buffer);
        a.format = format;
        a.pointer = pointer;
        let meta = a.packet(index, if c.vertex.is_some() { VBO } else { META }, 0);
        if let Source::Buffer(id) = old {
            self.release(id);
        }
        Some(meta)
    }
}
