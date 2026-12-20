// SPDX-License-Identifier: GPL-2.0-or-later
//! A fake GPU with independently mutable color and packed depth/stencil.
use super::{A, B, C, NONE, allocation::fail_after, setup};
use crate::objects::{ContextId, Store, pbuffers::*};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;

const P: SurfaceId = SurfaceId(10);
const Q: SurfaceId = SurfaceId(20);

#[derive(Default)]
pub(super) struct Gpu {
    // The texture pair and FBO lifetimes are deliberately independent.
    pairs: RefCell<HashMap<u32, (u32, [u8; 2])>>,
    fbos: RefCell<HashMap<u32, (u32, u32)>>,
    fail_read: Cell<u32>,
    fail_upload: Cell<bool>,
    reads: Cell<u32>,
    loads: Cell<u32>,
    temporary: Cell<u32>,
}

impl Gpu {
    fn paint(&self, fbo: u32, pixels: [u8; 2]) {
        let color = self.fbos.borrow()[&fbo].1;
        self.pairs.borrow_mut().get_mut(&color).unwrap().1 = pixels;
    }

    fn pixels(&self, fbo: u32) -> [u8; 2] {
        self.pairs.borrow()[&self.fbos.borrow()[&fbo].1].1
    }

    fn counts(&self) -> (usize, usize) {
        (self.pairs.borrow().len(), self.fbos.borrow().len())
    }
}

impl Driver for Gpu {
    fn fail_allocation(&self, _: bool) -> bool {
        false
    }

    fn capture(&self, t: Target, temporary: bool, out: &mut Planes) -> Result<()> {
        self.reads.set(self.reads.get() + 1);
        if temporary {
            assert!(!self.fbos.borrow().contains_key(&t.fbo));
            self.temporary.set(self.temporary.get() + 1);
        } else {
            assert_eq!(self.fbos.borrow()[&t.fbo], (t.context, t.color));
        }
        let (depth, pixels) = self.pairs.borrow()[&t.color];
        assert_eq!(depth, t.depth);
        assert_eq!(out.color.len(), (t.width * t.height * 4) as usize);
        assert_eq!(out.depth.len(), out.color.len());
        out.color.fill(pixels[0]);
        if self.fail_read.get() == self.reads.get() {
            return Err(Error::Native(0x300e));
        }
        out.depth.fill(pixels[1]);
        Ok(())
    }

    fn load(&self, t: Target, new_pair: bool, new_fbo: bool, data: Option<&Planes>) -> Result<()> {
        self.loads.set(self.loads.get() + 1);
        let mut pairs = self.pairs.borrow_mut();
        if new_pair {
            assert!(pairs.insert(t.color, (t.depth, [0; 2])).is_none());
        }
        let (depth, pixels) = pairs.get_mut(&t.color).unwrap();
        assert_eq!(*depth, t.depth);
        if new_fbo {
            assert!(
                self.fbos
                    .borrow_mut()
                    .insert(t.fbo, (t.context, t.color))
                    .is_none()
            );
        }
        assert_eq!(self.fbos.borrow()[&t.fbo], (t.context, t.color));
        if let Some(data) = data {
            assert_eq!(data.color.len(), (t.width * t.height * 4) as usize);
            assert_eq!(data.depth.len(), data.color.len());
            assert!(data.color.iter().all(|&b| b == data.color[0]));
            assert!(data.depth.iter().all(|&b| b == data.depth[0]));
            pixels[0] = data.color[0];
        }
        if self.fail_upload.replace(false) {
            return Err(Error::Allocation);
        }
        if let Some(data) = data {
            pixels[1] = data.depth[0];
        }
        Ok(())
    }

    fn release(&self, ctx: ContextId, fbo: u32, color: u32, depth: u32) {
        if fbo != 0 {
            assert_eq!(self.fbos.borrow_mut().remove(&fbo).unwrap().0, ctx.0);
        }
        if color != 0 {
            assert!(!self.fbos.borrow().values().any(|t| t.1 == color));
            assert_eq!(self.pairs.borrow_mut().remove(&color).unwrap().0, depth);
        } else {
            assert_eq!(depth, 0);
        }
    }
}

fn scene() -> (Store, Gpu) {
    let mut s = setup();
    s.create_pbuffer(P, 37, 23).unwrap();
    s.create_pbuffer(Q, 8, 4).unwrap();
    (s, Gpu::default())
}

