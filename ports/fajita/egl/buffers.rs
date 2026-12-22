// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 buffer shadows. A name belongs to a share group. A binding
//! refers to one allocation even after a sibling reuses its name.
#![forbid(unsafe_code)]

use super::locations::Locations;
use super::pixels::PixelStore;
use super::vertices::Arrays;
use alloc::vec::Vec;

const CONTEXTS: usize = 32; // GL_CONTEXTS in gles_wire.h
pub const ARRAY: u32 = 0x8892;
pub const ELEMENT: u32 = 0x8893;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Id(usize);

struct Buffer {
    group: u32,
    name: u32, // zero while retained solely by sibling bindings
    data: Vec<u8>,
}

#[derive(Default)]
pub struct Context {
    token: u32,
    pub group: u32,
    pub pixels: PixelStore,
    pub vertex: Option<Id>,
    index: Option<Id>,
    pub arrays: Arrays,
}

impl Context {
    fn binding(&self, target: u32) -> Option<Id> {
        match target {
            ARRAY => self.vertex,
            ELEMENT => self.index,
            _ => None,
        }
    }

    fn holds(&self, id: Id) -> bool {
        self.vertex == Some(id) || self.index == Some(id) || self.arrays.holds(id)
    }

    fn detach(&mut self, id: Id) {
        if self.vertex == Some(id) {
            self.vertex = None;
        }
        if self.index == Some(id) {
            self.index = None;
        }
        self.arrays.detach(id);
    }
}

#[derive(Default)]
pub struct Client {
    contexts: Vec<Context>,
    pub locations: Locations,
    // A slot is vacant only after its last reference goes away. Moving
    // this vector never invalidates a captured attribute or binding.
    buffers: Vec<Option<Buffer>>,
}

impl Client {
    pub fn attach(&mut self, token: u32, group: u32) -> bool {
        if token == 0
            || group == 0
            || self.contexts.len() == CONTEXTS
            || self.context(token).is_some()
            || self.contexts.try_reserve(1).is_err()
        {
            return false;
        }
        self.contexts.push(Context {
            token,
            group,
            ..Context::default()
        });
        true
    }

    pub fn detach(&mut self, token: u32, last: bool) {
        let Some(i) = self.contexts.iter().position(|c| c.token == token) else {
            return;
        };
        let group = self.contexts.swap_remove(i).group;
        if last {
            self.locations.forget(group, None);
        }
        for (i, entry) in self.buffers.iter_mut().enumerate() {
            if let Some(b) = entry
                && b.group == group
                && (last || b.name == 0 && !self.contexts.iter().any(|c| c.holds(Id(i))))
            {
                *entry = None;
            }
        }
        self.trim();
    }

    pub fn context(&self, token: u32) -> Option<&Context> {
        self.contexts.iter().find(|c| c.token == token)
    }

    pub fn context_mut(&mut self, token: u32) -> Option<&mut Context> {
        self.contexts.iter_mut().find(|c| c.token == token)
    }

    fn named(&self, group: u32, name: u32) -> Option<Id> {
        self.buffers
            .iter()
            .position(|entry| {
                entry
                    .as_ref()
                    .is_some_and(|b| b.group == group && b.name == name)
            })
            .map(Id)
    }

    fn trim(&mut self) {
        while self.buffers.last().is_some_and(Option::is_none) {
            self.buffers.pop();
        }
        if self.buffers.is_empty() {
            self.buffers = Vec::new();
        }
    }

    pub fn release(&mut self, id: Id) {
        if self.buffers[id.0].as_ref().is_some_and(|b| b.name == 0)
            && !self.contexts.iter().any(|c| c.holds(id))
        {
            self.buffers[id.0] = None;
            self.trim();
        }
    }

    pub fn stats(&self) -> (u32, u32) {
        self.buffers
            .iter()
            .flatten()
            .fold((0u32, 0u32), |(count, bytes), b| {
                (count + 1, bytes.wrapping_add(b.data.len() as u32))
            })
    }

    // Reserve first. A worker rejection already has a GL error, so only
    // local allocation failures return false. Unbind stays asynchronous.
    pub fn bind(
        &mut self,
        token: u32,
        target: u32,
        name: u32,
        fail: bool,
        issue: impl FnOnce(bool) -> bool,
    ) -> bool {
        let Some(i) = self
            .contexts
            .iter()
            .position(|c| c.token == token)
            .filter(|_| matches!(target, ARRAY | ELEMENT))
        else {
            issue(false);
            return true;
        };
        let group = self.contexts[i].group;
        let next = if name == 0 {
            issue(false);
            None
        } else if let Some(id) = self.named(group, name) {
            if !issue(true) {
                return true;
            }
            Some(id)
        } else {
            let vacant = self.buffers.iter().position(Option::is_none);
            if fail || vacant.is_none() && self.buffers.try_reserve(1).is_err() {
                return false;
            }
            if !issue(true) {
                return true;
            }
            let entry = Some(Buffer {
                group,
                name,
                data: Vec::new(),
            });
            let slot = vacant.unwrap_or(self.buffers.len());
            if vacant.is_some() {
                self.buffers[slot] = entry;
            } else {
                self.buffers.push(entry);
            }
            Some(Id(slot))
        };
        let c = &mut self.contexts[i];
        let binding = if target == ARRAY {
            &mut c.vertex
        } else {
            &mut c.index
        };
        if let Some(old) = core::mem::replace(binding, next) {
            self.release(old);
        }
        true
    }

    pub fn delete(&mut self, token: u32, name: u32) {
        if name == 0 {
            return;
        }
        let Some(i) = self.contexts.iter().position(|c| c.token == token) else {
            return;
        };
        let Some(id) = self.named(self.contexts[i].group, name) else {
            return;
        };
        self.buffers[id.0].as_mut().unwrap().name = 0;
        self.contexts[i].detach(id);
        self.release(id);
    }

    fn bound_mut(&mut self, token: u32, target: u32) -> Option<&mut Vec<u8>> {
        let id = self.context(token)?.binding(target)?;
        Some(&mut self.buffers[id.0].as_mut()?.data)
    }

    pub fn indices(&self, c: &Context) -> Option<&[u8]> {
        let id = c.index?;
        Some(&self.buffers[id.0].as_ref()?.data)
    }

    // None is an untracked target. For a bound buffer even an empty
    // replacement waits for the worker before retiring the previous bytes.
    pub fn upload(
        &mut self,
        token: u32,
        target: u32,
        size: usize,
        fail: bool,
        issue: impl FnOnce(Option<&mut [u8]>) -> bool,
    ) -> bool {
        let Some(old) = self.bound_mut(token, target) else {
            issue(None);
            return true;
        };
        let mut next = Vec::new();
        if (fail && size != 0) || next.try_reserve_exact(size).is_err() {
            return false;
        }
        next.resize(size, 0);
        if issue(Some(&mut next)) {
            *old = next;
        }
        true
    }

    pub fn patch(
        &mut self,
        token: u32,
        target: u32,
        offset: usize,
        size: usize,
        copy: impl FnOnce(&mut [u8]),
    ) {
        if let Some(end) = offset.checked_add(size)
            && let Some(data) = self.bound_mut(token, target)
            && let Some(dst) = data.get_mut(offset..end)
        {
            copy(dst);
        }
    }
}
