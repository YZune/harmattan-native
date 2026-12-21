// SPDX-License-Identifier: GPL-2.0-or-later
//! GBM has no native pbuffers. A share group owns the two textures, each
//! context owns its own FBO, and only one copy of the surface is authoritative.
#![forbid(unsafe_code)]

use super::display::{self, Activation, Binding, Endpoint, Native};
use super::{ContextId, Group, GroupId, Store, reserve};
use alloc::vec::Vec;

const MAX_SURFACES: usize = 32;

fn plane_bytes(width: u32, height: u32) -> Result<usize> {
    if !(1..=854).contains(&width) || !(1..=480).contains(&height) {
        return Err(Error::Allocation);
    }
    Ok((width * height * 4) as usize)
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct SurfaceId(pub u32);

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Allocation,
    BadContext,
    BadSurface,
    Native(u32),
}

pub type Result<T> = core::result::Result<T, Error>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Target {
    pub owner: Native,
    pub width: u32,
    pub height: u32,
    pub color: u32,
    pub depth: u32,
    pub fbo: u32,
}

// Both planes are RGBA8-sized. Depth contains the packed stencil where
// supported. Neither slice may escape the synchronous driver call.
pub struct Planes {
    pub color: Vec<u8>,
    pub depth: Vec<u8>,
}

impl Planes {
    pub fn check_extent(&self, t: Target) -> Result<()> {
        let bytes = plane_bytes(t.width, t.height)?;
        if self.color.len() != bytes || self.depth.len() != bytes {
            return Err(Error::BadSurface);
        }
        Ok(())
    }
}

pub trait Driver {
    fn fail_allocation(&self, depth: bool) -> bool;
    fn capture(&self, target: Target, temporary: bool, out: &mut Planes) -> Result<()>;
    fn load(
        &self,
        target: Target,
        new_backing: bool,
        new_fbo: bool,
        pixels: Option<&Planes>,
    ) -> Result<()>;
    fn release(&self, owner: Native, fbo: u32, color: u32, depth: u32);
}

enum Pixels {
    Window(u32),
    Empty,
    Rendered(GroupId),
    Saved(Planes),
}

pub(super) struct Surface {
    pub(super) id: SurfaceId,
    width: u32,
    height: u32,
    pixels: Pixels,
}

#[derive(Clone, Copy)]
pub(super) struct Backing {
    surface: SurfaceId,
    color: u32,
    depth: u32,
}

pub(super) struct Framebuffer {
    surface: SurfaceId,
    name: u32,
}

// Preserve the private 0x7f... namespace. On wrap, names need to be
// unique in the relevant share group (textures) or context (FBOs).
pub(super) struct Names(u32);

impl Default for Names {
    fn default() -> Self {
        Self(1)
    }
}

impl Names {
    fn next(&mut self, tag: u32, occupied: impl Fn(u32) -> bool) -> u32 {
        loop {
            let name = 0x7f00_0000 | (tag << 22) | self.0;
            self.0 = if self.0 == 0x003f_fffe { 1 } else { self.0 + 1 };
            if !occupied(name) {
                return name;
            }
        }
    }

    fn textures(&mut self, id: SurfaceId, group: &Group) -> Backing {
        let used = |n| group.backings.iter().any(|b| b.color == n || b.depth == n);
        Backing {
            surface: id,
            color: self.next(3, used),
            depth: self.next(3, used),
        }
    }

    fn fbo(&mut self, context: &super::Context) -> u32 {
        self.next(1, |n| context.targets.iter().any(|f| f.name == n))
    }
}

impl Surface {
    pub(super) fn window(&self) -> u32 {
        match self.pixels {
            Pixels::Window(slot) => slot,
            _ => 0,
        }
    }

    fn target(&self, owner: Native, backing: Backing, fbo: u32) -> Target {
        Target {
            owner,
            width: self.width,
            height: self.height,
            color: backing.color,
            depth: backing.depth,
            fbo,
        }
    }

    fn capture(&self, owner: &Group, names: &mut Names, driver: &impl Driver) -> Result<Planes> {
        let backing = owner
            .backings
            .iter()
            .find(|b| b.surface == self.id)
            .ok_or(Error::BadSurface)?;
        let ctx = owner.contexts.first().ok_or(Error::BadContext)?;
        let fbo = ctx.targets.iter().find(|f| f.surface == self.id);
        // A sibling may have rendered this surface and since been destroyed.
        // A temporary FBO exists only while the owner is current inside capture.
        let name = fbo.map_or_else(|| names.fbo(ctx), |f| f.name);
        let bytes = plane_bytes(self.width, self.height)?;
        let allocate = |depth| {
            if driver.fail_allocation(depth) {
                return Err(Error::Allocation);
            }
            let mut v = Vec::new();
            v.try_reserve_exact(bytes).map_err(|_| Error::Allocation)?;
            v.resize(bytes, 0);
            Ok(v)
        };
        let mut planes = Planes {
            color: allocate(false)?,
            depth: allocate(true)?,
        };
        driver.capture(
            self.target(ctx.native(), *backing, name),
            fbo.is_none(),
            &mut planes,
        )?;
        Ok(planes)
    }
}

