// SPDX-License-Identifier: GPL-2.0-or-later
use super::{A, B, C, NONE, OK, TEX, Texture, pbuffers::Gpu, setup};
use crate::objects::images::Error::*;
use core::ptr::NonNull;

#[test]
fn image_uses_the_named_context_and_outlives_the_group() {
    let mut s = setup();
    let mut pixels = [42, 85];
    let red = NonNull::from(&mut pixels[0]).cast();
    let blue = NonNull::from(&mut pixels[1]).cast();
    let a = s.bind(A, Texture, 7, TEX, 0, OK).unwrap();
    let c = s.bind(C, Texture, 7, TEX, 0, OK).unwrap();
    assert_ne!(a, c);
    let x = s
        .create_image(B, 7, 0, 1, |real| {
            assert_eq!(real, a);
            Ok(red)
        })
        .unwrap();
    let y = s
        .create_image(C, 7, 31, 0, |real| {
            assert_eq!(real, c);
            Ok(blue)
        })
        .unwrap();
    assert_ne!(x, y);
    assert_eq!(s.delete(A, Texture, 7), Some(a));
    assert_ne!(s.bind(A, Texture, 7, TEX, 0, OK).unwrap(), a);
    for id in [B, A, C] {
        s.close(id, false, &Gpu::default(), |_| unreachable!())
            .unwrap();
    }
    assert_eq!(s.image(x), Some(red));
    assert_eq!(s.image(y), Some(blue));
    let mut released = Vec::new();
    assert!(s.release_images(|ptr| {
        released.push(ptr);
        true
    }));
    assert_eq!(released, [red, blue]);
    assert!(s.release_images(|_| unreachable!()));
    assert_eq!(s.image(x), None);
    assert_eq!(s.image(y), None);
}

#[test]
fn image_checks_source_and_attributes_before_calling_mesa() {
    let mut s = setup();
    s.bind(A, Texture, 7, TEX, 0, OK).unwrap();
    let mut reserved = 0;
    s.generate(A, Texture, 1, |_, n| reserved = n).unwrap();
    for (id, name, level, keep, err) in [
        (NONE, 7, 0, 0, BadContext),
        (C, 7, 0, 0, BadParameter),
        (B, reserved, 0, 1, BadParameter),
        (A, 0, 0, 0, BadParameter),
        (A, 7, 32, 1, BadParameter),
        (A, 7, 0, 2, BadParameter),
    ] {
        assert_eq!(
            s.create_image(id, name, level, keep, |_| unreachable!()),
            Err(err)
        );
    }
    for _ in 0..64 {
        assert_eq!(
            s.create_image(A, 7, 0, 1, |_| Err(Native(0x300e))),
            Err(Native(0x300e))
        );
    }
    assert!(s.release_images(|_| unreachable!()));
    assert_eq!(
        s.create_image(A, 7, 0, 0, |_| Ok(NonNull::dangling())),
        Ok(1)
    );
}

#[test]
fn image_failure_and_slot_reuse_do_not_alias_old_tokens() {
    let mut s = setup();
    s.bind(A, Texture, 7, TEX, 0, OK).unwrap();
    let mut data = [0u8; 63];
    let handles = data.each_mut().map(|v| NonNull::from(v).cast());
    let tokens = handles.map(|native| s.create_image(A, 7, 0, 0, |_| Ok(native)).unwrap());
    assert_eq!(
        s.create_image(A, 7, 0, 1, |_| unreachable!()),
        Err(Allocation)
    );
    for bad in [0, u32::MAX] {
        assert_eq!(s.image(bad), None);
        assert!(!s.destroy_image(bad, |_| unreachable!()));
    }
    let old = tokens[31];
    assert!(!s.destroy_image(old, |_| false));
    assert_eq!(s.image(old), Some(handles[31]));
    assert!(s.destroy_image(old, |ptr| ptr == handles[31]));
    let new = s.create_image(B, 7, 0, 1, |_| Ok(handles[31])).unwrap();
    assert_ne!(new, old);
    assert!(!s.destroy_image(old, |_| unreachable!()));
    assert_eq!(s.image(old), None);
    assert_eq!(s.image(new), Some(handles[31]));
    assert!(s.release_images(|_| true));
    let next = s.create_image(A, 7, 0, 0, |_| Ok(handles[0])).unwrap();
    assert!(!tokens.contains(&next));
    assert_ne!(next, new);
    assert!(s.destroy_image(next, |_| true));
}

#[test]
fn termination_revokes_every_token_even_if_a_native_release_fails() {
    let mut s = setup();
    s.bind(A, Texture, 7, TEX, 0, OK).unwrap();
    let mut data = [0u8; 3];
    let handles = data.each_mut().map(|v| NonNull::from(v).cast());
    let tokens = handles.map(|p| s.create_image(A, 7, 0, 1, |_| Ok(p)).unwrap());
    let mut attempts = 0;
    assert!(!s.release_images(|ptr| {
        attempts += 1;
        ptr != handles[1]
    }));
    assert_eq!(attempts, 3);
    for token in tokens {
        assert_eq!(s.image(token), None);
        assert!(!s.destroy_image(token, |_| unreachable!()));
    }
    // The failed release still owns one native slot. New images can use
    // the other 62 slots before the next display cleanup.
    let mut fresh = [0u8; 62];
    let images = fresh.each_mut().map(|v| NonNull::from(v).cast());
    let ids = images.map(|p| s.create_image(A, 7, 0, 1, |_| Ok(p)).unwrap());
    assert_eq!(
        s.create_image(A, 7, 0, 1, |_| unreachable!()),
        Err(Allocation)
    );
    assert!(!s.destroy_image(0, |_| unreachable!()));
    for (id, native) in ids.into_iter().zip(images) {
        assert!(!tokens.contains(&id));
        assert!(s.destroy_image(id, |ptr| ptr == native));
    }
    assert!(s.release_images(|ptr| {
        attempts += 1;
        ptr == handles[1]
    }));
    assert_eq!(attempts, 4);
    assert!(s.release_images(|_| unreachable!()));
}
