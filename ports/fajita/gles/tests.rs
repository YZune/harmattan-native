// SPDX-License-Identifier: GPL-2.0-or-later
use super::objects::{ContextId, Error, Failure, Kind::*, Store};
use std::collections::HashMap;

#[path = "display_tests.rs"]
mod display;
#[path = "image_tests.rs"]
mod images;
#[path = "pbuffer_tests.rs"]
pub(crate) mod pbuffers;
#[path = "pixel_tests.rs"]
mod pixels;
#[path = "protocol_tests.rs"]
mod protocol;
#[path = "uniform_tests.rs"]
mod uniforms;
#[path = "vertex_tests.rs"]
mod vertices;

const A: ContextId = ContextId(71);
const B: ContextId = ContextId(72);
const C: ContextId = ContextId(73);
const NONE: ContextId = ContextId(0);
const TEX: u32 = 0x0de1;
const CUBE: u32 = 0x8513;
const RB: u32 = 0x8d41;
const OK: Failure = Failure {
    object: false,
    slot: false,
};

fn setup() -> Store {
    let mut s = Store::new();
    s.open(A, NONE).unwrap();
    s.open(B, A).unwrap();
    s.open(C, NONE).unwrap();
    s
}

#[test]
fn generation_is_not_creation_and_does_not_reuse_reserved_names() {
    let mut s = setup();
    for k in [Texture, Renderbuffer, Framebuffer] {
        s.bind(A, k, 2, TEX, 0, OK).unwrap();
        let mut names = [0; 3];
        s.generate(A, k, 3, |i, n| names[i] = n).unwrap();
        assert_eq!(names, [1, 3, 4]);
        assert_eq!(s.real(A, k, 1), None);
        assert_eq!(s.delete(A, k, 3), None);
        assert_eq!(s.stats(A, k).unwrap()[..2], [3, 3]);
        let real = s.bind(A, k, 1, TEX, 0, OK).unwrap();
        assert_eq!(s.real(A, k, 1), Some(real));
        assert_eq!(
            s.real(B, k, 1),
            if k == Framebuffer { None } else { Some(real) }
        );
        assert_eq!(s.real(C, k, 1), None);
        assert_eq!(s.visible(A, k, 0x7f00_0001), Some(0));
    }
}

#[test]
fn invalid_contexts_and_last_owner() {
    let mut s = setup();
    assert_eq!(s.open(A, NONE), Err(Error::Invalid));
    assert_eq!(s.open(NONE, A), Err(Error::Invalid));
    assert_eq!(s.open(ContextId(5), ContextId(99)), Err(Error::Invalid));
    let real = s.bind(A, Texture, 7, TEX, 0, OK).unwrap();
    s.close(A, false, &pbuffers::Gpu::default(), |_| {
        panic!("unexpected buffer")
    })
    .unwrap();
    assert_eq!(s.real(B, Texture, 7), Some(real));
    assert!(
        s.close(A, false, &pbuffers::Gpu::default(), |_| panic!(
            "unexpected buffer"
        ))
        .is_err()
    );
    assert!(s.bind(A, Texture, 8, TEX, 0, OK).is_err());
    s.close(B, false, &pbuffers::Gpu::default(), |_| {
        panic!("unexpected buffer")
    })
    .unwrap();
    s.open(A, NONE).unwrap();
    assert_eq!(s.real(A, Texture, 7), None);
    assert_ne!(s.bind(A, Texture, 7, TEX, 0, OK).unwrap(), real);
}

