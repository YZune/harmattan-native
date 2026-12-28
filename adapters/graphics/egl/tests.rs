// SPDX-License-Identifier: GPL-2.0-or-later
use super::display::*;
use super::images::{DROP, FREE_PIXMAP, Image, KEEP};
use std::cell::RefCell;

#[derive(Default)]
struct Worker {
    next: u32,
    groups: Vec<(u32, u32)>,
    calls: Vec<Call>,
    reject: Option<u32>,
}

#[derive(Debug, PartialEq, Eq)]
enum Call {
    Create(u32),
    Allocate(u32, u32, u32),
    Bind(u32, u32, u32),
    Close(u32, bool),
    Free(u32),
}

thread_local! { static WORKER: RefCell<Worker> = RefCell::default(); }

fn submit(call: Call, error: &mut u32, success: impl FnOnce(&mut Worker)) -> i32 {
    WORKER.with_borrow_mut(|w| {
        w.calls.push(call);
        if let Some(code) = w.reject.take() {
            *error = code;
            0
        } else {
            success(w);
            1
        }
    })
}

extern "C" fn create(share: u32, token: &mut u32, group: &mut u32, error: &mut u32) -> i32 {
    submit(Call::Create(share), error, |w| {
        w.next += 1;
        *token = w.next;
        *group = w
            .groups
            .iter()
            .find(|x| x.0 == share)
            .map_or(w.next, |x| x.1);
        w.groups.push((*token, *group));
    })
}
extern "C" fn allocate(
    width: u32,
    height: u32,
    window: u32,
    token: &mut u32,
    error: &mut u32,
) -> i32 {
    submit(Call::Allocate(width, height, window), error, |w| {
        w.next += 1;
        *token = w.next;
    })
}
extern "C" fn bind(c: u32, d: u32, r: u32, error: &mut u32) -> i32 {
    submit(Call::Bind(c, d, r), error, |_| {})
}
extern "C" fn free(token: u32, error: &mut u32) -> i32 {
    submit(Call::Free(token), error, |_| {})
}
extern "C" fn close(token: u32, last: bool, error: &mut u32) -> i32 {
    submit(Call::Close(token, last), error, |w| {
        w.groups.retain(|v| v.0 != token)
    })
}

const OPS: Driver = Driver {
    create_context: create,
    create_surface: allocate,
    destroy_context: close,
    destroy_surface: free,
    make_current: bind,
};
fn open() -> Display {
    WORKER.with_borrow_mut(|w| *w = Worker::default());
    let mut d = Display::default();
    d.initialize();
    d
}
fn reject(code: u32) {
    WORKER.with_borrow_mut(|w| w.reject = Some(code));
}
fn calls() -> Vec<Call> {
    WORKER.with_borrow_mut(|w| std::mem::take(&mut w.calls))
}
fn context(d: &mut Display, share: u32) -> u32 {
    d.create_context(share, &OPS).unwrap()
}
fn surface(d: &mut Display) -> u32 {
    d.create_surface(32, 16, false, &OPS).unwrap().1
}
fn pair(context: u32, draw: u32, read: u32) -> Binding {
    Binding {
        context,
        draw,
        read,
    }
}

#[test]
fn namespaces_and_limits_are_independent() {
    let mut d = open();
    let c = context(&mut d, 0);
    let s = surface(&mut d);
    assert_eq!((c, s), (0x12000021, 0x11000021));
    for bad in [0, 1, 0x12000020, 0x12000031, u32::MAX, s, c + 32] {
        assert_eq!(d.context_token(bad), 0);
        assert_eq!(d.destroy(bad, true, &OPS).error, BAD_CONTEXT);
    }
    assert_eq!(d.destroy(c, false, &OPS).error, BAD_SURFACE);
    assert_eq!(d.create_context(s, &OPS), Err(BAD_CONTEXT));
    assert_eq!(calls(), [Call::Create(0), Call::Allocate(32, 16, 0)]);
    for _ in 1..LIMIT {
        context(&mut d, 0);
        surface(&mut d);
    }
    assert_eq!(d.create_context(0, &OPS), Err(BAD_ALLOC));
    assert_eq!(
        d.create_surface(854, 480, true, &OPS),
        Err(BAD_NATIVE_WINDOW)
    );
    assert_eq!(d.create_surface(1, 1, false, &OPS), Err(BAD_ALLOC));
    assert_eq!(d.destroy(s, false, &OPS).surfaces, 1);
    assert_eq!(d.destroy(c, true, &OPS).contexts, 1);
    let c2 = context(&mut d, 0);
    let s2 = surface(&mut d);
    assert_eq!((c2, s2), (c + 32, s + 32));
    assert_eq!(d.context_token(c), 0);
    assert!(d.surface(s, true).is_none());
    assert_eq!(
        d.terminate(&OPS),
        Changes {
            surfaces: 65535,
            contexts: 65535,
            finish: 1,
            error: 0
        }
    );
    d.initialize();
    assert_ne!(c2, context(&mut d, 0));
    assert_ne!(s2, surface(&mut d));
}

