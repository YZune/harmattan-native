// SPDX-License-Identifier: GPL-2.0-or-later
//! Check the native operations separately from the public EGL lifetimes.
use super::{NONE, OK, allocation::fail_after, pbuffers::Gpu};
use crate::objects::display::{Activation, Driver, Native};
use crate::objects::pbuffers::{self, Error, Result, SurfaceId};
use crate::objects::{ContextId, Kind, Store};
use std::cell::Cell;

const OFF: SurfaceId = SurfaceId(0);
const LOST: u32 = 0x300e;

#[derive(Default)]
pub(super) struct NativeState {
    contexts: Cell<[u32; 32]>,
    windows: Cell<u32>,
    active: Cell<Native>,
    last: Cell<(u32, u32, u32)>,
    fail_create: Cell<bool>,
    fail_bind: Cell<Option<Activation>>,
    fail_finish: Cell<bool>,
    pub(super) released: Cell<u32>,
}

impl Driver for Gpu {
    fn transfers(&self) -> &impl pbuffers::Driver {
        self
    }

    fn create_context(&self, b: Native, share: u32) -> Result<()> {
        let mut slots = self.egl.contexts.get();
        assert_ne!(b.context, 0);
        assert_eq!((b.draw, b.read), (0, 0));
        assert_eq!(slots[b.slot as usize - 1], 0);
        assert!(share == 0 || slots[share as usize - 1] != 0);
        if self.egl.fail_create.replace(false) {
            return Err(Error::Native(LOST));
        }
        slots[b.slot as usize - 1] = b.context;
        self.egl.contexts.set(slots);
        Ok(())
    }

    fn destroy_context(&self, slot: u32) {
        assert_ne!(slot, self.egl.active.get().slot);
        let mut slots = self.egl.contexts.get();
        assert_ne!(slots[slot as usize - 1], 0);
        slots[slot as usize - 1] = 0;
        self.egl.contexts.set(slots);
    }

    fn create_window(&self, slot: u32) -> Result<()> {
        let bit = 1 << (slot - 1);
        assert_eq!(self.egl.windows.get() & bit, 0);
        if self.egl.fail_create.replace(false) {
            return Err(Error::Native(LOST));
        }
        self.egl.windows.set(self.egl.windows.get() | bit);
        Ok(())
    }

    fn destroy_window(&self, slot: u32) {
        let bit = 1 << (slot - 1);
        let active = self.egl.active.get();
        assert!(active.draw != slot && active.read != slot);
        assert_ne!(self.egl.windows.get() & bit, 0);
        self.egl.windows.set(self.egl.windows.get() & !bit);
    }

    fn activate(&self, b: Native, mode: Activation) -> Result<()> {
        if b.slot == 0 {
            assert_eq!(b, Native::default());
        } else {
            assert_eq!(self.egl.contexts.get()[b.slot as usize - 1], b.context);
            for w in [b.draw, b.read] {
                assert!(w == 0 || self.egl.windows.get() & (1 << (w - 1)) != 0);
            }
        }
        if self.egl.fail_bind.get() == Some(mode) {
            self.egl.fail_bind.set(None);
            return Err(Error::Native(LOST));
        }
        self.egl.active.set(b);
        Ok(())
    }

    fn finish(&self, target: u32, width: u32, height: u32) -> Result<()> {
        assert_ne!(self.egl.active.get().slot, 0);
        if self.egl.fail_finish.replace(false) {
            return Err(Error::Allocation);
        }
        self.egl.last.set((target, width, height));
        Ok(())
    }

    fn release_buffer(&self, buffer: u32) {
        assert_ne!(self.egl.active.get().slot, 0);
        assert_eq!(self.egl.released.replace(buffer), 0);
    }
}

fn context(s: &mut Store, gpu: &Gpu) -> ContextId {
    s.create_context(NONE, gpu).unwrap().0
}

fn window(s: &mut Store, gpu: &Gpu) -> SurfaceId {
    s.create_surface(854, 480, true, gpu).unwrap()
}