#[test]
fn slot_oom_is_atomic_for_generated_and_implicit_names() {
    let mut s = setup();
    s.generate(A, Texture, 1, |_, n| assert_eq!(n, 1)).unwrap();
    for u in 0..8 {
        s.bind(A, Texture, 9, TEX, u, OK).unwrap();
    }
    let before = s.stats(A, Texture).unwrap();
    for name in [1, 2] {
        let fault = Failure { slot: true, ..OK };
        assert_eq!(
            s.bind(A, Texture, name, TEX, 8, fault),
            Err(Error::NoMemory)
        );
        assert_eq!(s.stats(A, Texture).unwrap(), before);
        assert_eq!(s.real(A, Texture, name), None);
    }
    let fail = Failure { object: true, ..OK };
    for k in [Texture, Renderbuffer, Framebuffer] {
        assert_eq!(s.bind(A, k, 100, TEX, 0, fail), Err(Error::NoMemory));
        assert_eq!(s.real(A, k, 100), None);
    }
    assert_eq!(s.bind(A, Texture, 9, CUBE, 8, OK), Err(Error::Invalid));
    assert_eq!(s.stats(A, Texture).unwrap(), before);
    s.bind(A, Texture, 1, TEX, 8, OK).unwrap();
    assert_eq!(s.stats(A, Texture).unwrap()[4], 9);
    s.delete(A, Texture, 9);
    s.delete(A, Texture, 1);
    assert_eq!(s.stats(A, Texture).unwrap(), [0; 6]);
}

#[test]
fn deleted_objects_keep_noncurrent_attachments_until_the_last_reference() {
    let mut s = setup();
    for (kind, target) in [(Texture, TEX), (Renderbuffer, RB)] {
        let old = s.bind(A, kind, 3, target, 0, OK).unwrap();
        s.bind(B, kind, 3, target, 0, OK).unwrap();
        s.bind(A, Framebuffer, 4, 0, 0, OK).unwrap();
        for slot in [1, 2] {
            s.attach(A, kind, 3, slot, target, 0).unwrap();
        }
        s.bind(A, Framebuffer, 5, 0, 0, OK).unwrap();
        s.attach(A, kind, 3, 0, target, 0).unwrap();
        assert_eq!(s.delete(A, kind, 3), Some(old));
        let new = s.bind(A, kind, 3, target, 0, OK).unwrap();
        assert_ne!(new, old);
        s.bind(B, kind, 0, target, 0, OK).unwrap();
        assert_eq!(s.visible(B, kind, old), Some(3));
        assert_eq!(s.stats(A, kind).unwrap()[..2], [1, 2]);
        s.bind(A, Framebuffer, 4, 0, 0, OK).unwrap();
        s.attach(A, kind, 3, 1, target, 0).unwrap();
        s.attach(A, kind, 3, 2, 0, 0).unwrap(); // wrong target must not release slot 2
        s.attach(A, kind, 0, u32::MAX, target, 0).unwrap();
        assert!(s.attach(A, kind, 999, 2, target, 0).is_err());
        assert_eq!(s.visible(A, kind, old), Some(3));
        s.attach(A, kind, 0, 2, target, 0).unwrap();
        assert_eq!(s.visible(A, kind, old), Some(0));
        assert_eq!(s.current(A).unwrap().0, 4);
        s.delete(A, Framebuffer, 5);
        assert_eq!(s.current(A).unwrap().0, 4);
        s.delete(A, Framebuffer, 4);
        assert_eq!(s.current(A), None);
        s.delete(A, kind, 3);
        assert_eq!(s.stats(A, kind).unwrap()[..4], [0; 4]);
    }
}

#[test]
fn cube_face_and_context_teardown() {
    let mut s = setup();
    let cube = s.bind(A, Texture, 1, CUBE, 0, OK).unwrap();
    s.bind(B, Framebuffer, 1, 0, 0, OK).unwrap();
    s.attach(B, Texture, 1, 0, 0x851a, 0).unwrap();
    s.delete(A, Texture, 1);
    s.bind(A, Texture, 2, TEX, 0, OK).unwrap();
    s.attach(B, Texture, 2, 0, TEX, 1).unwrap();
    assert_eq!(s.visible(A, Texture, cube), Some(1));
    s.close(B, false, &pbuffers::Gpu::default(), |_| {
        panic!("unexpected buffer")
    })
    .unwrap();
    assert_eq!(s.visible(A, Texture, cube), Some(0));
}