#[test]
fn refused_creation_or_destruction_never_steals_an_owner() {
    let mut d = open();
    reject(0);
    assert_eq!(d.create_context(0, &OPS), Err(BAD_ALLOC));
    let c = context(&mut d, 0);
    reject(BAD_ACCESS);
    assert_eq!(d.create_surface(854, 480, true, &OPS), Err(BAD_ACCESS));
    for (w, h, window, code) in [
        (0, 1, false, BAD_ALLOC),
        (1, u32::MAX, false, BAD_ALLOC),
        (480, 854, true, BAD_NATIVE_WINDOW),
    ] {
        assert_eq!(d.create_surface(w, h, window, &OPS), Err(code));
    }
    let (i, s) = d.create_surface(854, 480, true, &OPS).unwrap();
    assert_eq!(i, 0);
    reject(BAD_ALLOC);
    assert_eq!(d.destroy(c, true, &OPS).error, BAD_ALLOC);
    reject(BAD_ACCESS);
    assert_eq!(d.destroy(s, false, &OPS).error, BAD_ACCESS);
    assert_eq!(d.context_token(c), 1);
    assert_eq!(d.surface(s, false), Some((0, 2)));
    assert_eq!(d.bind(0, pair(c, s, s), &OPS), Changes::default());
    assert_eq!(d.binding(c), pair(c, s, s));
}

#[test]
fn split_endpoints_are_exclusive_until_successful_handoff() {
    let mut d = open();
    let a = context(&mut d, 0);
    let b = context(&mut d, a);
    let (x, y, z) = (surface(&mut d), surface(&mut d), surface(&mut d));
    assert_eq!(d.bind(0, pair(a, x, y), &OPS).error, 0);
    calls();
    for bad in [
        pair(a, z, z),
        pair(b, x, z),
        pair(b, y, z),
        pair(b, z, y),
        pair(b, z, x),
    ] {
        assert_eq!(d.bind(0, bad, &OPS).error, BAD_ACCESS);
    }
    for bad in [pair(0, x, y), pair(b, 0, x), pair(b, x, 0)] {
        assert_eq!(d.bind(a, bad, &OPS).error, BAD_MATCH);
    }
    assert_eq!(d.bind(a, pair(123, x, y), &OPS).error, BAD_CONTEXT);
    assert_eq!(d.bind(a, pair(b, x, a), &OPS).error, BAD_SURFACE);
    assert!(calls().is_empty());
    reject(BAD_ALLOC);
    assert_eq!(d.bind(a, pair(b, y, z), &OPS).error, BAD_ALLOC);
    assert_eq!(d.binding(a), pair(a, x, y));
    assert_eq!(d.binding(b), Binding::default());
    assert_eq!(d.bind(a, pair(b, y, x), &OPS).error, 0);
    assert_eq!(d.binding(a), Binding::default());
    assert_eq!(d.binding(b), pair(b, y, x));
    assert_eq!(calls(), [Call::Bind(2, 4, 5), Call::Bind(2, 4, 3)]);
}