#[test]
fn failed_creation_releases_only_the_unpublished_native_slot() {
    for n in 0..2 {
        let mut s = Store::new();
        let gpu = Gpu::default();
        assert_eq!(s.create_context(ContextId(1), &gpu), Err(Error::BadContext));
        gpu.egl.fail_create.set(true);
        assert_eq!(s.create_context(NONE, &gpu), Err(Error::Native(LOST)));
        assert_eq!(
            fail_after(n, || s.create_context(NONE, &gpu)),
            Err(Error::Allocation)
        );
        assert_eq!(gpu.egl.contexts.get(), [0; 32]);
        let (a, g) = s.create_context(NONE, &gpu).unwrap();
        assert_eq!((a, g), (ContextId(1), 1));
        assert_eq!(
            fail_after(0, || s.create_context(a, &gpu)),
            Err(Error::Allocation)
        );
        assert_eq!(s.create_context(a, &gpu), Ok((ContextId(2), g)));
        assert_eq!(
            fail_after(0, || s.create_surface(854, 480, true, &gpu)),
            Err(Error::Allocation)
        );
        gpu.egl.fail_create.set(true);
        assert_eq!(
            s.create_surface(854, 480, true, &gpu),
            Err(Error::Native(LOST))
        );
        assert_eq!(
            s.create_surface(853, 480, true, &gpu),
            Err(Error::Allocation)
        );
        assert_eq!(window(&mut s, &gpu), SurfaceId(1));
        s.terminate(&gpu).unwrap();
        assert_eq!(gpu.egl.contexts.get(), [0; 32]);
        assert_eq!(gpu.egl.windows.get(), 0);
    }
}

#[test]
fn slots_reuse_never_revives_tokens_even_across_terminate() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    for n in 1..=32 {
        assert_eq!(context(&mut s, &gpu), ContextId(n));
        assert_eq!(window(&mut s, &gpu), SurfaceId(n));
    }
    assert_eq!(s.create_context(NONE, &gpu), Err(Error::Allocation));
    assert_eq!(s.create_surface(1, 1, false, &gpu), Err(Error::Allocation));
    assert_eq!(
        s.create_surface(854, 480, true, &gpu),
        Err(Error::Allocation)
    );
    for n in [32, 3, 21, 1] {
        let old = ContextId(n);
        let lost = SurfaceId(n);
        s.destroy_context(old, false, &gpu).unwrap();
        s.destroy_surface(lost, &gpu).unwrap();
        let a = context(&mut s, &gpu);
        let w = window(&mut s, &gpu);
        s.make_current(a, w, w, &gpu).unwrap();
        assert_eq!(
            gpu.egl.active.get(),
            Native {
                context: a.0,
                slot: n,
                draw: n,
                read: n
            }
        );
        assert_eq!(s.make_current(old, w, w, &gpu), Err(Error::BadContext));
        assert_eq!(s.make_current(a, w, lost, &gpu), Err(Error::BadSurface));
        assert_eq!(s.swap_window(a, w), Some(n));
    }
    s.terminate(&gpu).unwrap();
    s.terminate(&gpu).unwrap();
    assert_eq!(gpu.egl.windows.get(), 0);
    assert_eq!(gpu.egl.contexts.get(), [0; 32]);
    assert_eq!(context(&mut s, &gpu), ContextId(37));
    assert_eq!(window(&mut s, &gpu), SurfaceId(37));
}

#[test]
fn batch_switch_preserves_thread_bindings_and_explicit_release_retires_them() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let a = context(&mut s, &gpu);
    let b = context(&mut s, &gpu);
    let p = s.create_surface(13, 7, false, &gpu).unwrap();
    let w = window(&mut s, &gpu);
    let v = window(&mut s, &gpu);
    assert_eq!(s.select_batch(a, w, p, &gpu), Err(Error::BadSurface));
    assert_eq!(s.make_current(NONE, w, OFF, &gpu), Err(Error::BadSurface));
    s.make_current(a, w, p, &gpu).unwrap();
    let fbo = s.target(a, true, false).unwrap();
    assert_ne!(fbo, 0);
    assert_eq!(s.target(a, false, false), Some(0));
    assert_eq!(s.swap_window(a, w), Some(1));
    assert_eq!(gpu.egl.last.get(), (0, 854, 480));
    let user = s.bind(a, Kind::Framebuffer, 77, 0x8d40, 0, OK).unwrap();
    s.make_current(a, p, w, &gpu).unwrap();
    assert_eq!(gpu.egl.last.get(), (user, 13, 7));
    assert_eq!(s.target(a, true, false), Some(user));
    assert_eq!(s.target(a, false, true), Some(fbo));
    assert_eq!(s.target(a, true, true), Some(0));
    assert_eq!(s.swap_window(a, w), None);
    s.select_batch(NONE, OFF, OFF, &gpu).unwrap();
    assert_eq!(s.make_current(b, v, w, &gpu), Err(Error::Native(0x3002)));
    assert_eq!(s.make_current(a, v, v, &gpu), Err(Error::Native(0x3002)));
    s.make_current(b, v, v, &gpu).unwrap();
    assert_eq!(s.target(a, false, false), None);
    assert_eq!(s.select_batch(a, w, p, &gpu), Err(Error::BadSurface));
    gpu.egl.fail_bind.set(Some(Activation::Batch));
    assert_eq!(s.select_batch(a, p, w, &gpu), Err(Error::Native(LOST)));
    assert_eq!(s.swap_window(b, v), Some(2));
    s.select_batch(a, p, w, &gpu).unwrap();
    assert_eq!(s.target(a, false, false), Some(user));
    gpu.egl.fail_bind.set(Some(Activation::Explicit));
    assert_eq!(
        s.make_current(NONE, OFF, OFF, &gpu),
        Err(Error::Native(LOST))
    );
    assert_eq!(s.target(a, false, true), Some(fbo));
    s.make_current(NONE, OFF, OFF, &gpu).unwrap();
    assert_eq!(s.select_batch(a, p, w, &gpu), Err(Error::BadSurface));
    s.select_batch(b, v, v, &gpu).unwrap();
    s.destroy_surface(v, &gpu).unwrap();
    assert_eq!(s.select_batch(b, v, v, &gpu), Err(Error::BadSurface));
    assert_eq!(s.swap_window(b, v), None);
    s.terminate(&gpu).unwrap();
}

