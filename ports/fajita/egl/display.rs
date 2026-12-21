// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 application handles and their worker tokens have different lives.
//! The GL lock serializes all calls. Driver callbacks only submit packets.
//! X11 releases run after the borrow ends, using the returned slot mask.
#![forbid(unsafe_code)]

use crate::images::Units;

pub const LIMIT: usize = 16;
const SURFACE: u32 = 0x11;
const CONTEXT: u32 = 0x12;
const LAST: u32 = 0x7ffff;
const OPEN: u32 = 1;
const CLOSING: u32 = 2;

pub const NOT_INITIALIZED: u32 = 0x3001;
pub const BAD_ACCESS: u32 = 0x3002;
pub const BAD_ALLOC: u32 = 0x3003;
pub const BAD_CONTEXT: u32 = 0x3006;
pub const BAD_MATCH: u32 = 0x3009;
pub const BAD_NATIVE_WINDOW: u32 = 0x300b;
pub const BAD_SURFACE: u32 = 0x300d;

// The common prefix is zero-initialized by C. Keep the last public handle
// even when the native token is gone. Never recycle a generation on wrap.
#[derive(Default)]
#[repr(C)]
struct Slot {
    handle: u32,
    token: u32,
    pending: u32,
}

impl Slot {
    fn next(&self, tag: u32, index: usize) -> Option<u32> {
        let generation = ((self.handle >> 5) & LAST) + 1;
        (self.token == 0 && generation <= LAST)
            .then_some((tag << 24) | (generation << 5) | (index as u32 + 1))
    }

    fn matches(&self, handle: u32, current: bool) -> bool {
        self.token != 0 && self.handle == handle && (current || self.pending == 0)
    }

    fn release(&mut self) {
        self.token = 0;
        self.pending = 0;
    }
}

fn index(handle: u32) -> Option<usize> {
    (handle as usize & 31).checked_sub(1).filter(|&i| i < LIMIT)
}

#[derive(Default)]
#[repr(C)]
pub(crate) struct Context {
    slot: Slot,
    pub group: u32,
    draw: u32,
    read: u32,
    pub units: Units,
}

impl Context {
    fn uses(&self, surface: u32) -> bool {
        self.draw == surface || self.read == surface
    }
}

#[derive(Default)]
#[repr(C)]
pub struct Display {
    phase: u32,
    pub(crate) contexts: [Context; LIMIT],
    surfaces: [Slot; LIMIT],
    pub(crate) last_orphan: u32,
}

#[repr(C)]
pub struct Driver {
    pub create_context: extern "C" fn(u32, &mut u32, &mut u32, &mut u32) -> i32,
    pub destroy_context: extern "C" fn(u32, bool, &mut u32) -> i32,
    pub create_surface: extern "C" fn(u32, u32, u32, &mut u32, &mut u32) -> i32,
    pub destroy_surface: extern "C" fn(u32, &mut u32) -> i32,
    pub make_current: extern "C" fn(u32, u32, u32, &mut u32) -> i32,
}

#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Binding {
    pub context: u32,
    pub draw: u32,
    pub read: u32,
}

#[derive(Default, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Changes {
    pub error: u32,
    pub surfaces: u32,
    pub contexts: u32,
    pub finish: u32,
}

impl Changes {
    fn failed(error: u32) -> Self {
        Self {
            error,
            ..Self::default()
        }
    }
}

fn error(code: u32, default: u32) -> u32 {
    if code == 0 { default } else { code }
}

impl Display {
    pub fn initialized(&self) -> bool {
        self.phase == OPEN
    }

    pub fn closing(&self) -> bool {
        self.phase == CLOSING
    }

    pub fn initialize(&mut self) {
        if self.phase == 0 {
            self.phase = OPEN;
        }
    }

    fn context_index(&self, handle: u32, current: bool) -> Option<usize> {
        index(handle).filter(|&i| self.contexts[i].slot.matches(handle, current))
    }

    pub(crate) fn current(&self, handle: u32) -> Option<usize> {
        self.context_index(handle, true)
            .filter(|&i| self.contexts[i].draw != 0)
    }

