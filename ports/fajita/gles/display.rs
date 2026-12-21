// SPDX-License-Identifier: GPL-2.0-or-later
//! Logical EGL display of one renderer. A token names a lifetime, never a
//! position in a Vec or a reusable native slot. Only the driver sees slots.
#![forbid(unsafe_code)]

use super::pbuffers::{self, Error, Result, SurfaceId};
use super::{Context, ContextId, Store};

#[derive(Default)]
pub(super) struct Display {
    contexts_issued: u32,
    surfaces_issued: u32,
    selected: Option<ContextId>,
}

// The C tables each contain 32 entries. Zero selects no context, or the
// worker's shared drawable for an offscreen target.
fn vacant(slots: impl Iterator<Item = u32>) -> Result<u32> {
    let used = slots
        .filter(|s| *s != 0)
        .fold(0u32, |mask, slot| mask | (1 << (slot - 1)));
    if used == u32::MAX {
        return Err(Error::Allocation);
    }
    Ok(used.trailing_ones() + 1)
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Native {
    pub context: u32,
    pub slot: u32,
    pub draw: u32,
    pub read: u32,
}

#[derive(Clone, Copy, Debug, Default)]
pub(super) struct Endpoint {
    pub id: SurfaceId,
    pub window: u32,
    pub fbo: u32,
}

#[derive(Clone, Copy, Debug, Default)]
pub(super) struct Binding {
    slot: u32,
    pub draw: Endpoint,
    pub read: Endpoint,
}

impl Binding {
    pub(super) fn native(self, id: ContextId) -> Native {
        Native {
            context: id.0,
            slot: self.slot,
            draw: self.draw.window,
            read: self.read.window,
        }
    }

    fn detach(&mut self) {
        self.draw = Endpoint::default();
        self.read = Endpoint::default();
    }

    fn uses(self, surface: SurfaceId) -> bool {
        self.draw.id == surface || self.read.id == surface
    }
}

impl Context {
    pub(super) fn native(&self) -> Native {
        self.binding.native(self.id)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Activation {
    Batch,
    Explicit,
    Close,
    Restore,
}

/// All calls are synchronous. Activation changes Mesa state only. finish
/// binds the draw FBO and initializes the first viewport after both targets
/// have been prepared. On error it must leave viewport and scissor untouched.
pub trait Driver {
    fn transfers(&self) -> &impl pbuffers::Driver;
    fn create_context(&self, context: Native, share_slot: u32) -> Result<()>;
    fn destroy_context(&self, slot: u32);
    fn create_window(&self, slot: u32) -> Result<()>;
    fn destroy_window(&self, slot: u32);
    fn activate(&self, binding: Native, mode: Activation) -> Result<()>;
    fn finish(&self, fbo: u32, width: u32, height: u32) -> Result<()>;
    fn release_buffer(&self, buffer: u32);
}

impl Store {
    fn contexts(&self) -> impl Iterator<Item = &Context> {
        self.groups.iter().flat_map(|g| &g.contexts)
    }

    pub(super) fn free_context(&self) -> super::Result<Binding> {
        let slot =
            vacant(self.contexts().map(|c| c.binding.slot)).map_err(|_| super::Error::NoMemory)?;
        Ok(Binding {
            slot,
            ..Binding::default()
        })
    }

    fn context(&self, id: ContextId) -> Result<&Context> {
        self.contexts()
            .find(|c| c.id == id)
            .ok_or(Error::BadContext)
    }

    pub fn native(&self, id: ContextId) -> Result<Native> {
        Ok(self.context(id)?.native())
    }

    pub fn create_context(
        &mut self,
        share: ContextId,
        driver: &impl Driver,
    ) -> Result<(ContextId, u32)> {
        let sibling = if share.0 == 0 {
            0
        } else {
            self.context(share)?.binding.slot
        };
        let binding = self.free_context().map_err(|_| Error::Allocation)?;
        let id = ContextId(
            self.display
                .contexts_issued
                .checked_add(1)
                .ok_or(Error::Allocation)?,
        );
        driver.create_context(binding.native(id), sibling)?;
        let group = self.open_in(id, share, binding).map_err(|_| {
            driver.destroy_context(binding.slot);
            Error::Allocation
        })?;
        self.display.contexts_issued = id.0;
        Ok((id, group))
    }

    pub fn create_surface(
        &mut self,
        width: u32,
        height: u32,
        window: bool,
        driver: &impl Driver,
    ) -> Result<SurfaceId> {
        let id = SurfaceId(
            self.display
                .surfaces_issued
                .checked_add(1)
                .ok_or(Error::Allocation)?,
        );
        if window {
            if (width, height) != (854, 480) {
                return Err(Error::Allocation);
            }
            let slot = vacant(self.surfaces.iter().map(|s| s.window()))?;
            self.create_window(id, slot, driver)?;
        } else {
            self.create_pbuffer(id, width, height)?;
        }
        self.display.surfaces_issued = id.0;
        Ok(id)
    }

    fn selected_native(&self) -> Native {
        self.display
            .selected
            .and_then(|id| self.native(id).ok())
            .unwrap_or_default()
    }

    // A failed restore cannot be counted as a successful activation. Keep the
    // committed endpoints so the next client batch can explicitly reselect them.
    fn restore(&mut self, native: Native, driver: &impl Driver) {
        if driver.activate(native, Activation::Restore).is_err() {
            self.display.selected = None;
            let _ = driver.activate(Native::default(), Activation::Restore);
        } else {
            self.display.selected = (native.slot != 0).then_some(ContextId(native.context));
        }
    }

    // Explicit MakeCurrent releases the caller's old triple. A batch switch
    // merely suspends it while a different client thread uses the worker.
    fn release_current(&mut self) {
        if let Some(id) = self.display.selected.take()
            && let Ok((i, j)) = self.locate(id)
        {
            self.groups[i].contexts[j].binding.detach();
        }
    }

    pub fn make_current(
        &mut self,
        id: ContextId,
        draw: SurfaceId,
        read: SurfaceId,
        driver: &impl Driver,
    ) -> Result<()> {
        if id.0 == 0 {
            if draw.0 != 0 || read.0 != 0 {
                return Err(Error::BadSurface);
            }
            driver.activate(Native::default(), Activation::Explicit)?;
            self.release_current();
            return Ok(());
        }
        let (i, j) = self.locate(id).map_err(|_| Error::BadContext)?;
        let previous = self.selected_native();
        let (d, draw) = self.endpoint(draw)?;
        let (r, read) = self.endpoint(read)?;
        // A suspended thread retains both endpoints. Never overwrite its
        // backing or let a later header reselect an obsolete pair.
        if self.contexts().any(|c| {
            Some(c.id) != self.display.selected
                && (c.id == id || c.binding.uses(draw.id) || c.binding.uses(read.id))
                && c.binding.draw.id.0 != 0
        }) {
            return Err(Error::Native(0x3002)); // EGL_BAD_ACCESS
        }
        let mut binding = Binding {
            draw,
            read,
            ..self.groups[i].contexts[j].binding
        };
        if let Err(err) = self.prepare_pair((i, j), (d, r), &mut binding, driver) {
            self.restore(previous, driver);
            return Err(err);
        }
        self.release_current();
        self.groups[i].contexts[j].binding = binding;
        self.display.selected = Some(id);
        Ok(())
    }

    // Thread changes select an already committed triple. A batch header
    // cannot publish new endpoints or silently bypass a failed MakeCurrent.
    pub fn select_batch(
        &mut self,
        id: ContextId,
        draw: SurfaceId,
        read: SurfaceId,
        driver: &impl Driver,
    ) -> Result<()> {
        let (native, selected) = if id.0 == 0 {
            if draw.0 != 0 || read.0 != 0 {
                return Err(Error::BadSurface);
            }
            (Native::default(), None)
        } else {
            let ctx = self.context(id)?;
            if draw.0 == 0
                || read.0 == 0
                || ctx.binding.draw.id != draw
                || ctx.binding.read.id != read
            {
                return Err(Error::BadSurface);
            }
            (ctx.native(), Some(id))
        };
        driver.activate(native, Activation::Batch)?;
        self.display.selected = selected;
        Ok(())
    }

    pub fn swap_window(&self, id: ContextId, draw: SurfaceId) -> Option<u32> {
        let target = self.context(id).ok()?.binding.draw;
        (self.display.selected == Some(id) && target.id == draw && target.window != 0)
            .then_some(target.window)
    }

    pub fn target(&self, id: ContextId, read: bool, default_only: bool) -> Option<u32> {
        if self.display.selected != Some(id) {
            return None;
        }
        let ctx = self.context(id).ok()?;
        if !default_only && let Some((_, fbo)) = ctx.bound_fbo() {
            return Some(fbo);
        }
        let target = if read {
            ctx.binding.read
        } else {
            ctx.binding.draw
        };
        (target.id.0 != 0).then_some(target.fbo)
    }

    pub fn destroy_surface(&mut self, id: SurfaceId, driver: &impl Driver) -> Result<()> {
        let (index, endpoint) = self.endpoint(id)?;
        let detach = self
            .display
            .selected
            .is_some_and(|current| self.context(current).is_ok_and(|c| c.binding.uses(id)));
        if detach {
            driver.activate(Native::default(), Activation::Restore)?;
            self.display.selected = None;
        }
        self.remove_surface(index, driver.transfers());
        for ctx in self.groups.iter_mut().flat_map(|g| &mut g.contexts) {
            if ctx.binding.uses(id) {
                ctx.binding.detach();
            }
        }
        if endpoint.window != 0 {
            driver.destroy_window(endpoint.window);
        } else {
            // Retiring private attachments can temporarily switch contexts.
            self.restore(self.selected_native(), driver);
        }
        Ok(())
    }

    pub fn destroy_context(
        &mut self,
        id: ContextId,
        terminate: bool,
        driver: &impl Driver,
    ) -> Result<()> {
        let native = self.native(id)?;
        let previous = self.selected_native();
        let activation = driver.activate(native, Activation::Close);
        let activated = activation.is_ok();
        if let Err(e) = activation {
            if !terminate {
                return Err(e);
            }
            // No GL delete may run in the wrong namespace during teardown.
            self.restore(Native::default(), driver);
        }
        if let Err(e) = self.close(id, terminate, driver.transfers(), |n| {
            if activated {
                driver.release_buffer(n)
            }
        }) {
            self.restore(previous, driver);
            return Err(e);
        }
        self.restore(
            if terminate || previous.context == id.0 {
                Native::default()
            } else {
                previous
            },
            driver,
        );
        driver.destroy_context(native.slot);
        Ok(())
    }

    pub fn terminate(&mut self, driver: &impl Driver) -> Result<()> {
        while let Some(id) = self
            .groups
            .last()
            .and_then(|g| g.contexts.last())
            .map(|c| c.id)
        {
            self.destroy_context(id, true, driver)?;
        }
        while let Some(s) = self.surfaces.last() {
            self.destroy_surface(s.id, driver)?;
        }
        // Identifiers remain retired even if the client reopens the display.
        Ok(())
    }
}

#[cfg(test)]
#[test]
fn exhausted_identifiers_stay_retired_without_calling_mesa() {
    use crate::tests::pbuffers::Gpu;
    let mut s = Store::new();
    let gpu = Gpu::default();
    s.display.contexts_issued = u32::MAX - 1;
    s.display.surfaces_issued = u32::MAX - 1;
    let (a, _) = s.create_context(ContextId(0), &gpu).unwrap();
    let w = s.create_surface(854, 480, true, &gpu).unwrap();
    assert_eq!((a.0, w.0), (u32::MAX, u32::MAX));
    s.make_current(a, w, w, &gpu).unwrap();
    s.terminate(&gpu).unwrap();
    assert_eq!(s.create_context(ContextId(0), &gpu), Err(Error::Allocation));
    assert_eq!(
        s.create_surface(854, 480, true, &gpu),
        Err(Error::Allocation)
    );
    assert_eq!(s.create_surface(1, 1, false, &gpu), Err(Error::Allocation));
}
