// SPDX-License-Identifier: GPL-2.0-or-later
//! Application names are re-usable. Bindings hold the particular Mesa instance,
//! including after deletion in another context. Only names cross the wire.
#![forbid(unsafe_code)]

#[path = "buffers.rs"]
mod buffers;
#[path = "display.rs"]
pub mod display;
#[path = "images.rs"]
pub mod images;
#[path = "pbuffers.rs"]
pub mod pbuffers;
#[path = "pixels.rs"]
pub mod pixels;
#[path = "vertices.rs"]
pub mod vertices;

use alloc::vec::Vec;
use core::num::NonZeroU32;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Kind {
    Texture,
    Renderbuffer,
    Framebuffer,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Error {
    Invalid,
    NoMemory,
}

type Result<T> = core::result::Result<T, Error>;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct ContextId(pub u32);

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Name(NonZeroU32);

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Real(NonZeroU32);

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum State {
    Reserved, // glGen* does not create an object until the first bind.
    Created(Real),
    Deleted(Real),
}

impl State {
    fn real(self) -> Option<Real> {
        match self {
            Self::Created(r) | Self::Deleted(r) => Some(r),
            Self::Reserved => None,
        }
    }
}

struct Entry<T> {
    name: Name,
    state: State,
    data: T,
}

#[derive(Default)]
struct Table<T> {
    entries: Vec<Entry<T>>,
    last_name: u32,
    has_deleted: bool,
}

// The appgl probe exercises both real allocation failures and failures before
// allocation. No mutation of a binding or published name may precede reserve.
fn reserve<T>(items: &mut Vec<T>, extra: usize, min: usize) -> Result<()> {
    let needed = items.len().checked_add(extra).ok_or(Error::NoMemory)?;
    if needed > u32::MAX as usize {
        return Err(Error::NoMemory);
    }
    if needed > items.capacity() {
        let size = needed
            .checked_next_power_of_two()
            .ok_or(Error::NoMemory)?
            .max(min);
        items
            .try_reserve_exact(size - items.len())
            .map_err(|_| Error::NoMemory)?;
    }
    Ok(())
}

fn trim<T>(items: &mut Vec<T>) {
    if items.is_empty() {
        *items = Vec::new();
    } else if items.capacity() > 16 && items.len() <= items.capacity() / 4 {
        // Shrinking is optional. A failed optimization must not turn a delete
        // into an infallible allocation (or invalidate any existing entries).
        let mut smaller = Vec::new();
        if smaller.try_reserve_exact(items.capacity() / 2).is_ok() {
            smaller.append(items);
            *items = smaller;
        }
    }
}

impl<T: Default> Table<T> {
    fn index(&self, name: Name) -> Option<usize> {
        // Sequential glGen names often still occupy their original slot.
        // Explicit names, compaction and retained objects can break that
        // relationship, so check both identity and visibility on every hit.
        let live = |e: &Entry<T>| e.name == name && !matches!(e.state, State::Deleted(_));
        let slot = name.0.get() as usize - 1;
        if self.entries.get(slot).is_some_and(live) {
            return Some(slot);
        }
        self.entries.iter().position(live)
    }

    fn lookup(&self, name: Name) -> Option<&Entry<T>> {
        self.index(name).map(|i| &self.entries[i])
    }

    fn visible(&self, real: Real) -> u32 {
        self.entries
            .iter()
            .find(|e| e.state.real() == Some(real))
            .map_or(0, |e| e.name.0.get())
    }

    fn generate(&mut self, count: usize, mut emit: impl FnMut(usize, u32)) -> Result<()> {
        reserve(&mut self.entries, count, 16)?;
        let existing = self.entries.len();
        // Normally the full batch is above the last generated name. Check
        // for explicit names in that interval once, even for a 64K batch.
        let clear = self.last_name.checked_add(count as u32).is_some_and(|end| {
            !self.entries.iter().any(|e| {
                let n = e.name.0.get();
                self.last_name < n && n <= end
            })
        });
        for i in 0..count {
            // This batch cannot wrap the whole nonzero namespace. Only
            // earlier batches or explicitly bound names can collide.
            let name = loop {
                self.last_name = self.last_name.wrapping_add(1).max(1);
                let n = Name(NonZeroU32::new(self.last_name).unwrap());
                if clear
                    || !self.entries[..existing]
                        .iter()
                        .any(|e| e.name == n && !matches!(e.state, State::Deleted(_)))
                {
                    break n;
                }
            };
            self.entries.push(Entry {
                name,
                state: State::Reserved,
                data: T::default(),
            });
            emit(i, name.0.get());
        }
        Ok(())
    }

    fn bind(&mut self, name: Name, counter: &mut Counter, data: T, fail: bool) -> Result<Real> {
        let index = self.index(name);
        if let Some(i) = index {
            if let State::Created(real) = self.entries[i].state {
                return Ok(real);
            }
        } else {
            if fail {
                return Err(Error::NoMemory);
            }
            reserve(&mut self.entries, 1, 16)?;
        }
        let real = counter.next(&self.entries)?;
        let entry = Entry {
            name,
            state: State::Created(real),
            data,
        };
        match index {
            Some(i) => self.entries[i] = entry,
            None => self.entries.push(entry),
        }
        Ok(real)
    }

    fn delete(&mut self, name: Name, keep: bool) -> Option<Real> {
        let i = self.index(name)?;
        let real = self.entries[i].state.real();
        if let (true, Some(r)) = (keep, real) {
            self.entries[i].state = State::Deleted(r);
            self.has_deleted = true;
        } else {
            self.entries.swap_remove(i);
            trim(&mut self.entries);
        }
        real
    }

    fn collect(&mut self, retained: impl Fn(Real) -> bool) {
        if !self.has_deleted {
            return;
        }
        let before = self.entries.len();
        self.has_deleted = false;
        self.entries.retain(|e| match e.state {
            State::Deleted(r) => {
                let keep = retained(r);
                self.has_deleted |= keep;
                keep
            }
            _ => true,
        });
        if self.entries.len() != before {
            trim(&mut self.entries);
        }
    }

    fn stats(&self, bound: usize, slots: usize) -> [u32; 6] {
        let live = self
            .entries
            .iter()
            .filter(|e| !matches!(e.state, State::Deleted(_)))
            .count();
        let cap = self.entries.capacity();
        [
            live as u32,
            self.entries.len() as u32,
            cap as u32,
            (cap * size_of::<Entry<T>>()) as u32,
            bound as u32,
            slots as u32,
        ]
    }
}

// Private Mesa ranges do not intersect the worker's internal 0x7f... names.
// On wrap, skip even the deleted instances that still have bindings.
struct Counter {
    base: u32,
    last: u32,
    wrapped: bool,
}

impl Counter {
    fn next<T>(&mut self, entries: &[Entry<T>]) -> Result<Real> {
        for _ in 0..=entries.len() {
            // Only this counter allocates IDs in its private range.
            // After the first wrap every subsequent ID may still be held.
            self.wrapped |= self.last == 0x0fff_ffff;
            self.last = ((self.last + 1) & 0x0fff_ffff).max(1);
            let r = Real(NonZeroU32::new(self.base | self.last).unwrap());
            if !self.wrapped || !entries.iter().any(|e| e.state.real() == Some(r)) {
                return Ok(r);
            }
        }
        Err(Error::NoMemory)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Attachment {
    Texture(Real),
    Renderbuffer(Real),
}

type Attachments = [Option<Attachment>; 3];

struct Unit {
    unit: u32,
    target: u32,
    texture: Real,
}

struct Context {
    id: ContextId,
    binding: display::Binding,
    units: Vec<Unit>,
    buffers: buffers::Bindings,
    arrays: vertices::Arrays,
    pixels: pixels::PixelStore,
    renderbuffer: Option<Real>,
    framebuffers: Table<Attachments>,
    current: Option<Name>,
    targets: Vec<pbuffers::Framebuffer>,
}

impl Context {
    fn bound_fbo(&self) -> Option<(u32, u32)> {
        let n = self.current?;
        Some((
            n.0.get(),
            self.framebuffers.lookup(n)?.state.real()?.0.get(),
        ))
    }

    fn holds(&self, object: Attachment) -> bool {
        let bound = match object {
            Attachment::Texture(r) => self.units.iter().any(|u| u.texture == r),
            Attachment::Renderbuffer(r) => self.renderbuffer == Some(r),
        };
        bound
            || self
                .framebuffers
                .entries
                .iter()
                .any(|fbo| fbo.data.contains(&Some(object)))
    }

    fn detach(&mut self, object: Attachment) {
        match object {
            Attachment::Texture(r) => {
                self.units.retain(|u| u.texture != r);
                trim(&mut self.units);
            }
            Attachment::Renderbuffer(r) if self.renderbuffer == Some(r) => self.renderbuffer = None,
            _ => (),
        }
        // Deletion detaches from the bound FBO only. Other FBOs (including
        // those of this very context) keep their old storage.
        if let Some(i) = self.current.and_then(|n| self.framebuffers.index(n)) {
            for slot in &mut self.framebuffers.entries[i].data {
                if *slot == Some(object) {
                    *slot = None;
                }
            }
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
struct GroupId(u32);

#[derive(Default)]
struct Group {
    id: GroupId,
    textures: Table<u32>,
    renderbuffers: Table<()>,
    contexts: Vec<Context>,
    buffers: buffers::Buffers,
    backings: Vec<pbuffers::Backing>,
}

impl Group {
    // The slots themselves are the authoritative references. No mirrored
    // retain/release counters and no pointers into growable storage.
    fn collect(&mut self) {
        let contexts = &self.contexts;
        self.textures
            .collect(|r| contexts.iter().any(|c| c.holds(Attachment::Texture(r))));
        self.renderbuffers.collect(|r| {
            contexts
                .iter()
                .any(|c| c.holds(Attachment::Renderbuffer(r)))
        });
    }
}

pub struct Store {
    groups: Vec<Group>,
    last_group: u32,
    display: display::Display,
    images: images::Images,
    surfaces: Vec<pbuffers::Surface>,
    private_names: pbuffers::Names,
    textures: Counter,
    renderbuffers: Counter,
    framebuffers: Counter,
}

impl Store {
    pub fn new() -> Self {
        Self {
            groups: Vec::new(),
            last_group: 0,
            display: display::Display::default(),
            images: images::Images::new(),
            surfaces: Vec::new(),
            private_names: pbuffers::Names::default(),
            textures: Counter {
                base: 0x2000_0000,
                last: 0,
                wrapped: false,
            },
            renderbuffers: Counter {
                base: 0x3000_0000,
                last: 0,
                wrapped: false,
            },
            framebuffers: Counter {
                base: 0x5000_0000,
                last: 0,
                wrapped: false,
            },
        }
    }

    fn locate(&self, id: ContextId) -> Result<(usize, usize)> {
        self.groups
            .iter()
            .enumerate()
            .find_map(|(i, g)| g.contexts.iter().position(|c| c.id == id).map(|j| (i, j)))
            .ok_or(Error::Invalid)
    }

    #[cfg(test)]
    pub fn open(&mut self, id: ContextId, share: ContextId) -> Result<u32> {
        self.open_in(id, share, self.free_context()?)
    }

    fn open_in(
        &mut self,
        id: ContextId,
        share: ContextId,
        binding: display::Binding,
    ) -> Result<u32> {
        if id.0 == 0 || self.locate(id).is_ok() {
            return Err(Error::Invalid);
        }
        let ctx = Context {
            id,
            binding,
            units: Vec::new(),
            buffers: Default::default(),
            arrays: Default::default(),
            pixels: Default::default(),
            renderbuffer: None,
            framebuffers: Table::default(),
            current: None,
            targets: Vec::new(),
        };
        if share.0 == 0 {
            // The group outlives its creator. Its ID is returned to ARM32,
            // so neither a Vec index nor the creator's slot is a safe key.
            let next = self.last_group.checked_add(1).ok_or(Error::NoMemory)?;
            let mut group = Group {
                id: GroupId(next),
                ..Group::default()
            };
            reserve(&mut group.contexts, 1, 1)?;
            reserve(&mut self.groups, 1, 1)?;
            group.contexts.push(ctx);
            self.groups.push(group);
            self.last_group = next;
            Ok(next)
        } else {
            let (i, _) = self.locate(share)?;
            let contexts = &mut self.groups[i].contexts;
            reserve(contexts, 1, 1)?;
            contexts.push(ctx);
            Ok(self.groups[i].id.0)
        }
    }

    fn remove_context(&mut self, i: usize, j: usize, release: impl FnMut(u32)) {
        let g = &mut self.groups[i];
        g.contexts.swap_remove(j);
        g.reap(release);
        if g.contexts.is_empty() {
            self.groups.swap_remove(i);
        } else {
            g.collect();
        }
    }

    pub fn generate(
        &mut self,
        id: ContextId,
        kind: Kind,
        count: usize,
        emit: impl FnMut(usize, u32),
    ) -> Result<()> {
        let (i, j) = self.locate(id)?;
        let g = &mut self.groups[i];
        match kind {
            Kind::Texture => g.textures.generate(count, emit),
            Kind::Renderbuffer => g.renderbuffers.generate(count, emit),
            Kind::Framebuffer => g.contexts[j].framebuffers.generate(count, emit),
        }
    }

    pub fn bind(
        &mut self,
        id: ContextId,
        kind: Kind,
        name: u32,
        target: u32,
        unit: u32,
        failure: Failure,
    ) -> Result<u32> {
        let (i, j) = self.locate(id)?;
        let g = &mut self.groups[i];
        let c = &mut g.contexts[j];
        let name = NonZeroU32::new(name).map(Name);
        let real = match kind {
            Kind::Texture => {
                let pos = c
                    .units
                    .iter()
                    .position(|u| u.unit == unit && u.target == target);
                if let Some(n) = name {
                    let existing = g.textures.lookup(n);
                    if let Some(entry) = existing
                        && entry.data != 0
                        && entry.data != target
                    {
                        return Err(Error::Invalid);
                    }
                    // Keep the old slots (including capacity) until both
                    // allocations succeed. A failed bind cannot create an
                    // object, or consume the next slot expansion.
                    let mut grown = Vec::new();
                    if pos.is_none() && c.units.len() == c.units.capacity() {
                        if failure.slot {
                            return Err(Error::NoMemory);
                        }
                        reserve(&mut grown, c.units.len() + 1, 8)?;
                    }
                    let texture = match existing.and_then(|entry| entry.state.real()) {
                        Some(real) => real,
                        None => g
                            .textures
                            .bind(n, &mut self.textures, target, failure.object)?,
                    };
                    if grown.capacity() > 0 {
                        grown.append(&mut c.units);
                        c.units = grown;
                    }
                    match pos {
                        Some(k) => c.units[k].texture = texture,
                        None => c.units.push(Unit {
                            unit,
                            target,
                            texture,
                        }),
                    }
                    Some(texture)
                } else {
                    if let Some(k) = pos {
                        c.units.swap_remove(k);
                        trim(&mut c.units);
                    }
                    None
                }
            }
            Kind::Renderbuffer => {
                c.renderbuffer = match name {
                    Some(n) => Some(g.renderbuffers.bind(
                        n,
                        &mut self.renderbuffers,
                        (),
                        failure.object,
                    )?),
                    None => None,
                };
                c.renderbuffer
            }
            Kind::Framebuffer => {
                let r = match name {
                    Some(n) => Some(c.framebuffers.bind(
                        n,
                        &mut self.framebuffers,
                        [None; 3],
                        failure.object,
                    )?),
                    None => None,
                };
                c.current = name;
                r
            }
        };
        g.collect();
        Ok(real.map_or(0, |r| r.0.get()))
    }

    pub fn delete(&mut self, id: ContextId, kind: Kind, name: u32) -> Option<u32> {
        let name = Name(NonZeroU32::new(name)?);
        let (i, j) = self.locate(id).ok()?;
        let g = &mut self.groups[i];
        let c = &mut g.contexts[j];
        let real = match kind {
            Kind::Texture => {
                let r = g.textures.delete(name, true)?;
                c.detach(Attachment::Texture(r));
                r
            }
            Kind::Renderbuffer => {
                let r = g.renderbuffers.delete(name, true)?;
                c.detach(Attachment::Renderbuffer(r));
                r
            }
            Kind::Framebuffer => {
                let r = c.framebuffers.delete(name, false)?;
                if c.current == Some(name) {
                    c.current = None;
                }
                r
            }
        };
        g.collect();
        Some(real.0.get())
    }

    pub fn current(&self, id: ContextId) -> Option<(u32, u32)> {
        let (i, j) = self.locate(id).ok()?;
        self.groups[i].contexts[j].bound_fbo()
    }

    pub fn real(&self, id: ContextId, kind: Kind, name: u32) -> Option<u32> {
        let name = Name(NonZeroU32::new(name)?);
        let (i, j) = self.locate(id).ok()?;
        let g = &self.groups[i];
        let state = match kind {
            Kind::Texture => g.textures.lookup(name)?.state,
            Kind::Renderbuffer => g.renderbuffers.lookup(name)?.state,
            Kind::Framebuffer => g.contexts[j].framebuffers.lookup(name)?.state,
        };
        Some(state.real()?.0.get())
    }

    pub fn visible(&self, id: ContextId, kind: Kind, real: u32) -> Option<u32> {
        let real = Real(NonZeroU32::new(real)?);
        let (i, j) = self.locate(id).ok()?;
        let g = &self.groups[i];
        Some(match kind {
            Kind::Texture => g.textures.visible(real),
            Kind::Renderbuffer => g.renderbuffers.visible(real),
            Kind::Framebuffer => g.contexts[j].framebuffers.visible(real),
        })
    }

    // Return the translated Mesa name even for invalid attachment parameters.
    // Mesa reports the GL error. Only valid GLES2 operations update our slots.
    pub fn attach(
        &mut self,
        id: ContextId,
        kind: Kind,
        name: u32,
        slot: u32,
        target: u32,
        level: i32,
    ) -> Result<u32> {
        let (i, j) = self.locate(id)?;
        let g = &mut self.groups[i];
        let c = &mut g.contexts[j];
        let index = c
            .current
            .and_then(|n| c.framebuffers.index(n))
            .ok_or(Error::Invalid)?;
        let (value, real, matches) = match NonZeroU32::new(name).map(Name) {
            None => (None, 0, true),
            Some(n) => match kind {
                Kind::Texture => {
                    let item = g.textures.lookup(n).ok_or(Error::Invalid)?;
                    let r = item.state.real().ok_or(Error::Invalid)?;
                    let target_ok = match item.data {
                        0x0de1 => target == 0x0de1,                    // GL_TEXTURE_2D
                        0x8513 => (0x8515..=0x851a).contains(&target), // cube face
                        _ => false,
                    };
                    (
                        Some(Attachment::Texture(r)),
                        r.0.get(),
                        level == 0 && target_ok,
                    )
                }
                Kind::Renderbuffer => {
                    let r = g
                        .renderbuffers
                        .lookup(n)
                        .and_then(|e| e.state.real())
                        .ok_or(Error::Invalid)?;
                    (
                        Some(Attachment::Renderbuffer(r)),
                        r.0.get(),
                        target == 0x8d41,
                    )
                }
                Kind::Framebuffer => return Err(Error::Invalid),
            },
        };
        if matches && let Some(dest) = c.framebuffers.entries[index].data.get_mut(slot as usize) {
            *dest = value;
            g.collect();
        }
        Ok(real)
    }

    pub fn stats(&self, id: ContextId, kind: Kind) -> Result<[u32; 6]> {
        let (i, j) = self.locate(id)?;
        let g = &self.groups[i];
        let c = &g.contexts[j];
        Ok(match kind {
            Kind::Texture => g.textures.stats(c.units.len(), c.units.capacity()),
            Kind::Renderbuffer => g.renderbuffers.stats(c.renderbuffer.is_some() as usize, 1),
            Kind::Framebuffer => c.framebuffers.stats(c.current.is_some() as usize, 1),
        })
    }
}

#[derive(Default, Clone, Copy)]
pub struct Failure {
    pub object: bool,
    pub slot: bool,
}

#[cfg(test)]
mod limits {
    use super::*;

    #[test]
    fn every_private_name_after_wrap_checks_for_older_bindings() {
        let mut t = Table::<()>::default();
        let mut counter = Counter {
            base: 0x2000_0000,
            last: 0,
            wrapped: false,
        };
        let name = |n| Name(NonZeroU32::new(n).unwrap());
        let bind = |t: &mut Table<()>, c: &mut Counter, n| t.bind(name(n), c, (), false).unwrap();
        bind(&mut t, &mut counter, 1);
        let old = bind(&mut t, &mut counter, 2);
        t.delete(name(1), false);
        t.delete(name(2), true);
        counter.last = 0x0fff_ffff;
        bind(&mut t, &mut counter, 1);
        let new = bind(&mut t, &mut counter, 2);
        assert_ne!(new, old);
        assert_eq!(t.lookup(name(2)).unwrap().state.real(), Some(new));
        t.collect(|_| false);
        assert_eq!(t.lookup(name(2)).unwrap().state.real(), Some(new));
    }

    #[test]
    fn wrapping_names_skip_zero_and_retained_instances() {
        let mut t = Table::<()>::default();
        let mut counter = Counter {
            base: 0x2000_0000,
            last: 0,
            wrapped: false,
        };
        let one = Name(NonZeroU32::new(1).unwrap());
        let first = t.bind(one, &mut counter, (), false).unwrap();
        t.delete(one, true);
        counter.last = 0x0fff_ffff;
        assert_ne!(t.bind(one, &mut counter, (), false).unwrap(), first);
        t.last_name = u32::MAX - 1;
        let mut batch = [0; 3];
        t.generate(3, |i, n| batch[i] = n).unwrap();
        assert_eq!(batch, [u32::MAX, 2, 3]);
        assert_eq!(
            t.generate(usize::MAX, |_, _| panic!()),
            Err(Error::NoMemory)
        );
        assert_eq!(t.entries.len(), 5);
    }
}