#[test]
fn failed_read_side_or_final_bind_preserves_both_live_owners() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let a = context(&mut s, &gpu);
    let b = context(&mut s, &gpu);
    let p = s.create_surface(5, 7, false, &gpu).unwrap();
    let q = s.create_surface(6, 8, false, &gpu).unwrap();
    s.make_current(a, p, q, &gpu).unwrap();
    let draw = s.target(a, false, false).unwrap();
    let read = s.target(a, true, false).unwrap();
    assert_ne!(draw, read);
    let before = gpu.egl.active.get();
    gpu.paint(read, [50, 100]);
    for n in 1..=4 {
        gpu.paint(draw, [n, n + 20]);
        let err = match n {
            1 => {
                gpu.fail_read.set(gpu.reads.get() + 2);
                Error::Native(LOST)
            }
            2 => {
                gpu.egl.fail_bind.set(Some(Activation::Explicit));
                Error::Native(LOST)
            }
            3 => {
                gpu.fail_load.set(gpu.loads.get() + 2);
                Error::Allocation
            }
            _ => {
                gpu.egl.fail_finish.set(true);
                Error::Allocation
            }
        };
        assert_eq!(s.make_current(b, q, p, &gpu), Err(err));
        assert_eq!(gpu.egl.active.get(), before);
        assert_eq!(gpu.egl.last.get(), (draw, 5, 7));
        assert_eq!(gpu.counts(), (2, 2));
        assert_eq!(s.target(a, false, false), Some(draw));
        assert_eq!(s.target(a, true, false), Some(read));
        assert_eq!(s.select_batch(b, q, p, &gpu), Err(Error::BadSurface));
    }
    gpu.paint(draw, [70, 71]);
    s.make_current(b, q, p, &gpu).unwrap();
    assert_eq!(gpu.reads.get(), 10);
    assert_eq!(gpu.pixels(s.target(b, true, false).unwrap()), [70, 71]);
    assert_eq!(gpu.pixels(s.target(b, false, false).unwrap()), [50, 100]);
    assert_eq!(s.select_batch(a, p, q, &gpu), Err(Error::BadSurface));
    s.terminate(&gpu).unwrap();
    assert_eq!(gpu.counts(), (0, 0));
}

#[test]
fn lost_restore_requires_reselection_and_failed_close_keeps_handles_live() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let a = context(&mut s, &gpu);
    let b = context(&mut s, &gpu);
    let p = s.create_surface(1, 1, false, &gpu).unwrap();
    s.make_current(a, p, p, &gpu).unwrap();
    let fbo = s.target(a, false, false).unwrap();
    gpu.egl.fail_finish.set(true);
    gpu.egl.fail_bind.set(Some(Activation::Restore));
    assert_eq!(s.make_current(b, p, p, &gpu), Err(Error::Allocation));
    assert_eq!(gpu.egl.active.get(), Native::default());
    assert_eq!(s.target(a, false, false), None);
    s.select_batch(a, p, p, &gpu).unwrap();
    gpu.egl.fail_bind.set(Some(Activation::Close));
    assert_eq!(s.destroy_context(b, false, &gpu), Err(Error::Native(LOST)));
    assert_eq!(s.target(a, false, false), Some(fbo));
    s.bind_buffer(b, 16, 2, 101).unwrap();
    gpu.egl.fail_bind.set(Some(Activation::Close));
    s.terminate(&gpu).unwrap();
    assert_eq!(gpu.egl.released.get(), 0);
    assert_eq!(gpu.counts(), (0, 0));
    assert_eq!(gpu.egl.contexts.get(), [0; 32]);
}

