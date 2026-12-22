// SPDX-License-Identifier: GPL-2.0-or-later
use super::buffers::{ARRAY, Client, ELEMENT};
use super::draw::{Draw, VECTOR};
use super::vertices::{ATTRS, Format};
use core::ptr;

const FLOAT2: Format = Format {
    size: 2,
    kind: 0x1406,
    normalized: 0,
    stride: 0,
};

fn store() -> Client {
    let mut s = Client::default();
    assert!(s.attach(1, 42) && s.attach(2, 42) && s.attach(3, 10));
    s
}

fn bind(s: &mut Client, c: u32, target: u32, name: u32) {
    assert!(s.bind(c, target, name, false, |wait| {
        assert_eq!(wait, name != 0);
        true
    }));
}

fn upload(s: &mut Client, c: u32, target: u32, bytes: &[u8]) {
    assert!(s.upload(c, target, bytes.len(), false, |dest| {
        dest.unwrap().copy_from_slice(bytes);
        true
    }));
}

fn element_data(s: &Client, c: u32) -> &[u8] {
    s.indices(s.context(c).unwrap()).unwrap()
}

#[test]
fn sharing_retains_deleted_indices_until_the_final_peer_rebinds() {
    let mut s = store();
    assert!(!s.attach(0, 1) && !s.attach(1, 42) && !s.attach(4, 0));
    bind(&mut s, 1, ELEMENT, 7);
    upload(&mut s, 1, ELEMENT, &[8, 2, 4]);
    bind(&mut s, 2, ELEMENT, 7);
    bind(&mut s, 3, ELEMENT, 7);
    upload(&mut s, 3, ELEMENT, &[9]);
    s.delete(1, 7);
    s.delete(1, 7);
    s.delete(1, 0);
    assert!(s.indices(s.context(1).unwrap()).is_none());
    bind(&mut s, 1, ELEMENT, 7);
    upload(&mut s, 1, ELEMENT, &[1, 5]);
    assert_eq!(s.stats(), (3, 6));
    assert_eq!(element_data(&s, 2), &[8, 2, 4]);
    assert_eq!(element_data(&s, 3), &[9]);
    bind(&mut s, 2, ELEMENT, 7);
    assert_eq!(element_data(&s, 2), &[1, 5]);
    assert_eq!(s.stats(), (2, 3));
    s.detach(1, false);
    s.detach(2, true);
    assert_eq!(s.stats(), (1, 1));
    s.detach(3, true);
    assert_eq!(s.stats(), (0, 0));
}

#[test]
fn disabled_attribute_alone_can_retain_an_old_instance() {
    let mut s = store();
    bind(&mut s, 1, ARRAY, 3);
    upload(&mut s, 1, ARRAY, &[1, 2]);
    bind(&mut s, 2, ARRAY, 3);
    let offset = ptr::without_provenance(8);
    let p = s.define(2, 11, FLOAT2, offset).unwrap();
    assert_eq!(p.args, [11, 2, 0x1406, 0, 0, 1, 8]);
    assert!(p.data.is_null());
    bind(&mut s, 2, ARRAY, 0);
    s.delete(1, 3);
    for _ in 0..256 {
        bind(&mut s, 1, ARRAY, 3);
        s.delete(1, 3);
        assert_eq!(s.stats(), (1, 2));
    }
    s.define(2, 11, FLOAT2, ptr::null()).unwrap();
    assert_eq!(s.stats(), (0, 0));
}

#[test]
fn destroying_a_peer_releases_orphans_but_keeps_named_storage() {
    let mut s = store();
    bind(&mut s, 2, ELEMENT, 10);
    bind(&mut s, 2, ARRAY, 11);
    upload(&mut s, 2, ELEMENT, &[77]);
    s.delete(1, 11);
    assert_eq!(s.stats(), (2, 1));
    s.detach(2, false);
    assert_eq!(s.stats(), (1, 1));
    bind(&mut s, 1, ELEMENT, 10);
    assert_eq!(element_data(&s, 1), &[77]);
    assert!(s.attach(2, 10));
    assert!(s.indices(s.context(2).unwrap()).is_none());
}