#[test]
fn termination_waits_for_both_threads_and_drops_each_slot_once() {
    let mut d = open();
    let a = context(&mut d, 0);
    let b = context(&mut d, a);
    let (x, y, z) = (surface(&mut d), surface(&mut d), surface(&mut d));
    d.bind(0, pair(a, x, y), &OPS);
    d.bind(0, pair(b, z, z), &OPS);
    calls();
    assert_eq!(d.destroy(x, false, &OPS), Changes::default());
    assert_eq!(d.destroy(a, true, &OPS), Changes::default());
    assert!(d.surface(x, false).is_none() && d.surface(x, true).is_some());
    assert_eq!(d.context_token(a), 0);
    assert_eq!(d.binding(a), pair(a, x, y));
    assert_eq!(d.destroy(a, true, &OPS).error, BAD_CONTEXT);
    assert_eq!(d.bind(a, pair(a, x, y), &OPS).error, BAD_CONTEXT);
    assert_eq!(d.create_context(a, &OPS), Err(BAD_CONTEXT));
    assert_eq!(d.terminate(&OPS), Changes::default());
    d.initialize();
    assert!(d.closing() && !d.initialized());
    assert_eq!(d.bind(0, pair(b, z, z), &OPS).error, NOT_INITIALIZED);
    assert_eq!(d.binding(b), pair(b, z, z));
    assert!(calls().is_empty());
    reject(BAD_ACCESS);
    assert_eq!(d.bind(a, Binding::default(), &OPS).error, BAD_ACCESS);
    assert_eq!(d.binding(a), pair(a, x, y));
    let first = d.bind(a, Binding::default(), &OPS);
    assert_eq!(
        first,
        Changes {
            surfaces: 3,
            contexts: 1,
            ..Changes::default()
        }
    );
    assert_eq!(
        calls(),
        [
            Call::Bind(0, 0, 0),
            Call::Bind(0, 0, 0),
            Call::Free(3),
            Call::Free(4),
            Call::Close(1, false)
        ]
    );
    assert_eq!(d.terminate(&OPS), Changes::default());
    let last = d.bind(b, Binding::default(), &OPS);
    assert_eq!(
        last,
        Changes {
            surfaces: 4,
            contexts: 2,
            finish: 1,
            error: 0
        }
    );
    assert_eq!(
        calls(),
        [Call::Bind(0, 0, 0), Call::Free(5), Call::Close(2, true)]
    );
    assert_eq!(d.terminate(&OPS), Changes::default());
    assert_eq!(d.drain(&OPS), Changes::default());
    assert!(calls().is_empty());
}

#[test]
fn a_refused_deferred_release_keeps_the_group_until_a_later_drain() {
    let mut d = open();
    let a = context(&mut d, 0);
    let b = context(&mut d, a);
    calls();
    reject(BAD_ALLOC);
    assert_eq!(
        d.terminate(&OPS),
        Changes {
            contexts: 2,
            ..Changes::default()
        }
    );
    assert_eq!(calls(), [Call::Close(1, false), Call::Close(2, false)]);
    assert!(d.closing() && d.context_token(a) == 0 && d.context_token(b) == 0);
    assert_eq!(
        d.drain(&OPS),
        Changes {
            contexts: 1,
            finish: 1,
            ..Changes::default()
        }
    );
    assert_eq!(calls(), [Call::Close(1, true)]);
    d.initialize();
    let x = surface(&mut d);
    reject(BAD_ACCESS);
    assert_eq!(d.terminate(&OPS), Changes::default());
    assert!(d.surface(x, false).is_none());
    assert!(d.surface(x, true).is_some());
    assert_eq!(
        d.drain(&OPS),
        Changes {
            surfaces: 1,
            finish: 1,
            ..Changes::default()
        }
    );
}

