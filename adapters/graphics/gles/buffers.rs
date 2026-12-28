// SPDX-License-Identifier: GPL-2.0-or-later
//! VBO / EBO storage belongs to a share group. Mesa owns the names returned
//! by glGenBuffers. These stay unique until the last binding is released.
#![forbid(unsafe_code)]

use super::{Context, ContextId, Error, Group, Name, Real, Result, Store, reserve, trim, vertices};
use alloc::vec::Vec;
use core::num::NonZeroU32;

const VERTEX: usize = vertices::ATTRS;
const INDEX: usize = 17;
pub(super) type Bindings = [Option<Real>; 2];

impl Context {
    fn binding(&self, slot: usize) -> Option<Real> {
        match slot {
            VERTEX | INDEX => self.buffers[slot - VERTEX],
            _ => self.arrays.buffer(slot),
        }
    }
}

struct Buffer {
    original: Name,
    named: bool,
    real: Real,
    bytes: Vec<u8>,
}

#[derive(Default)]
pub(super) struct Buffers {
    last_name: u32,
    entries: Vec<Buffer>,
    has_deleted: bool,
}

impl Buffers {
    pub(super) fn storage(&self, real: Real) -> Option<&[u8]> {
        self.entries
            .iter()
            .find(|b| b.real == real)
            .map(|b| b.bytes.as_slice())
    }

    fn live(&self, name: Name) -> Option<Real> {
        // First bind order need not match generation order.
        let live = |b: &Buffer| b.named && b.original == name;
        if let Some(b) = self
            .entries
            .get(name.0.get() as usize - 1)
            .filter(|b| live(b))
        {
            return Some(b.real);
        }
        self.entries.iter().find(|b| live(b)).map(|b| b.real)
    }
}

impl Group {
    // Only the C worker calls glDeleteBuffers, with the right context active.
    // It must not re-enter the Rust store during a release.
    pub(super) fn reap(&mut self, mut release: impl FnMut(u32)) {
        // Binds and pointer updates can release a deleted buffer. Named
        // storage is only eligible when the last context closes.
        if !self.buffers.has_deleted && !self.contexts.is_empty() {
            return;
        }
        self.buffers.has_deleted = false;
        let entries = &mut self.buffers.entries;
        let before = entries.len();
        entries.retain(|b| {
            if !self.contexts.is_empty()
                && (b.named
                    || self
                        .contexts
                        .iter()
                        .any(|c| c.buffers.contains(&Some(b.real)) || c.arrays.holds(b.real)))
            {
                self.buffers.has_deleted |= !b.named;
                return true;
            }
            release(b.real.0.get());
            false
        });
        if before != entries.len() {
            trim(entries);
        }
    }
}

impl Store {
    pub fn generate_buffers(
        &mut self,
        id: ContextId,
        count: usize,
        mut emit: impl FnMut(usize, u32),
    ) -> Result<()> {
        let (i, _) = self.locate(id)?;
        let table = &mut self.groups[i].buffers;
        for k in 0..count {
            loop {
                table.last_name = table.last_name.wrapping_add(1).max(1);
                let name = Name(NonZeroU32::new(table.last_name).unwrap());
                if table.live(name).is_none() {
                    emit(k, table.last_name);
                    break;
                }
            }
        }
        Ok(())
    }

    pub fn buffer_real(&self, id: ContextId, name: u32) -> Option<u32> {
        let (i, _) = self.locate(id).ok()?;
        Some(
            self.groups[i]
                .buffers
                .live(Name(NonZeroU32::new(name)?))?
                .0
                .get(),
        )
    }

    pub fn bound(&self, id: ContextId, slot: usize) -> Option<u32> {
        let (i, j) = self.locate(id).ok()?;
        Some(self.groups[i].contexts[j].binding(slot)?.0.get())
    }

    pub fn bound_name(&self, id: ContextId, slot: usize) -> Option<u32> {
        let (i, j) = self.locate(id).ok()?;
        let g = &self.groups[i];
        let real = g.contexts[j].binding(slot)?;
        Some(
            g.buffers
                .entries
                .iter()
                .find(|b| b.real == real)?
                .original
                .0
                .get(),
        )
    }