#[test]
fn bind_and_upload_failures_leave_the_previous_binding_and_bytes() {
    let mut s = store();
    bind(&mut s, 1, ELEMENT, 11);
    upload(&mut s, 1, ELEMENT, &[9, 7]);
    assert!(!s.bind(1, ELEMENT, 12, true, |_| panic!()));
    assert!(s.bind(1, ELEMENT, 12, false, |sync| {
        assert!(sync);
        false
    }));
    bind(&mut s, 2, ELEMENT, 12);
    assert!(s.bind(1, ELEMENT, 12, true, |sync| {
        assert!(sync);
        false
    }));
    assert!(!s.upload(1, ELEMENT, 3, true, |_| panic!()));
    assert!(s.upload(1, ELEMENT, 3, false, |dst| {
        dst.unwrap().fill(5);
        false
    }));
    assert_eq!(s.stats(), (2, 2));
    assert_eq!(element_data(&s, 1), &[9, 7]);
    assert!(s.upload(1, ELEMENT, 0, true, |dst| dst.unwrap().is_empty()));
    assert_eq!(s.stats(), (2, 0));
}

#[test]
fn unknown_targets_and_unbound_storage_pass_through_without_a_wait() {
    let mut s = store();
    assert!(s.bind(1, 0, 1, true, |sync| {
        assert!(!sync);
        true
    }));
    assert!(s.bind(99, ARRAY, 1, true, |sync| {
        assert!(!sync);
        true
    }));
    for target in [0, ARRAY, ELEMENT] {
        assert!(s.upload(1, target, 100, true, |dst| {
            assert!(dst.is_none());
            true
        }));
        s.patch(1, target, 0, 10, |_| panic!());
    }
    assert_eq!(s.stats(), (0, 0));
}

#[test]
fn sub_data_reaches_shared_indices_only_inside_the_allocation() {
    let mut s = store();
    bind(&mut s, 1, ARRAY, 22);
    bind(&mut s, 2, ELEMENT, 22);
    assert!(s.upload(1, ARRAY, 6, false, |dst| dst.unwrap() == [0; 6]));
    s.patch(1, ARRAY, 2, 4, |dst| dst.copy_from_slice(&[3, 4, 5, 6]));
    s.patch(1, ARRAY, 2, 5, |_| panic!());
    s.patch(1, ARRAY, usize::MAX, 8, |_| panic!());
    assert_eq!(element_data(&s, 2), &[0, 0, 3, 4, 5, 6]);
}

#[test]
fn attributes_copy_only_enabled_client_arrays_in_slot_order() {
    let mut s = store();
    let bytes = [7u8; 128];
    for index in [15, 6, 0, 12] {
        let p = s
            .define(
                1,
                index,
                Format {
                    stride: 16,
                    ..FLOAT2
                },
                bytes.as_ptr(),
            )
            .unwrap();
        assert_eq!(p.args, [index, 2, 0x1406, 0, 16, 2, 0]);
        assert_eq!(p.bytes, 0);
        assert!(p.data.is_null());
        s.context_mut(1)
            .unwrap()
            .arrays
            .enable(index, true)
            .unwrap();
    }
    s.context_mut(1).unwrap().arrays.enable(6, false).unwrap();
    bind(&mut s, 1, ARRAY, 3);
    s.define(1, 12, FLOAT2, ptr::null()).unwrap();
    let mut order = Vec::new();
    let required = Draw::arrays(2, 4).unwrap().required;
    s.context(1)
        .unwrap()
        .arrays
        .upload(required, |p| {
            assert_eq!(p.data, bytes.as_ptr());
            assert_eq!(p.bytes, 88);
            assert_eq!(&p.args[5..], &[0, 0]);
            order.push(p.args[0]);
        })
        .unwrap();
    assert_eq!(order, [0, 15]);
    s.context(2)
        .unwrap()
        .arrays
        .upload(required, |_| panic!())
        .unwrap();
}

#[test]
fn deleting_an_array_binding_never_turns_an_offset_into_client_memory() {
    let mut s = store();
    bind(&mut s, 1, ARRAY, 7);
    let offset = ptr::without_provenance(4);
    s.define(1, 2, FLOAT2, offset).unwrap();
    s.context_mut(1).unwrap().arrays.enable(2, true).unwrap();
    s.delete(1, 7);
    let a = &s.context(1).unwrap().arrays;
    assert_eq!(a.pointer(2), Some(offset));
    assert!(a.upload(1, |_| panic!()).is_none());
    assert_eq!(s.stats(), (0, 0));
}

#[test]
fn malformed_formats_never_replace_a_good_pointer() {
    let mut s = store();
    let address = ptr::without_provenance(48);
    s.define(1, 0, FLOAT2, address).unwrap();
    for format in [
        Format { size: 0, ..FLOAT2 },
        Format { size: 5, ..FLOAT2 },
        Format {
            kind: 0x1405,
            ..FLOAT2
        },
        Format {
            stride: VECTOR + 1,
            ..FLOAT2
        },
        Format {
            normalized: 256,
            ..FLOAT2
        },
    ] {
        assert!(s.define(1, 0, format, ptr::null()).is_none());
    }
    assert_eq!(s.context(1).unwrap().arrays.pointer(0), Some(address));
    assert!(s.define(1, ATTRS as u32, FLOAT2, ptr::null()).is_none());
    assert!(s.context_mut(1).unwrap().arrays.enable(16, true).is_none());
}