#[test]
fn texture_units_are_per_context_and_names_are_per_group() {
    let mut d = open();
    let a = context(&mut d, 0);
    let b = context(&mut d, a);
    let other = context(&mut d, 0);
    for c in [a, b, other] {
        let s = surface(&mut d);
        d.bind(0, pair(c, s, s), &OPS);
    }
    d.select(a, 2);
    d.select(b, 31);
    d.select(b, 32);
    d.select(other, 4);
    assert_eq!([d.unit(a), d.unit(b), d.unit(other)], [2, 31, 4]);
    for c in [a, b, other] {
        d.bind_texture(c, 7);
    }
    let old = d.texture(a);
    assert_eq!(d.texture(b), old);
    assert_ne!(d.texture(other), old);
    assert_eq!(d.bound_unit(b, old), Some(31));
    assert_eq!(d.bound_unit(other, old), None);
    d.select(b, 3);
    d.bind_texture(b, 7);
    let orphan = d.delete_texture(a, 7);
    assert_ne!(old, orphan);
    assert!(d.retained(orphan));
    assert_eq!(d.bound_unit(b, orphan), Some(3));
    assert_eq!(d.bound_unit(b, old), None);
    assert_eq!(d.bound_unit(a, orphan), None);
    assert_eq!(d.bind_texture(a, 7), Default::default());
    assert_eq!(d.texture(a), old);
    assert_eq!(d.bind_texture(b, 7), Default::default());
    d.last_orphan = u32::MAX;
    let other_orphan = d.delete_texture(a, 7);
    assert_ne!(orphan, other_orphan);
    assert_eq!(d.bind_texture(b, 0), other_orphan);
    assert!(!d.retained(other_orphan) && d.retained(orphan));
    d.select(b, 31);
    assert_eq!(d.bind_texture(b, 0), orphan);
    assert!(!d.retained(orphan));
    let independent = d.texture(other);
    assert_eq!(d.bound_unit(other, independent), Some(4));
    for c in [a, b] {
        d.destroy(c, true, &OPS);
        assert!(d.retained(old));
        d.bind(c, Binding::default(), &OPS);
        assert_eq!(d.retained(old), c == a);
    }
    assert!(d.retained(independent));
}

#[test]
fn handle_and_siblings_release_the_pixmap_exactly_once() {
    let mut next = 0x8000_0000;
    for defer in [true, false] {
        for which in 0..=3 {
            let mut image = Image::default();
            let expected = next;
            assert_eq!(image.publish(&mut next), expected);
            for _ in 0..3 {
                assert!(image.retain());
            }
            if defer {
                image.defer();
                image.defer();
            }
            for i in 0..=3 {
                let action = image.release(i == which);
                assert_eq!(
                    action,
                    if i < 3 {
                        KEEP
                    } else if defer {
                        FREE_PIXMAP
                    } else {
                        DROP
                    }
                );
                if i >= which {
                    assert!(!image.retain());
                }
            }
            assert_eq!(image.release(true), KEEP);
            assert_eq!(image.release(false), KEEP);
        }
    }
    next = u32::MAX;
    let mut image = Image::default();
    assert_eq!(image.publish(&mut next), u32::MAX);
    assert_eq!(next, 0);
    assert_eq!(image.release(true), DROP);
    assert_eq!(Image::default().publish(&mut next), 0);
}

#[test]
fn empty_driver_tokens_cannot_publish_a_handle() {
    extern "C" fn missing_group(_: u32, token: &mut u32, _: &mut u32, _: &mut u32) -> i32 {
        *token = 1;
        1
    }
    extern "C" fn missing_token(_: u32, _: u32, _: u32, _: &mut u32, _: &mut u32) -> i32 {
        1
    }
    let ops = Driver {
        create_context: missing_group,
        create_surface: missing_token,
        ..OPS
    };
    let mut d = open();
    assert_eq!(d.create_context(0, &ops), Err(BAD_ALLOC));
    assert_eq!(d.create_surface(4, 4, false, &ops), Err(BAD_ALLOC));
    assert_eq!(d.next_surface(), Some((0, 0x11000041)));
    assert_eq!(context(&mut d, 0), 0x12000021);
    assert_eq!(surface(&mut d), 0x11000041);
}