    pub fn bind_buffer(&mut self, id: ContextId, slot: usize, name: u32, real: u32) -> Result<()> {
        let (i, j) = self.locate(id)?;
        let g = &mut self.groups[i];
        // Attribute references are captured only by vertex_pointer.
        let index = slot.checked_sub(VERTEX).ok_or(Error::Invalid)?;
        let dst = g.contexts[j].buffers.get_mut(index).ok_or(Error::Invalid)?;
        match (
            NonZeroU32::new(name).map(Name),
            NonZeroU32::new(real).map(Real),
        ) {
            (None, None) => *dst = None,
            (Some(name), Some(real)) => {
                if let Some(existing) = g.buffers.live(name) {
                    if real != existing {
                        return Err(Error::Invalid);
                    }
                } else {
                    let entries = &mut g.buffers.entries;
                    if entries.iter().any(|b| b.real == real) {
                        return Err(Error::Invalid);
                    }
                    reserve(entries, 1, 4)?;
                    entries.push(Buffer {
                        original: name,
                        named: true,
                        real,
                        bytes: Vec::new(),
                    });
                }
                *dst = Some(real);
            }
            _ => return Err(Error::Invalid),
        }
        Ok(())
    }

    // Return exactly those attribute and buffer slots that C must unbind.
    pub fn delete_buffer(&mut self, id: ContextId, name: u32) -> Option<u32> {
        let (i, j) = self.locate(id).ok()?;
        let g = &mut self.groups[i];
        let name = Name(NonZeroU32::new(name)?);
        let b = g
            .buffers
            .entries
            .iter_mut()
            .find(|b| b.named && b.original == name)?;
        b.named = false;
        g.buffers.has_deleted = true;
        let ctx = &mut g.contexts[j];
        let mut mask = ctx.arrays.detach(b.real);
        for (k, slot) in ctx.buffers.iter_mut().enumerate() {
            if *slot == Some(b.real) {
                *slot = None;
                mask |= 1 << (VERTEX + k);
            }
        }
        Some(mask)
    }

    pub fn reap_buffers(&mut self, id: ContextId, release: impl FnMut(u32)) -> Result<()> {
        let (i, _) = self.locate(id)?;
        self.groups[i].reap(release);
        Ok(())
    }

    fn storage_mut(&mut self, id: ContextId, slot: usize) -> Result<&mut Vec<u8>> {
        let (i, j) = self.locate(id)?;
        let g = &mut self.groups[i];
        let real = g.contexts[j]
            .buffers
            .get(slot.checked_sub(VERTEX).ok_or(Error::Invalid)?)
            .copied()
            .flatten()
            .ok_or(Error::Invalid)?;
        g.buffers
            .entries
            .iter_mut()
            .find(|b| b.real == real)
            .map(|b| &mut b.bytes)
            .ok_or(Error::Invalid)
    }

    // An unsuccessful upload must leave both the length and the old shadow intact.
    pub fn upload(
        &mut self,
        id: ContextId,
        slot: usize,
        size: usize,
        fill: impl FnOnce(&mut [u8]),
        submit: impl FnOnce() -> u32,
    ) -> Result<u32> {
        let dest = self.storage_mut(id, slot)?;
        let mut next = Vec::new();
        next.try_reserve_exact(size).map_err(|_| Error::NoMemory)?;
        next.resize(size, 0);
        fill(&mut next);
        let error = submit();
        if error == 0 {
            *dest = next;
        }
        Ok(error)
    }

    pub fn patch(
        &mut self,
        id: ContextId,
        slot: usize,
        offset: usize,
        size: usize,
        fill: impl FnOnce(&mut [u8]),
    ) -> Result<()> {
        let bytes = self.storage_mut(id, slot)?;
        let end = offset.checked_add(size).ok_or(Error::Invalid)?;
        fill(bytes.get_mut(offset..end).ok_or(Error::Invalid)?);
        Ok(())
    }

    // Decode a little-endian stream without assuming a 16-bit-aligned offset.
    pub fn vertices(
        &self,
        id: ContextId,
        offset: usize,
        count: usize,
        width: usize,
    ) -> Option<u32> {
        if !matches!(width, 1 | 2) {
            return None;
        }
        let (i, j) = self.locate(id).ok()?;
        let g = &self.groups[i];
        let real = g.contexts[j].binding(INDEX)?;
        let bytes = g.buffers.storage(real)?;
        let end = offset.checked_add(count.checked_mul(width)?)?;
        let indices = bytes.get(offset..end)?;
        vertices::required(indices.len(), width, |k| indices[k])
    }

    pub fn buffer_stats(&self) -> [u32; 3] {
        let mut count = 0u32;
        let mut size = 0u32;
        for b in self.groups.iter().flat_map(|g| &g.buffers.entries) {
            count = count.saturating_add(1);
            size = size.saturating_add(b.bytes.len() as u32);
        }
        [count, size, count]
    }
}