#[test]
fn surface_bounds_closed_handles_and_group_identity() {
    let mut s = Store::new();
    let gpu = Gpu::default();
    let group = s.open(A, NONE).unwrap();
    assert_ne!(group, 0);
    assert_eq!(s.open(B, A).unwrap(), group);
    s.close(A, false, &gpu, |_| unreachable!()).unwrap();
    assert_ne!(s.open(A, NONE).unwrap(), group);
    assert_eq!(s.open(C, B).unwrap(), group);
    assert_eq!(s.create_pbuffer(SurfaceId(0), 1, 1), Err(Error::BadSurface));
    for (w, h) in [(0, 1), (1, 0), (855, 480), (854, 481), (u32::MAX, u32::MAX)] {
        assert_eq!(s.create_pbuffer(P, w, h), Err(Error::Allocation));
    }
    for i in 1..=32 {
        s.create_pbuffer(SurfaceId(i), 854, 480).unwrap();
    }
    assert_eq!(
        s.create_pbuffer(SurfaceId(33), 1, 1),
        Err(Error::Allocation)
    );
    assert_eq!(s.create_pbuffer(P, 1, 1), Err(Error::BadSurface));
    assert_eq!(s.pbuffer_target(NONE, P, &gpu), Err(Error::BadContext));
    s.destroy_pbuffer(P, &gpu).unwrap();
    assert_eq!(s.pbuffer_target(A, P, &gpu), Err(Error::BadSurface));
    assert_eq!(s.destroy_pbuffer(P, &gpu), Err(Error::BadSurface));
    s.create_pbuffer(SurfaceId(33), 1, 1).unwrap();
}

#[test]
fn shared_textures_private_fbos_and_independent_read_surface() {
    let (mut s, gpu) = scene();
    let a = s.pbuffer_target(A, P, &gpu).unwrap();
    gpu.paint(a, [11, 22]);
    // A failed sibling attachment must leave the shared textures live.
    gpu.fail_upload.set(true);
    assert_eq!(s.pbuffer_target(B, P, &gpu), Err(Error::Allocation));
    assert_eq!(gpu.counts(), (1, 1));
    assert_eq!(gpu.pixels(a), [11, 22]);
    let b = s.pbuffer_target(B, P, &gpu).unwrap();
    assert_ne!(a, b);
    assert_eq!(gpu.pixels(b), [11, 22]);
    assert_eq!(gpu.counts(), (1, 2));
    s.retire_pbuffer(B, P, &gpu).unwrap();
    assert_eq!(s.pbuffer_target(A, P, &gpu), Ok(a));
    assert_eq!((gpu.reads.get(), gpu.loads.get()), (0, 3));
    let q = s.pbuffer_target(B, Q, &gpu).unwrap();
    gpu.paint(q, [33, 44]);
    s.close(B, false, &gpu, |_| unreachable!()).unwrap();
    assert_eq!(gpu.counts(), (2, 1));
    assert_eq!(gpu.reads.get(), 0);
    s.close(A, false, &gpu, |_| unreachable!()).unwrap();
    assert_eq!((gpu.reads.get(), gpu.temporary.get()), (2, 1));
    assert_eq!(gpu.counts(), (0, 0));
    assert_eq!(gpu.pixels(s.pbuffer_target(C, Q, &gpu).unwrap()), [33, 44]);
    assert_eq!(gpu.pixels(s.pbuffer_target(C, P, &gpu).unwrap()), [11, 22]);
    s.destroy_pbuffer(P, &gpu).unwrap();
    s.close(C, true, &gpu, |_| unreachable!()).unwrap();
    assert_eq!(gpu.counts(), (0, 0));
    assert_eq!(gpu.reads.get(), 2);
}