#[test]
fn unbound_peers_retain_deleted_storage_until_their_final_release() {
    let mut d = open();
    let owner = context(&mut d, 0);
    let peer = context(&mut d, owner);
    let s = surface(&mut d);
    for c in [peer, owner] {
        assert_eq!(d.bind(0, pair(c, s, s), &OPS).error, 0);
        d.select(c, 3);
        d.bind_texture(c, 12);
        if c == peer {
            assert_eq!(d.bind(c, Binding::default(), &OPS).error, 0);
        }
    }
    let key = d.delete_texture(owner, 12);
    assert!(d.retained(key));
    assert_eq!(d.bound_unit(peer, key), None);
    assert_eq!(d.bind(owner, pair(peer, s, s), &OPS).error, 0);
    assert_eq!(d.bound_unit(peer, key), Some(3));
    assert_eq!(d.destroy(peer, true, &OPS).contexts, 0);
    assert!(d.retained(key));
    assert_eq!(d.bind(peer, pair(owner, s, s), &OPS).contexts, 2);
    assert!(!d.retained(key));
    let next = context(&mut d, owner);
    assert_eq!(d.bind(owner, pair(next, s, s), &OPS).error, 0);
    assert_eq!(d.unit(next), 0);
    assert_eq!(d.texture(next).group, key.group);
    assert_eq!(d.bound_unit(next, key), None);
}

#[test]
fn last_import_frees_a_deferred_window_once_in_any_release_order() {
    use super::pixmaps::*;
    for order in [[0, 1, 2], [2, 0, 1], [1, 2, 0]] {
        let mut images = None;
        let mut next = 0x8000_0000;
        let mut ids = [0; 3];
        for (index, id) in ids.iter_mut().enumerate() {
            let image = Import {
                pixmap: 45,
                source: if index == 0 { DIRECT_BACKING } else { 0 },
                ..Import::default()
            };
            assert!(fegl_image_reserve(&mut images));
            *id = fegl_image_publish(&mut images, &mut next, image);
            assert_eq!(fegl_lookup(&images, *id).source, DIRECT_BACKING);
        }
        assert!(!fegl_defer(&mut images, 46));
        assert!(fegl_defer(&mut images, 45));
        assert!(fegl_defer(&mut images, 45));
        for (n, index) in order.into_iter().enumerate() {
            let id = ids[index];
            assert_eq!(
                fegl_image_put(&mut images, id, true),
                if n == 2 { 45 } else { 0 }
            );
            assert_eq!(fegl_lookup(&images, id).id, 0);
            assert_eq!(fegl_image_put(&mut images, id, true), 0);
        }
        assert!(images.is_none());
    }
}

#[test]
fn direct_paint_can_be_resampled_once_in_the_same_frame_even_at_wrap() {
    use super::pixmaps::*;
    let mut d = open();
    let c = context(&mut d, 0);
    let s = surface(&mut d);
    assert_eq!(d.bind(0, pair(c, s, s), &OPS).error, 0);
    d.select(c, 4);
    d.bind_texture(c, 8);
    let key = d.texture(c);
    let (mut images, mut links) = (None, None);
    let mut next = 0x8000_0000;
    let image = Import {
        pixmap: 17,
        source: DIRECT_BACKING,
        ..Import::default()
    };
    assert!(fegl_image_reserve(&mut images));
    let id = fegl_image_publish(&mut images, &mut next, image);
    assert!(fegl_link(
        &mut images,
        &mut links,
        id,
        key,
        77,
        core::ptr::null_mut()
    ));
    assert_eq!(fegl_image_put(&mut images, id, true), 0);
    assert_eq!(fegl_lookup(&images, 0).id, 0);
    assert!(fegl_defer(&mut images, 17));
    for frame in [u32::MAX - 1, u32::MAX, 0] {
        for forced in [false, true] {
            if forced {
                assert!(fegl_resample(&mut links, key));
            }
            let mut slot = u32::MAX;
            let hit = fegl_next_sample(&mut links, &d, c, frame, &mut 0, &mut slot);
            assert_eq!((hit.image.id, hit.resample, slot), (id, forced, 4));
            assert_eq!(
                fegl_next_sample(&mut links, &d, c, frame, &mut 0, &mut slot)
                    .image
                    .id,
                0
            );
        }
    }
    let retired = fegl_unlink(&mut links, key, false);
    assert_eq!(retired.damage, 77);
    assert_eq!(fegl_image_put(&mut images, retired.image.id, false), 17);
    assert!(images.is_none() && links.is_none());
}