// Independent oracle: use maps of public names and per-unit bindings,
// recomputing the reachable set after every operation. Seeded for replay.
#[test]
fn randomized_name_reuse_and_rebinding() {
    let mut s = setup();
    let mut state = 0x6d17a9b1u32;
    let mut live = HashMap::new();
    let mut units = [[None; 8]; 2];
    let mut old = Vec::new();
    for step in 0..100_000 {
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        let which = state as usize & 1;
        let id = [A, B][which];
        let unit = (state as usize >> 1) & 7;
        let name = 1 + ((state >> 4) % 13);
        match (state >> 16) % 8 {
            0 | 1 => {
                let removed = live.remove(&name);
                assert_eq!(s.delete(id, Texture, name), removed);
                if let Some(real) = removed {
                    old.push((name, real));
                    for slot in &mut units[which] {
                        if *slot == Some(real) {
                            *slot = None;
                        }
                    }
                }
            }
            2 => {
                s.bind(id, Texture, 0, TEX, unit as u32, OK).unwrap();
                units[which][unit] = None;
            }
            3 if which == 1 => {
                s.close(B, false, &pbuffers::Gpu::default(), |_| {
                    panic!("unexpected buffer")
                })
                .unwrap();
                s.open(B, A).unwrap();
                units[1] = [None; 8];
            }
            _ => {
                let real = s.bind(id, Texture, name, TEX, unit as u32, OK).unwrap();
                assert_eq!(*live.entry(name).or_insert(real), real);
                assert!(old.iter().all(|&(_, r)| r != real));
                units[which][unit] = Some(real);
            }
        }
        old.retain(|&(n, r)| {
            let keep = units.iter().any(|slots| slots.contains(&Some(r)));
            assert_eq!(
                s.visible(A, Texture, r),
                Some(if keep { n } else { 0 }),
                "step {step}"
            );
            keep
        });
        let stats = s.stats(id, Texture).unwrap();
        assert_eq!(
            (stats[0] as usize, stats[1] as usize, stats[4] as usize),
            (
                live.len(),
                live.len() + old.len(),
                units[which].iter().flatten().count()
            ),
            "step {step}"
        );
        assert_eq!(s.real(A, Texture, name), live.get(&name).copied());
        assert_eq!(s.real(C, Texture, name), None);
    }
}

#[test]
fn vbo_retained_by_attribute_after_name_reuse() {
    let mut s = setup();
    let mut deleted = Vec::new();
    s.bind_buffer(A, 16, 7, 10).unwrap();
    s.bind_buffer(A, 17, 7, 10).unwrap();
    vertices::point(&mut s, A, 15, 10);
    assert_eq!(s.bind_buffer(A, 15, 0, 90), Err(Error::Invalid));
    s.bind_buffer(B, 16, 7, 10).unwrap();
    vertices::point(&mut s, B, 2, 10);
    s.bind_buffer(B, 16, 0, 0).unwrap();
    assert_eq!(
        s.delete_buffer(A, 7),
        Some((1 << 15) | (1 << 16) | (1 << 17))
    );
    s.reap_buffers(A, |r| deleted.push(r)).unwrap();
    assert_eq!(s.buffer_real(A, 7), None);
    assert_eq!(s.bound_name(B, 2), Some(7));
    assert!(s.bind_buffer(A, 16, 7, 10).is_err());
    s.bind_buffer(A, 16, 7, 11).unwrap();
    assert_eq!(s.buffer_real(B, 7), Some(11));
    assert_eq!(s.bound(B, 2), Some(10));
    assert_eq!(s.buffer_real(C, 7), None);
    assert!(deleted.is_empty());
    vertices::point(&mut s, B, 2, 0);
    s.reap_buffers(B, |r| deleted.push(r)).unwrap();
    s.close(A, false, &pbuffers::Gpu::default(), |r| deleted.push(r))
        .unwrap();
    assert_eq!(deleted, [10]);
    s.close(B, false, &pbuffers::Gpu::default(), |r| deleted.push(r))
        .unwrap();
    assert_eq!(deleted, [10, 11]);
    assert_eq!(s.buffer_stats(), [0; 3]);
}

