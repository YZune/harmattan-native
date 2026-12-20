// SPDX-License-Identifier: GPL-2.0-or-later
use super::{A, B, C, NONE, allocation::fail_after, pbuffers, setup};
use crate::objects::Error;
use crate::objects::pixels::{IMAGE, READ, Rect, SUB_IMAGE};
use crate::pvrtc::decode;

const PACK: u32 = 0x0d05;
const UNPACK: u32 = 0x0cf5;

fn rgba(width: u32, height: u32) -> Rect {
    Rect {
        width,
        height,
        format: 0x1908,
        kind: 0x1401,
    }
}

#[test]
fn pixel_store_is_local_even_with_shared_textures() {
    let mut s = setup();
    let rgb = Rect {
        format: 0x1907,
        ..rgba(3, 2)
    };
    assert!(!s.pixel_store(NONE, PACK, 1));
    assert_eq!(s.pixel_bytes(NONE, READ, rgb, 0), None);
    assert!(s.pixel_store(A, PACK, 1));
    assert!(s.pixel_store(A, UNPACK, 8));
    for invalid in [0, 3, 5, 16, u32::MAX] {
        // These calls still go to Mesa for error reporting.
        assert!(s.pixel_store(A, PACK, invalid));
        assert!(s.pixel_store(A, UNPACK, invalid));
    }
    assert!(s.pixel_store(A, 0, 2));
    assert_eq!(s.pixel_bytes(A, READ, rgb, 0), Some(18));
    assert_eq!(s.pixel_bytes(A, IMAGE, rgb, 25), Some(25));
    assert_eq!(s.pixel_bytes(A, SUB_IMAGE, rgb, 21), None);
    for id in [B, C] {
        assert_eq!(s.pixel_bytes(id, READ, rgb, 0), Some(21));
        assert_eq!(s.pixel_bytes(id, SUB_IMAGE, rgb, 21), Some(21));
    }
    s.close(A, false, &pbuffers::Gpu::default(), |_| panic!())
        .unwrap();
    assert!(!s.pixel_store(A, UNPACK, 1));
    assert_eq!(s.pixel_bytes(A, IMAGE, rgb, 0), None);
    s.open(A, B).unwrap();
    assert_eq!(s.pixel_bytes(A, READ, rgb, 0), Some(21));
    assert_eq!(s.pixel_bytes(A, IMAGE, rgb, 21), Some(21));
}

#[test]
fn transfers_include_only_the_gaps_between_rows() {
    let mut s = setup();
    for (alignment, stride) in [(1, 3), (2, 4), (4, 4), (8, 8)] {
        assert!(s.pixel_store(A, UNPACK, alignment));
        assert!(s.pixel_store(A, PACK, alignment));
        for (height, size) in [(0, 0), (1, 3), (3, 2 * stride + 3)] {
            let r = Rect {
                format: 0x1909,
                ..rgba(3, height)
            };
            assert_eq!(s.pixel_bytes(A, READ, r, 0), Some(size));
            assert_eq!(s.pixel_bytes(A, READ, r, 1), None);
            for op in [IMAGE, SUB_IMAGE] {
                assert_eq!(s.pixel_bytes(A, op, r, size), Some(size));
                assert_eq!(s.pixel_bytes(A, op, r, size + 1), None);
                if size > 0 {
                    assert_eq!(s.pixel_bytes(A, op, r, size - 1), None);
                }
            }
        }
    }
    assert_eq!(s.pixel_bytes(A, SUB_IMAGE, rgba(0, 4096), 0), Some(0));
    assert_eq!(s.pixel_bytes(A, SUB_IMAGE, rgba(1, 1), 0), None);
    assert_eq!(s.pixel_bytes(A, IMAGE, rgba(1, 1), 0), Some(0));
    assert_eq!(s.pixel_bytes(A, 3, rgba(1, 1), 0), None);
}

#[test]
fn upload_and_readback_have_independent_limits() {
    let s = setup();
    const BATCH: u32 = 8 * 1024 * 1024;
    const REPLY: u32 = 854 * 480 * 4;
    assert_eq!(s.pixel_bytes(A, READ, rgba(854, 480), 0), Some(REPLY));
    assert_eq!(s.pixel_bytes(A, READ, rgba(855, 480), 0), None);
    for op in [IMAGE, SUB_IMAGE] {
        assert_eq!(
            s.pixel_bytes(A, op, rgba(1940, 1081), BATCH - 48),
            Some(BATCH - 48)
        );
        assert_eq!(s.pixel_bytes(A, op, rgba(2048, 1024), BATCH), None);
        assert_eq!(s.pixel_bytes(A, op, rgba(1, 1), u32::MAX), None);
    }
    // A null image allocates storage without an inline pixel payload.
    assert_eq!(s.pixel_bytes(A, IMAGE, rgba(4096, 4096), 0), Some(0));
    for r in [rgba(4097, 1), rgba(0, u32::MAX)] {
        for op in [IMAGE, SUB_IMAGE, READ] {
            assert_eq!(s.pixel_bytes(A, op, r, 0), None);
        }
    }
}

#[test]
fn invalid_or_unallocated_textures_never_read_the_packet() {
    for (w, bytes) in [
        (0, 0),
        (4, 8),
        (8, 31),
        (8, 33),
        (12, 72),
        (4096, 8388608),
        (u32::MAX, 0),
    ] {
        assert_eq!(decode(w, bytes, true, |_| panic!()), Err(Error::Invalid));
    }
    let failed = fail_after(0, || decode(2048, 2097152, true, |_| panic!()));
    assert_eq!(failed, Err(Error::NoMemory));
    assert_eq!(decode(8, 32, true, |_| [0xff; 8]).unwrap(), [[255; 4]; 64]);
}

#[test]
fn modulation_and_wrapping_match_the_original_decoder() {
    // FNV-1a of RGBA pixels from the C decoder at 996b2de. Only the input
    // generator and results are needed, including for transparent endpoints.
    for (w, expected) in [
        (8, [0xd7cb9bc0eb3d16db, 0xf7945f623421eee8]),
        (16, [0x62901c4ad04ec83d, 0x742eeaf39eda28d6]),
        (32, [0xc3322ee97c3c4d66, 0x2dfe80a8a1255823]),
        (64, [0xbab20d12afde6de4, 0xdef697a2f3d18a58]),
        (128, [0xe8a8a7201aa1bd4d, 0xbbc8b79dc2738f83]),
    ] {
        let mut state = 0u32;
        let mut data = vec![0u8; w * w / 2];
        for byte in &mut data {
            state = state.wrapping_mul(1664525).wrapping_add(1013904223);
            *byte = (state >> 24) as u8;
        }
        for alpha in [false, true] {
            let pixels = decode(w as u32, data.len() as u32, alpha, |offset| {
                assert_eq!(offset % 8, 0);
                data[offset..offset + 8].try_into().unwrap()
            })
            .unwrap();
            let hash = pixels
                .as_flattened()
                .iter()
                .fold(0xcbf29ce484222325u64, |h, &b| {
                    (h ^ u64::from(b)).wrapping_mul(0x100000001b3)
                });
            assert_eq!(hash, expected[alpha as usize], "width {w}, alpha {alpha}");
        }
    }
}