#[test]
fn final_vertex_includes_its_full_width_and_no_trailing_stride() {
    let mut s = store();
    let address = ptr::without_provenance(32);
    s.context_mut(1).unwrap().arrays.enable(0, true).unwrap();
    for (kind, width) in [
        (0x1400, 1),
        (0x1401, 1),
        (0x1402, 2),
        (0x1403, 2),
        (0x1406, 4),
        (0x140c, 4),
    ] {
        for size in 1..=4 {
            for stride in [0, 1, 4, 24, VECTOR] {
                let format = Format {
                    size,
                    kind,
                    normalized: 255,
                    stride,
                };
                s.define(1, 0, format, address).unwrap();
                let element = width * size;
                let step = if stride == 0 { element } else { stride };
                let max = 1 + (VECTOR * 4 - element) / step;
                let a = &s.context(1).unwrap().arrays;
                a.upload(max, |p| assert_eq!(p.bytes, (max - 1) * step + element))
                    .unwrap();
                for bad in [0, max + 1, u32::MAX] {
                    assert!(a.upload(bad, |_| panic!()).is_none());
                }
            }
        }
    }
}

#[test]
fn inline_and_buffered_indices_agree_at_odd_addresses() {
    let mut s = store();
    let bytes = [0, 0xff, 3, 0, 8, 0xff, 0xff];
    bind(&mut s, 1, ELEMENT, 9);
    upload(&mut s, 1, ELEMENT, &bytes);
    for (kind, count, len, high) in [
        (0x1401, 2, 2, 256),
        (0x1403, 2, 4, 2049),
        (0x1403, 3, 6, VECTOR),
    ] {
        let a = Draw::elements(&s, 1, count, kind, 1, |_| panic!()).unwrap();
        let b = Draw::elements(&s, 2, count, kind, 1, |i| bytes[i + 1]).unwrap();
        assert_eq!(
            a,
            Draw {
                required: high,
                bytes: 0,
                offset: 1
            }
        );
        assert_eq!(
            b,
            Draw {
                required: high,
                bytes: len,
                offset: 0
            }
        );
    }
    for offset in [2, bytes.len(), usize::MAX] {
        assert!(Draw::elements(&s, 1, 3, 0x1403, offset, |_| panic!()).is_none());
    }
}

#[test]
fn draw_bounds_reject_bad_calls_before_reading_indices() {
    let s = store();
    assert_eq!(Draw::arrays(VECTOR, VECTOR).unwrap().required, VECTOR * 2);
    assert!(Draw::arrays(u32::MAX, 1).is_none());
    assert!(Draw::arrays(0, VECTOR + 1).is_none());
    for (token, count, kind, at) in [
        (1, 1, 0x1403, 0),
        (1, 0, 0x1401, 1),
        (1, VECTOR + 1, 0x1401, 1),
        (0, 1, 0x1401, 1),
        (2, 3, 0x1405, 1),
    ] {
        assert!(Draw::elements(&s, token, count, kind, at, |_| panic!()).is_none());
    }
}

#[test]
fn pixel_store_follows_tokens_through_growth_removal_and_reuse() {
    use super::pixels::{PACK, UNPACK};
    let mut s = Client::default();
    for token in 1..=32 {
        assert!(s.attach(token, 42));
        let p = &mut s.context_mut(token).unwrap().pixels;
        assert_eq!((p.alignment(PACK), p.alignment(UNPACK)), (4, 4));
        p.set(PACK, 1 << (token % 4));
        p.set(UNPACK, 8 >> (token % 4));
        p.set(0, 8);
        p.set(PACK, 3);
        p.set(UNPACK, u32::MAX);
    }
    assert!(!s.attach(33, 42));
    for token in (1..=32).step_by(2) {
        s.detach(token, false);
        assert!(s.context(token).is_none());
        assert!(s.attach(token, 50));
    }
    for token in 1..=32 {
        let p = &s.context(token).unwrap().pixels;
        let expected = if token % 2 == 0 {
            (1 << (token % 4), 8 >> (token % 4))
        } else {
            (4, 4)
        };
        assert_eq!((p.alignment(PACK), p.alignment(UNPACK)), expected);
    }
}
