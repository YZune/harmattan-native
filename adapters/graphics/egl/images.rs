// SPDX-License-Identifier: GPL-2.0-or-later
//! Each context selects its own texture units. A texture name belongs to
//! a share group. EGLImage handles instead live until display termination.
#![forbid(unsafe_code)]

use crate::display::Display;

pub const UNITS: usize = 32;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
struct Binding {
    name: u32,
    orphan: u32,
}

#[derive(Default)]
#[repr(C)]
pub struct Units {
    active: u32,
    bindings: [Binding; UNITS],
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Texture {
    pub group: u32,
    binding: Binding,
}

impl Texture {
    pub fn named(mut self) -> Self {
        self.binding.orphan = 0;
        self
    }
}

impl Display {
    pub fn select(&mut self, current: u32, unit: u32) {
        if let Some(i) = self.current(current)
            && unit < UNITS as u32
        {
            self.contexts[i].units.active = unit;
        }
    }

    pub fn unit(&self, current: u32) -> u32 {
        self.current(current)
            .map_or(0, |i| self.contexts[i].units.active)
    }

    pub fn texture(&self, current: u32) -> Texture {
        let Some(i) = self.current(current) else {
            return Texture::default();
        };
        let c = &self.contexts[i];
        Texture {
            group: c.group,
            binding: c.units.bindings[c.units.active as usize],
        }
    }

    pub fn bound_unit(&self, current: u32, texture: Texture) -> Option<usize> {
        let c = &self.contexts[self.current(current)?];
        if c.group != texture.group || texture.binding.name == 0 {
            return None;
        }
        c.units.bindings.iter().position(|b| *b == texture.binding)
    }

    pub fn retained(&self, texture: Texture) -> bool {
        texture.group != 0
            && texture.binding.name != 0
            && self.contexts.iter().any(|c| {
                c.group == texture.group
                    && (texture.binding.orphan == 0 || c.units.bindings.contains(&texture.binding))
            })
    }

    // Return the previous instance only when the final binding to an
    // already deleted texture disappears. A named texture survives unbind.
    pub fn bind_texture(&mut self, current: u32, name: u32) -> Texture {
        let old = self.texture(current);
        if let Some(i) = self.current(current) {
            let units = &mut self.contexts[i].units;
            units.bindings[units.active as usize] = Binding { name, orphan: 0 };
        }
        if old.binding.orphan != 0 && !self.retained(old) {
            old
        } else {
            Texture::default()
        }
    }

    // A peer can still use the old storage after glDeleteTextures. Give
    // those bindings a distinct key before the application reuses the name.
    // Only bound orphans survive, at most LIMIT * UNITS across all groups.
    pub fn delete_texture(&mut self, current: u32, name: u32) -> Texture {
        let Some(i) = self.current(current) else {
            return Texture::default();
        };
        if name == 0 {
            return Texture::default();
        }
        let group = self.contexts[i].group;
        let named = Binding { name, orphan: 0 };
        let mut key = Texture {
            group,
            binding: named,
        };
        if self
            .contexts
            .iter()
            .enumerate()
            .any(|(j, c)| j != i && c.group == group && c.units.bindings.contains(&named))
        {
            loop {
                self.last_orphan = self.last_orphan.wrapping_add(1).max(1);
                key.binding.orphan = self.last_orphan;
                if !self.retained(key) {
                    break;
                }
            }
        }
        for (j, c) in self.contexts.iter_mut().enumerate() {
            if c.group == group {
                for b in &mut c.units.bindings {
                    if *b == named {
                        *b = if i == j {
                            Binding::default()
                        } else {
                            key.binding
                        };
                    }
                }
            }
        }
        key
    }
}

// Each live handle and each pixmap texture sibling own one reference.
// The Xlib release hook and the GL thread serialize the last drop with
// XLockDisplay. C still owns the actual XID, damage region and pixel data.
#[derive(Debug, Default)]
pub struct Image {
    pub handle: u32,
    siblings: u32,
    deferred: u32,
}

pub const KEEP: u32 = 0;
pub const DROP: u32 = 1;
pub const FREE_PIXMAP: u32 = 2;

impl Image {
    pub fn publish(&mut self, next: &mut u32) -> u32 {
        if *next < 0x8000_0000 || self.handle != 0 || self.siblings != 0 {
            return 0;
        }
        self.handle = *next;
        *next = next.checked_add(1).unwrap_or(0);
        self.handle
    }

    pub fn retain(&mut self) -> bool {
        if self.handle == 0 || self.siblings == u32::MAX {
            return false;
        }
        self.siblings += 1;
        true
    }

    pub fn defer(&mut self) {
        self.deferred = 1;
    }

    pub fn release(&mut self, handle: bool) -> u32 {
        if handle {
            if self.handle == 0 {
                return KEEP;
            }
            self.handle = 0;
        } else if self.siblings > 0 {
            self.siblings -= 1;
        } else {
            return KEEP;
        }
        if self.handle != 0 || self.siblings != 0 {
            KEEP
        } else if self.deferred != 0 {
            FREE_PIXMAP
        } else {
            DROP
        }
    }
}