impl Store {
    pub fn private_cursor(&self) -> u32 {
        self.private_names.0
    }

    pub(super) fn endpoint(&self, id: SurfaceId) -> Result<(usize, Endpoint)> {
        let (index, s) = self
            .surfaces
            .iter()
            .enumerate()
            .find(|(_, s)| s.id == id)
            .ok_or(Error::BadSurface)?;
        Ok((
            index,
            Endpoint {
                id,
                window: s.window(),
                fbo: 0,
            },
        ))
    }

    pub(super) fn create_window(
        &mut self,
        id: SurfaceId,
        slot: u32,
        driver: &impl display::Driver,
    ) -> Result<()> {
        self.reserve_surface(id)?;
        driver.create_window(slot)?;
        self.surfaces.push(Surface {
            id,
            width: 854,
            height: 480,
            pixels: Pixels::Window(slot),
        });
        Ok(())
    }

    fn reserve_surface(&mut self, id: SurfaceId) -> Result<()> {
        if id.0 == 0 || self.surfaces.iter().any(|s| s.id == id) {
            return Err(Error::BadSurface);
        }
        if self.surfaces.len() >= MAX_SURFACES {
            return Err(Error::Allocation);
        }
        reserve(&mut self.surfaces, 1, 1).map_err(|_| Error::Allocation)
    }

    pub fn create_pbuffer(&mut self, id: SurfaceId, width: u32, height: u32) -> Result<()> {
        plane_bytes(width, height)?;
        self.reserve_surface(id)?;
        self.surfaces.push(Surface {
            id,
            width,
            height,
            pixels: Pixels::Empty,
        });
        Ok(())
    }

    // Called before eglMakeCurrent switches either the draw or read target.
    fn capture_foreign(
        &mut self,
        i: usize,
        k: usize,
        driver: &impl Driver,
    ) -> Result<Option<Planes>> {
        let s = &self.surfaces[k];
        if let Pixels::Rendered(id) = s.pixels
            && id != self.groups[i].id
        {
            let owner = self
                .groups
                .iter()
                .find(|g| g.id == id)
                .ok_or(Error::BadContext)?;
            return s.capture(owner, &mut self.private_names, driver).map(Some);
        }
        Ok(None)
    }

    // Stage both sides without transferring ownership. Keep all old GPU or
    // CPU copies authoritative until the read target and final bind succeed.
    pub(super) fn prepare_pair(
        &mut self,
        (i, j): (usize, usize),
        (draw, read): (usize, usize),
        binding: &mut Binding,
        egl: &impl display::Driver,
    ) -> Result<()> {
        let driver = egl.transfers();
        let draw_copy = self.capture_foreign(i, draw, driver)?;
        let read_copy = if read != draw {
            self.capture_foreign(i, read, driver)?
        } else {
            None
        };
        let native = binding.native(self.groups[i].contexts[j].id);
        egl.activate(native, Activation::Explicit)?;
        let backings = self.groups[i].backings.len();
        let targets = self.groups[i].contexts[j].targets.len();
        let result = (|| {
            if binding.draw.window == 0 {
                binding.draw.fbo =
                    self.load_target((i, j), native, draw, draw_copy.as_ref(), driver)?;
            }
            if draw == read {
                binding.read.fbo = binding.draw.fbo;
            } else if binding.read.window == 0 {
                binding.read.fbo =
                    self.load_target((i, j), native, read, read_copy.as_ref(), driver)?;
            }
            let fbo = self.groups[i].contexts[j]
                .bound_fbo()
                .map_or(binding.draw.fbo, |(_, fbo)| fbo);
            let s = &self.surfaces[draw];
            egl.finish(fbo, s.width, s.height)
        })();
        let group = &mut self.groups[i];
        if let Err(e) = result {
            // load_target only appends. Drop newly made per-context FBOs
            // before deleting the pairs they refer to in the share group.
            for f in group.contexts[j].targets.drain(targets..) {
                driver.release(native, f.name, 0, 0);
            }
            for pair in group.backings.drain(backings..) {
                driver.release(native, 0, pair.color, pair.depth);
            }
            return Err(e);
        }
        for k in [draw, read] {
            if self.surfaces[k].window() == 0 {
                self.surfaces[k].pixels = Pixels::Rendered(group.id);
            }
        }
        Ok(())
    }