#[test]
fn ebo_shadow_rollback_odd_offsets_and_bounds() {
    let mut s = setup();
    s.bind_buffer(A, 17, 1, 9).unwrap();
    s.bind_buffer(B, 17, 1, 9).unwrap();
    let input = [9u8, 0x00, 0x01, 0x08, 0x00];
    assert_eq!(
        s.upload(A, 17, 5, |b| b.copy_from_slice(&input), || 0),
        Ok(0)
    );
    assert_eq!(s.upload(A, 17, 7, |b| b.fill(8), || 0x0505), Ok(0x0505));
    assert_eq!(s.buffer_stats(), [1, 5, 1]);
    assert_eq!(s.vertices(B, 1, 2, 2), Some(257));
    assert_eq!(s.vertices(A, 0, 5, 1), Some(10));
    assert_eq!(s.vertices(A, 0, 0, 1), None);
    assert_eq!(s.vertices(A, 1, 3, 2), None);
    assert_eq!(s.vertices(A, 0, 1, 4), None);
    assert_eq!(s.vertices(A, usize::MAX, 1, 2), None);
    assert_eq!(s.vertices(A, 1, usize::MAX, 2), None);
    assert!(s.patch(B, 17, 4, 2, |_| panic!()).is_err());
    assert!(s.patch(A, 17, usize::MAX, 1, |_| panic!()).is_err());
    s.patch(B, 17, 3, 2, |b| b.fill(0xff)).unwrap();
    assert_eq!(s.vertices(A, 1, 2, 2), Some(65536));
    s.delete_buffer(A, 1);
    s.bind_buffer(A, 17, 1, 11).unwrap();
    assert_eq!(s.vertices(A, 1, 2, 2), None);
    assert_eq!(s.vertices(B, 1, 2, 2), Some(65536));
    s.close(B, false, &pbuffers::Gpu::default(), |r| assert_eq!(r, 9))
        .unwrap();
    assert_eq!(s.buffer_stats(), [1, 0, 1]);
    assert_eq!(
        s.upload(A, 17, usize::MAX, |_| panic!(), || panic!()),
        Err(Error::NoMemory)
    );
}

// Return null from a real allocation in this test thread. This covers
// try_reserve paths that the device's named fault points cannot reach.
mod allocation {
    use super::*;
    use std::alloc::{GlobalAlloc, Layout, System};
    use std::cell::Cell;
    use std::ptr;

    thread_local! {
        static BUDGET: Cell<Option<usize>> = const { Cell::new(None) };
    }

    #[global_allocator]
    static HEAP: TestHeap = TestHeap;
    struct TestHeap;

    // SAFETY: use the system allocator unchanged except for one permitted
    // null return. The constant thread-local Cell never allocates or logs.
    unsafe impl GlobalAlloc for TestHeap {
        unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
            if BUDGET.with(|v| {
                let remaining = v.get();
                v.set(remaining.and_then(|n| n.checked_sub(1)));
                remaining == Some(0)
            }) {
                return ptr::null_mut();
            }
            // SAFETY: forward the caller's valid, nonzero layout unchanged.
            unsafe { System.alloc(layout) }
        }

        unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
            // SAFETY: every successful allocation came from System.
            unsafe { System.dealloc(ptr, layout) }
        }
    }

    pub(super) fn fail_after<T>(successful: usize, operation: impl FnOnce() -> T) -> T {
        BUDGET.set(Some(successful));
        let result = operation();
        assert_eq!(
            BUDGET.replace(None),
            None,
            "allocation failure was not reached"
        );
        result
    }

    #[test]
    fn no_partial_context_name_or_binding_on_null_allocation() {
        for budget in [0, 1] {
            let mut s = Store::new();
            assert_eq!(fail_after(budget, || s.open(A, NONE)), Err(Error::NoMemory));
            s.open(A, NONE).unwrap();
            assert_eq!(fail_after(0, || s.open(B, A)), Err(Error::NoMemory));
            s.open(B, A).unwrap();
            assert_eq!(
                fail_after(budget, || s.bind(A, Texture, 7, TEX, 0, OK)),
                Err(Error::NoMemory)
            );
            assert_eq!(s.stats(A, Texture).unwrap(), [0; 6]);
            assert_eq!(s.real(B, Texture, 7), None);
            assert_eq!(
                fail_after(0, || s.generate(A, Texture, 64, |_, _| panic!())),
                Err(Error::NoMemory)
            );
            s.generate(B, Texture, 1, |_, n| assert_eq!(n, 1)).unwrap();
            assert_eq!(
                fail_after(0, || s.bind(A, Texture, 1, TEX, 0, OK)),
                Err(Error::NoMemory)
            );
            assert_eq!(s.real(B, Texture, 1), None);
            let r = s.bind(A, Texture, 1, TEX, 0, OK).unwrap();
            assert_eq!(s.real(B, Texture, 1), Some(r));
        }
    }

    #[test]
    fn null_shadow_allocation_preserves_bytes_and_skips_mesa() {
        let mut s = setup();
        assert_eq!(
            fail_after(0, || s.bind_buffer(A, 17, 1, 71)),
            Err(Error::NoMemory)
        );
        assert_eq!(s.bound(A, 17), None);
        s.bind_buffer(A, 17, 1, 71).unwrap();
        s.upload(A, 17, 2, |b| b.fill(4), || 0).unwrap();
        assert_eq!(
            fail_after(0, || s.upload(A, 17, 2048, |_| panic!(), || panic!())),
            Err(Error::NoMemory)
        );
        assert_eq!(s.vertices(A, 0, 2, 1), Some(5));
        assert_eq!(s.buffer_stats(), [1, 2, 1]);
        s.upload(A, 17, 2, |b| b.fill(9), || 0).unwrap();
        assert_eq!(s.vertices(A, 0, 2, 1), Some(10));
    }
}