    pub fn context_token(&self, handle: u32) -> u32 {
        self.context_index(handle, false)
            .map_or(0, |i| self.contexts[i].slot.token)
    }

    pub fn surface(&self, handle: u32, current: bool) -> Option<(usize, u32)> {
        let i = index(handle)?;
        let s = &self.surfaces[i];
        s.matches(handle, current).then_some((i, s.token))
    }

    pub fn create_context(&mut self, share: u32, driver: &Driver) -> Result<u32, u32> {
        if !self.initialized() {
            return Err(NOT_INITIALIZED);
        }
        let shared = self.context_token(share);
        if share != 0 && shared == 0 {
            return Err(BAD_CONTEXT);
        }
        let (c, handle) = self
            .contexts
            .iter_mut()
            .enumerate()
            .find_map(|(i, c)| c.slot.next(CONTEXT, i).map(|h| (c, h)))
            .ok_or(BAD_ALLOC)?;
        let (mut token, mut group, mut failure) = (0, 0, 0);
        if (driver.create_context)(shared, &mut token, &mut group, &mut failure) != 1
            || token == 0
            || group == 0
        {
            return Err(error(failure, BAD_ALLOC));
        }
        c.slot.handle = handle;
        c.slot.token = token;
        c.group = group;
        Ok(handle)
    }

    pub fn next_surface(&self) -> Option<(usize, u32)> {
        self.surfaces
            .iter()
            .enumerate()
            .find_map(|(i, s)| s.next(SURFACE, i).map(|h| (i, h)))
    }

    pub fn create_surface(
        &mut self,
        width: u32,
        height: u32,
        window: bool,
        driver: &Driver,
    ) -> Result<(usize, u32), u32> {
        if !self.initialized() {
            return Err(NOT_INITIALIZED);
        }
        let invalid = if window { BAD_NATIVE_WINDOW } else { BAD_ALLOC };
        let (i, handle) = self.next_surface().ok_or(invalid)?;
        // The original ARM32 adapter reserved its surface before checking
        // geometry. A failed attempt consumes a generation but no live slot.
        self.surfaces[i].handle = handle;
        if width == 0
            || height == 0
            || width > 854
            || height > 480
            || (window && (width != 854 || height != 480))
        {
            return Err(invalid);
        }
        let (mut token, mut failure) = (0, 0);
        if (driver.create_surface)(width, height, u32::from(window), &mut token, &mut failure) != 1
            || token == 0
        {
            return Err(error(failure, BAD_ALLOC));
        }
        self.surfaces[i].token = token;
        Ok((i, handle))
    }

    // A thread owns its current context until a successful switch. Both
    // endpoints are exclusive, including a surface used only for reading.
    pub fn binding(&self, current: u32) -> Binding {
        let Some(i) = self.current(current) else {
            return Binding::default();
        };
        let c = &self.contexts[i];
        Binding {
            context: current,
            draw: c.draw,
            read: c.read,
        }
    }

    fn tokens(&self, previous: u32, b: Binding) -> Result<Binding, u32> {
        if b.context == 0 {
            return if b.draw == 0 && b.read == 0 {
                Ok(b)
            } else {
                Err(BAD_MATCH)
            };
        }
        if !self.initialized() {
            return Err(NOT_INITIALIZED);
        }
        if b.draw == 0 || b.read == 0 {
            return Err(BAD_MATCH);
        }
        let context = self.context_token(b.context);
        if context == 0 {
            return Err(BAD_CONTEXT);
        }
        let (_, draw) = self.surface(b.draw, false).ok_or(BAD_SURFACE)?;
        let (_, read) = self.surface(b.read, false).ok_or(BAD_SURFACE)?;
        if self.contexts.iter().any(|c| {
            c.draw != 0
                && c.slot.handle != previous
                && (c.slot.handle == b.context || c.uses(b.draw) || c.uses(b.read))
        }) {
            return Err(BAD_ACCESS);
        }
        Ok(Binding {
            context,
            draw,
            read,
        })
    }