#[test]
fn mixed_saved_and_gpu_targets_retry_from_their_respective_owners() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let a = context(&mut s, &gpu);
    let b = context(&mut s, &gpu);
    let c = context(&mut s, &gpu);
    let p = s.create_surface(8, 8, false, &gpu).unwrap();
    let q = s.create_surface(2, 2, false, &gpu).unwrap();
    s.make_current(c, p, p, &gpu).unwrap();
    let cached = s.target(c, false, false).unwrap();
    s.make_current(b, q, q, &gpu).unwrap();
    gpu.paint(s.target(b, false, false).unwrap(), [50, 51]);
    s.make_current(a, p, p, &gpu).unwrap();
    let live = s.target(a, false, false).unwrap();
    gpu.paint(live, [11, 12]);
    s.destroy_context(b, false, &gpu).unwrap();
    assert_eq!(s.target(a, false, false), Some(live));
    assert_eq!(gpu.counts(), (2, 2));
    for finish in [false, true] {
        if finish {
            gpu.egl.fail_finish.set(true);
        } else {
            gpu.fail_load.set(gpu.loads.get() + 2);
        }
        assert_eq!(s.make_current(c, p, q, &gpu), Err(Error::Allocation));
        assert_eq!(s.target(a, false, false), Some(live));
        assert_eq!(gpu.counts(), (2, 2));
    }
    gpu.paint(live, [21, 22]);
    s.make_current(c, p, q, &gpu).unwrap();
    assert_eq!(s.target(c, false, false), Some(cached));
    assert_eq!(gpu.pixels(cached), [21, 22]);
    assert_eq!(gpu.pixels(s.target(c, true, false).unwrap()), [50, 51]);
    s.terminate(&gpu).unwrap();
    assert_eq!(gpu.counts(), (0, 0));
}

#[test]
fn interleaved_threads_follow_independent_bindings_and_surface_contents() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let a = context(&mut s, &gpu);
    let contexts = [
        a,
        s.create_context(a, &gpu).unwrap().0,
        context(&mut s, &gpu),
        context(&mut s, &gpu),
    ];
    let targets: [_; 6] =
        std::array::from_fn(|i| s.create_surface(2 + i as u32, 3, false, &gpu).unwrap());
    // The oracle has no native slots or group-specific backings. Each
    // virtual client thread owns a triple and each surface one pixel pair.
    let mut threads = [None; 3];
    let mut pixels = [[0; 2]; 6];
    let mut seed = 739_u32;
    for step in 0..20_000 {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        let t = (seed >> 16) as usize % threads.len();
        let (old, draw, read) =
            threads[t].map_or((NONE, OFF, OFF), |(c, d, r)| (c, targets[d], targets[r]));
        s.select_batch(old, draw, read, &gpu).unwrap();
        if seed.is_multiple_of(11) {
            s.make_current(NONE, OFF, OFF, &gpu).unwrap();
            threads[t] = None;
            continue;
        }
        let c = contexts[(seed >> 8) as usize % contexts.len()];
        let d = (seed >> 20) as usize % targets.len();
        let r = (seed >> 11) as usize % targets.len();
        let busy = threads.iter().enumerate().any(|(i, entry)| {
            i != t
                && entry.is_some_and(|(owner, x, y)| {
                    owner == c || [x, y].contains(&d) || [x, y].contains(&r)
                })
        });
        let fail = !busy && seed.is_multiple_of(7);
        gpu.egl.fail_finish.set(fail);
        let result = s.make_current(c, targets[d], targets[r], &gpu);
        if busy || fail {
            assert_eq!(
                result,
                Err(if busy {
                    Error::Native(0x3002)
                } else {
                    Error::Allocation
                })
            );
        } else {
            result.unwrap();
            threads[t] = Some((c, d, r));
        }
        if let Some((owner, x, y)) = threads[t] {
            let write = s.target(owner, false, false).unwrap();
            let read = s.target(owner, true, false).unwrap();
            assert_eq!(gpu.pixels(write), pixels[x], "draw at {step}");
            assert_eq!(gpu.pixels(read), pixels[y], "read at {step}");
            pixels[x] = [seed as u8, (seed >> 24) as u8];
            gpu.paint(write, pixels[x]);
        } else {
            assert_eq!(gpu.egl.active.get(), Native::default());
        }
    }
    s.terminate(&gpu).unwrap();
    assert_eq!(gpu.counts(), (0, 0));
}