#[test]
fn full_size_generation_without_partial_batches() {
    let mut s = setup();
    for (start, id) in [(1, A), (65537, B)] {
        s.generate(id, Texture, 65536, |i, n| assert_eq!(n, start + i as u32))
            .unwrap();
    }
    assert_eq!(s.stats(A, Texture).unwrap()[..3], [131072; 3]);
    assert_eq!(s.real(A, Texture, 65537), None);
    let r = s.bind(B, Texture, 65537, TEX, 0, OK).unwrap();
    assert_eq!(s.real(A, Texture, 65537), Some(r));
    assert_eq!(s.real(C, Texture, 65537), None);
}

#[test]
fn buffer_release_matches_reachable_bindings() {
    // Model GL references independently of the worker's vector and release
    // callbacks. In particular, attributes can outlive both the array binding
    // and the original app name in a different context.
    use std::collections::HashSet;
    let mut s = setup();
    let mut names = HashMap::new();
    let mut refs = [[0; 18]; 2];
    let mut allocated = HashSet::new();
    let mut next = 1;
    let mut seed = 0x172bc18au32;
    for step in 0..20_000 {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        let which = (seed & 1) as usize;
        let id = [A, B][which];
        let name = 1 + (seed >> 1) % 11;
        let slot = 16 + ((seed >> 10) & 1) as usize;
        let ctx = &mut refs[which];
        match (seed >> 16) % 8 {
            0 | 1 => {
                let expected = names.remove(&name).map(|real| {
                    let mut mask = 0;
                    for (k, current) in ctx.iter_mut().enumerate() {
                        if *current == real {
                            *current = 0;
                            mask |= 1 << k;
                        }
                    }
                    mask
                });
                assert_eq!(s.delete_buffer(id, name), expected);
            }
            2 => {
                ctx[slot] = 0;
                s.bind_buffer(id, slot, 0, 0).unwrap();
            }
            3 | 4 => {
                let attr = (seed >> 22) as usize % 16;
                ctx[attr] = ctx[16];
                vertices::point(&mut s, id, attr, ctx[attr]);
            }
            _ => {
                let real = *names.entry(name).or_insert_with(|| {
                    next += 1;
                    assert!(allocated.insert(next));
                    next
                });
                ctx[slot] = real;
                s.bind_buffer(id, slot, name, real).unwrap();
            }
        }
        s.reap_buffers(id, |r| assert!(allocated.remove(&r)))
            .unwrap();
        let reachable: HashSet<_> = names
            .values()
            .chain(refs.iter().flatten())
            .copied()
            .filter(|&n| n != 0)
            .collect();
        assert_eq!(allocated, reachable, "step {step}");
        assert_eq!(s.buffer_stats()[0] as usize, allocated.len());
    }
    for id in [B, A] {
        s.close(id, false, &pbuffers::Gpu::default(), |r| {
            assert!(allocated.remove(&r))
        })
        .unwrap();
    }
    assert!(allocated.is_empty());
}