    fn load_target(
        &mut self,
        (i, j): (usize, usize),
        native: Native,
        k: usize,
        copy: Option<&Planes>,
        driver: &impl Driver,
    ) -> Result<u32> {
        let s = &self.surfaces[k];
        let surface = s.id;
        let group = &mut self.groups[i];
        let old_fbo = group.contexts[j]
            .targets
            .iter()
            .find(|f| f.surface == surface)
            .map(|f| f.name);
        if let Some(fbo) = old_fbo
            && matches!(s.pixels, Pixels::Rendered(id) if id == group.id)
        {
            return Ok(fbo);
        }
        let old_textures = group
            .backings
            .iter()
            .find(|b| b.surface == surface)
            .copied();
        // Do every fallible reservation before touching Mesa or publishing a name.
        if old_textures.is_none() {
            reserve(&mut group.backings, 1, 1).map_err(|_| Error::Allocation)?;
        }
        let backing = old_textures.unwrap_or_else(|| self.private_names.textures(surface, group));
        let ctx = &mut group.contexts[j];
        if old_fbo.is_none() {
            reserve(&mut ctx.targets, 1, 1).map_err(|_| Error::Allocation)?;
        }
        let fbo = old_fbo.unwrap_or_else(|| self.private_names.fbo(ctx));
        let data = match &s.pixels {
            Pixels::Saved(planes) => Some(planes),
            _ => copy,
        };
        let target = s.target(native, backing, fbo);
        if let Err(e) = driver.load(target, old_textures.is_none(), old_fbo.is_none(), data) {
            // An existing pair may now be partially uploaded. The previous
            // owner or saved copy remains authoritative for both planes.
            if old_textures.is_none() {
                driver.release(native, fbo, backing.color, backing.depth);
            } else if old_fbo.is_none() {
                driver.release(native, fbo, 0, 0);
            }
            return Err(e);
        }
        if old_textures.is_none() {
            group.backings.push(backing);
        }
        if old_fbo.is_none() {
            ctx.targets.push(Framebuffer { surface, name: fbo });
        }
        Ok(fbo)
    }

    pub(super) fn remove_surface(&mut self, i: usize, driver: &impl Driver) {
        let id = self.surfaces[i].id;
        for group in &mut self.groups {
            for ctx in &mut group.contexts {
                if let Some(pos) = ctx.targets.iter().position(|f| f.surface == id) {
                    driver.release(ctx.native(), ctx.targets.swap_remove(pos).name, 0, 0);
                }
            }
            if let Some(pos) = group.backings.iter().position(|b| b.surface == id) {
                let b = group.backings.swap_remove(pos);
                driver.release(group.contexts[0].native(), 0, b.color, b.depth);
            }
        }
        self.surfaces.swap_remove(i);
    }

    pub fn close(
        &mut self,
        id: ContextId,
        force: bool,
        driver: &impl Driver,
        release: impl FnMut(u32),
    ) -> Result<()> {
        let (i, j) = self.locate(id).map_err(|_| Error::BadContext)?;
        let group = &self.groups[i];
        let last = group.contexts.len() == 1;
        if last {
            // Last-context destruction is one transaction across *all* live
            // pbuffers. A failed later read cannot change an earlier owner.
            let mut saves = [const { None }; MAX_SURFACES];
            for (s, slot) in self.surfaces.iter().zip(&mut saves) {
                if matches!(s.pixels, Pixels::Rendered(g) if g == group.id) {
                    // eglTerminate must be able to discard even under OOM.
                    *slot = Some(if force {
                        Pixels::Empty
                    } else {
                        Pixels::Saved(s.capture(group, &mut self.private_names, driver)?)
                    });
                }
            }
            for (s, next) in self.surfaces.iter_mut().zip(saves) {
                if let Some(next) = next {
                    s.pixels = next;
                }
            }
        }
        for f in &group.contexts[j].targets {
            driver.release(group.contexts[j].native(), f.name, 0, 0);
        }
        if last {
            for b in &group.backings {
                driver.release(group.contexts[j].native(), 0, b.color, b.depth);
            }
        }
        self.remove_context(i, j, release);
        Ok(())
    }
}

#[cfg(test)]
mod limits {
    use super::*;

    #[test]
    fn wrapped_names_skip_both_live_textures_and_live_fbos() {
        let mut group = Group::default();
        let mut names = Names::default();
        let pair = names.textures(SurfaceId(1), &group);
        group.backings.push(pair);
        names.0 = 0x003f_fffe;
        let next = names.textures(SurfaceId(2), &group);
        assert_eq!((next.color, next.depth), (0x7fff_fffe, 0x7fc0_0003));
        names.0 = 0x003f_fffe;
        assert_eq!(
            names.next(1, |v| v == 0x7f7f_fffe || v == 0x7f40_0001),
            0x7f40_0002
        );
    }

    #[test]
    fn ffi_rejects_a_short_plane_or_a_wrong_extent() {
        let t = Target {
            owner: Native {
                context: 1,
                ..Native::default()
            },
            width: 2,
            height: 3,
            color: 2,
            depth: 3,
            fbo: 4,
        };
        let mut planes = Planes {
            color: alloc::vec![0;24],
            depth: alloc::vec![0;24],
        };
        assert_eq!(planes.check_extent(t), Ok(()));
        assert_eq!(
            planes.check_extent(Target {
                height: u32::MAX,
                ..t
            }),
            Err(Error::Allocation)
        );
        planes.depth.pop();
        assert_eq!(planes.check_extent(t), Err(Error::BadSurface));
        planes.depth.push(0);
        planes.color.pop();
        assert_eq!(planes.check_extent(t), Err(Error::BadSurface));
    }
}