    pub fn bind(&mut self, previous: u32, b: Binding, driver: &Driver) -> Changes {
        let t = match self.tokens(previous, b) {
            Ok(tokens) => tokens,
            Err(code) => return Changes::failed(code),
        };
        let mut failure = 0;
        if (driver.make_current)(t.context, t.draw, t.read, &mut failure) != 1 {
            return Changes::failed(error(failure, BAD_ACCESS));
        }
        if let Some(i) = self.current(previous) {
            self.contexts[i].draw = 0;
            self.contexts[i].read = 0;
        }
        if let Some(i) = self.context_index(b.context, false) {
            self.contexts[i].draw = b.draw;
            self.contexts[i].read = b.read;
        }
        self.drain(driver)
    }

    fn close_surface(&mut self, i: usize, driver: &Driver, out: &mut Changes) -> Result<(), u32> {
        let s = &mut self.surfaces[i];
        if self.contexts.iter().any(|c| c.uses(s.handle)) {
            s.pending = 1;
            return Ok(());
        }
        let mut failure = 0;
        if (driver.destroy_surface)(s.token, &mut failure) != 1 {
            return Err(error(failure, BAD_SURFACE));
        }
        s.release();
        out.surfaces |= 1 << i;
        Ok(())
    }

    fn close_context(&mut self, i: usize, driver: &Driver, out: &mut Changes) -> Result<(), u32> {
        if self.contexts[i].draw != 0 {
            self.contexts[i].slot.pending = 1;
            return Ok(());
        }
        let group = self.contexts[i].group;
        let last = !self
            .contexts
            .iter()
            .enumerate()
            .any(|(j, c)| i != j && c.group == group);
        let c = &mut self.contexts[i];
        let mut failure = 0;
        if (driver.destroy_context)(c.slot.token, last, &mut failure) != 1 {
            return Err(error(failure, BAD_ALLOC));
        }
        c.slot.release();
        c.group = 0;
        c.units = Units::default();
        out.contexts |= 1 << i;
        Ok(())
    }

    pub fn destroy(&mut self, handle: u32, context: bool, driver: &Driver) -> Changes {
        if !self.initialized() {
            return Changes::failed(NOT_INITIALIZED);
        }
        let mut out = Changes::default();
        let result = if context {
            self.context_index(handle, false)
                .ok_or(BAD_CONTEXT)
                .and_then(|i| self.close_context(i, driver, &mut out))
        } else {
            self.surface(handle, false)
                .ok_or(BAD_SURFACE)
                .and_then(|(i, _)| self.close_surface(i, driver, &mut out))
        };
        match result {
            Ok(()) => out,
            Err(e) => Changes::failed(e),
        }
    }

    pub fn terminate(&mut self, driver: &Driver) -> Changes {
        if self.initialized() {
            self.phase = CLOSING;
            for s in &mut self.surfaces {
                s.pending = u32::from(s.token != 0);
            }
            for c in &mut self.contexts {
                c.slot.pending = u32::from(c.slot.token != 0);
            }
        }
        self.drain(driver)
    }

    // A driver refusal leaves a deferred object pending. Retry each at
    // most once per release, without blocking unrelated slots.
    pub fn drain(&mut self, driver: &Driver) -> Changes {
        let mut out = Changes::default();
        for i in 0..LIMIT {
            if self.surfaces[i].pending != 0 {
                let _ = self.close_surface(i, driver, &mut out);
            }
        }
        for i in 0..LIMIT {
            if self.contexts[i].slot.pending != 0 {
                let _ = self.close_context(i, driver, &mut out);
            }
        }
        if self.closing()
            && self.surfaces.iter().all(|s| s.token == 0)
            && self.contexts.iter().all(|c| c.slot.token == 0)
        {
            self.phase = 0;
            out.finish = 1;
        }
        out
    }
}

#[cfg(test)]
#[test]
fn exhausted_slots_never_reissue_a_stale_handle() {
    for tag in [CONTEXT, SURFACE] {
        for i in 0..LIMIT {
            let mut s = Slot::default();
            s.handle = (tag << 24) | ((LAST - 1) << 5) | (i as u32 + 1);
            let last = s.next(tag, i).unwrap();
            s.handle = last;
            s.token = 1;
            assert!(s.matches(last, false));
            s.release();
            assert!(!s.matches(last, true));
            assert!(s.next(tag, i).is_none());
        }
    }
}