#[test]
fn failed_second_capture_preserves_entire_group_and_buffers() {
    let (mut s, gpu) = scene();
    let p = s.pbuffer_target(C, P, &gpu).unwrap();
    let q = s.pbuffer_target(C, Q, &gpu).unwrap();
    s.bind_buffer(C, 16, 42, 99).unwrap();
    gpu.paint(p, [1, 2]);
    gpu.paint(q, [3, 4]);
    gpu.fail_read.set(2);
    assert_eq!(
        s.close(C, false, &gpu, |_| unreachable!()),
        Err(Error::Native(0x300e))
    );
    assert_eq!(s.bound(C, 16), Some(99));
    assert_eq!(gpu.counts(), (2, 2));
    // No re-upload from a partially committed first snapshot.
    assert_eq!(s.pbuffer_target(C, P, &gpu), Ok(p));
    assert_eq!(s.pbuffer_target(C, Q, &gpu), Ok(q));
    assert_eq!(gpu.loads.get(), 2);
    gpu.paint(p, [5, 6]);
    let mut released = Vec::new();
    s.close(C, false, &gpu, |r| released.push(r)).unwrap();
    assert_eq!(released, [99]);
    assert_eq!(gpu.reads.get(), 4);
    assert_eq!(gpu.pixels(s.pbuffer_target(A, P, &gpu).unwrap()), [5, 6]);
    assert_eq!(gpu.pixels(s.pbuffer_target(A, Q, &gpu).unwrap()), [3, 4]);
}

#[test]
fn partial_upload_never_replaces_authoritative_pair() {
    let (mut s, gpu) = scene();
    let a = s.pbuffer_target(A, P, &gpu).unwrap();
    let mut pixels = [21, 22];
    gpu.paint(a, pixels);
    for (dest, expected) in [(C, (1, 1)), (B, (2, 2)), (C, (2, 3))] {
        let loads = gpu.loads.get();
        gpu.fail_upload.set(true);
        assert_eq!(s.pbuffer_target(dest, P, &gpu), Err(Error::Allocation));
        assert_eq!(gpu.counts(), expected);
        let reads = gpu.reads.get();
        let f = s.pbuffer_target(dest, P, &gpu).unwrap();
        assert_eq!(gpu.reads.get(), reads);
        assert_eq!(gpu.loads.get(), loads + 2);
        assert_eq!(gpu.pixels(f), pixels);
        // On reuse a partial load would mix new color with stale depth.
        pixels = [pixels[0] + 1, pixels[1] + 1];
        gpu.paint(f, pixels);
    }
    s.destroy_pbuffer(P, &gpu).unwrap();
    assert_eq!(gpu.counts(), (0, 0));
}

#[test]
fn real_allocation_failures_leave_no_half_pair() {
    for n in 0..2 {
        let mut s = setup();
        let gpu = Gpu::default();
        assert_eq!(
            fail_after(0, || s.create_pbuffer(P, 1, 1)),
            Err(Error::Allocation)
        );
        s.create_pbuffer(P, 1, 1).unwrap();
        assert_eq!(
            fail_after(n, || s.pbuffer_target(A, P, &gpu)),
            Err(Error::Allocation)
        );
        assert_eq!(gpu.counts(), (0, 0));
        let a = s.pbuffer_target(A, P, &gpu).unwrap();
        gpu.paint(a, [88, 44]);
        assert_eq!(
            fail_after(n, || s.retire_pbuffer(C, P, &gpu)),
            Err(Error::Allocation)
        );
        assert_eq!(gpu.reads.get(), 0);
        assert_eq!(s.pbuffer_target(A, P, &gpu), Ok(a));
        assert_eq!(gpu.pixels(s.pbuffer_target(C, P, &gpu).unwrap()), [88, 44]);
    }
}

#[test]
fn alternating_owners_preserve_each_surface_and_release_exactly_once() {
    let (mut s, gpu) = scene();
    let mut state = 1701_u32;
    let mut expected = [[0; 2]; 2];
    for step in 0..10000 {
        state = state.wrapping_mul(1664525).wrapping_add(1013904223);
        let ctx = [A, B, C][(state >> 16) as usize % 3];
        let k = (state >> 31) as usize;
        let id = [P, Q][k];
        let f = s.pbuffer_target(ctx, id, &gpu).unwrap();
        assert_eq!(gpu.pixels(f), expected[k], "step {step}");
        expected[k] = [state as u8, (state >> 8) as u8];
        gpu.paint(f, expected[k]);
        if step % 43 == 0 {
            s.close(ctx, false, &gpu, |_| unreachable!()).unwrap();
            s.open(
                ctx,
                match ctx {
                    A => B,
                    B => A,
                    _ => NONE,
                },
            )
            .unwrap();
        }
        if step % 113 == 0 {
            s.destroy_pbuffer(id, &gpu).unwrap();
            s.create_pbuffer(id, 4, 3).unwrap();
            expected[k] = [0; 2];
        }
    }
    for id in [A, B, C] {
        s.close(id, false, &gpu, |_| unreachable!()).unwrap();
    }
    assert_eq!(gpu.counts(), (0, 0));
}
