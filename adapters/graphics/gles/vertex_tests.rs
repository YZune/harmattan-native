// SPDX-License-Identifier: GPL-2.0-or-later
use super::{A, B, C, NONE, allocation::fail_after, pbuffers, setup};
use crate::objects::vertices::*;
use crate::objects::{ContextId, Error, Store};

const FLOAT2: Format = Format {
    size: 2,
    kind: 0x1406,
    normalized: 0,
    stride: 0,
};
const BYTE: Format = Format {
    size: 1,
    kind: 0x1401,
    normalized: 1,
    stride: 0,
};
const CLIENT: Input = Input {
    index: 0,
    format: FLOAT2,
    mode: DATA,
    offset: 0,
};
const VERTEX: usize = 16;
const INDEX: usize = 17;

pub(super) fn point(s: &mut Store, id: ContextId, slot: usize, expected: u32) {
    let mode = if expected != 0 { VBO } else { META };
    let input = Input {
        index: slot as u32,
        mode,
        ..CLIENT
    };
    let p = s.vertex_pointer(id, input, 0, false, |_| panic!()).unwrap();
    match p {
        Pointer::Buffer(real) => assert_eq!(real, expected),
        Pointer::Missing => assert_eq!(expected, 0),
        _ => panic!(),
    }
    assert_eq!(s.bound(id, slot).unwrap_or(0), expected);
}

fn send(s: &mut Store, id: ContextId, input: Input, bytes: u32) -> Result<*const u32, Error> {
    match s.vertex_pointer(id, input, bytes, false, |dst| dst.fill(0x12345678))? {
        Pointer::Client(dst) => {
            assert_eq!(dst.len(), (bytes as usize).div_ceil(4));
            assert_eq!(dst[0], 0x12345678);
            Ok(dst.as_ptr())
        }
        _ => panic!(),
    }
}

#[test]
fn client_copies_are_aligned_local_and_check_exact_extents() {
    let mut s = setup();
    for id in [A, B] {
        s.enable_array(id, 0, true).unwrap();
    }
    let input = Input {
        format: Format {
            stride: 13,
            ..FLOAT2
        },
        ..CLIENT
    };
    let a = send(&mut s, A, input, 21).unwrap();
    assert_eq!((a as usize) % 4, 0);
    assert_eq!(s.draw_arrays(A, 1, 1), Draw::Direct);
    assert_eq!(s.draw_arrays(A, 1, 2), Draw::Invalid);
    assert_eq!(s.draw_arrays(B, 0, 1), Draw::Invalid);
    assert_eq!(s.draw_arrays(C, 0, 1), Draw::Direct);
    assert_ne!(a, send(&mut s, B, input, 21).unwrap());
    assert_eq!(a, send(&mut s, A, input, 20).unwrap());
    assert_eq!(s.draw_arrays(A, 0, 2), Draw::Invalid); // padding isn't a byte of data
    assert_eq!(s.draw_arrays(B, 0, 2), Draw::Direct);
    point(&mut s, B, 0, 0);
    assert_eq!(s.draw_arrays(B, 0, 1), Draw::Invalid);
    assert_eq!(s.draw_arrays(B, 0, 0), Draw::Direct);
    s.enable_array(B, 0, false).unwrap();
    assert_eq!(s.draw_arrays(B, 65536, 65536), Draw::Direct);
    assert_eq!(s.draw_arrays(B, 65537, 1), Draw::Invalid);
    assert_eq!(s.draw_arrays(B, 1, 65537), Draw::Invalid);
    assert!(s.enable_array(A, 16, true).is_err());
    assert!(s.enable_array(A, u32::MAX, true).is_err());
    assert!(s.enable_array(NONE, 0, true).is_err());
}

#[test]
fn rejected_packets_leave_the_pointer_and_format_intact() {
    let mut s = setup();
    s.enable_array(A, 0, true).unwrap();
    send(&mut s, A, CLIENT, 32).unwrap();
    for (input, bytes) in [
        (
            Input {
                index: 16,
                ..CLIENT
            },
            8,
        ),
        (
            Input {
                mode: VBO,
                ..CLIENT
            },
            0,
        ),
        (
            Input {
                mode: META,
                ..CLIENT
            },
            4,
        ),
        (
            Input {
                mode: VBO,
                ..CLIENT
            },
            4,
        ),
        (Input { mode: 3, ..CLIENT }, 0),
        (
            Input {
                offset: 1,
                ..CLIENT
            },
            8,
        ),
        (CLIENT, 0),
        (CLIENT, 262145),
        (CLIENT, u32::MAX),
    ] {
        assert!(matches!(
            s.vertex_pointer(A, input, bytes, false, |_| panic!()),
            Err(Error::Invalid)
        ));
    }
    for format in [
        Format { size: 0, ..BYTE },
        Format { size: 5, ..BYTE },
        Format {
            kind: 0x1405,
            ..BYTE
        },
        Format {
            normalized: 256,
            ..BYTE
        },
        Format {
            stride: 65537,
            ..BYTE
        },
    ] {
        assert_eq!(
            send(&mut s, A, Input { format, ..CLIENT }, 8),
            Err(Error::Invalid)
        );
    }
    assert_eq!(s.vertex_format(A, 0), Some(FLOAT2));
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::Direct);
    assert!(s.bind_buffer(A, 0, 0, 0).is_err());
    assert_eq!(s.vertex_format(NONE, 0), None);
    assert_eq!(s.vertex_format(A, 16), None);
}

#[test]
fn failed_growth_blocks_stale_data_then_recovers_without_allocation() {
    let mut s = setup();
    s.enable_array(A, 0, true).unwrap();
    assert_eq!(
        fail_after(0, || send(&mut s, A, CLIENT, 32)),
        Err(Error::NoMemory)
    );
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::NoMemory);
    let p = send(&mut s, A, CLIENT, 32).unwrap();
    assert_eq!(
        fail_after(0, || send(&mut s, A, CLIENT, 64)),
        Err(Error::NoMemory)
    );
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::NoMemory);
    assert_eq!(send(&mut s, A, CLIENT, 32).unwrap(), p);
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::Direct);
    s.close(A, false, &pbuffers::Gpu::default(), |_| panic!())
        .unwrap();
    s.open(A, B).unwrap();
    s.enable_array(A, 0, true).unwrap();
    assert_eq!(s.draw_arrays(A, 0, 1), Draw::Invalid);
}

#[test]
fn vbo_offsets_use_the_retained_instance_and_current_size() {
    let mut s = setup();
    let input = Input {
        mode: VBO,
        offset: 4,
        format: Format {
            stride: 12,
            ..FLOAT2
        },
        ..CLIENT
    };
    s.bind_buffer(A, VERTEX, 8, 42).unwrap();
    s.bind_buffer(B, VERTEX, 8, 42).unwrap();
    assert_eq!(s.upload(A, VERTEX, 48, |_| {}, || 0), Ok(0));
    for id in [A, B] {
        s.enable_array(id, 0, true).unwrap();
        s.vertex_pointer(id, input, 0, false, |_| panic!()).unwrap();
        assert_eq!(s.draw_arrays(id, 1, 3), Draw::Direct);
        assert_eq!(s.draw_arrays(id, 1, 4), Draw::OutOfRange);
    }
    assert_eq!(s.upload(B, VERTEX, 47, |_| {}, || 0), Ok(0));
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::OutOfRange);
    assert_eq!(s.delete_buffer(A, 8), Some(1 | (1 << VERTEX)));
    assert_eq!(s.vertex_format(A, 0), Some(input.format));
    assert_eq!(s.draw_arrays(A, 0, 1), Draw::Invalid);
    s.bind_buffer(A, VERTEX, 8, 43).unwrap();
    assert_eq!(s.upload(A, VERTEX, 96, |_| {}, || 0), Ok(0));
    s.vertex_pointer(A, input, 0, false, |_| panic!()).unwrap();
    assert_eq!(s.draw_arrays(A, 0, 4), Draw::Direct);
    assert_eq!(s.draw_arrays(B, 0, 4), Draw::OutOfRange);
    assert_eq!(s.draw_arrays(B, 0, 3), Draw::Direct);
    s.vertex_pointer(
        A,
        Input {
            offset: u32::MAX,
            ..input
        },
        0,
        false,
        |_| panic!(),
    )
    .unwrap();
    assert_eq!(s.draw_arrays(A, 0, 1), Draw::OutOfRange);
    assert_eq!(send(&mut s, A, CLIENT, 8), Err(Error::Invalid));
    assert_eq!(s.bound(A, 0), Some(43));
}

#[test]
fn indices_are_little_endian_and_must_agree_with_client_and_shadow() {
    let mut s = setup();
    s.enable_array(A, 0, true).unwrap();
    let input = Input {
        format: BYTE,
        ..CLIENT
    };
    send(&mut s, A, input, 257).unwrap();
    let data = [0x11, 0, 1, 2, 0];
    let mut e = Elements {
        count: 2,
        kind: 0x1403,
        offset: 0,
        expected: 257,
    };
    let inline = |e| s.draw_elements(A, e, 4, |i| data[i + 1]);
    assert_eq!(inline(e), Draw::Direct);
    assert_eq!(inline(Elements { expected: 0, ..e }), Draw::Direct);
    assert_eq!(inline(Elements { expected: 256, ..e }), Draw::Invalid);
    for bad in [
        Elements { count: 65537, ..e },
        Elements { kind: 0x1402, ..e },
        Elements { offset: 2, ..e },
    ] {
        assert_eq!(s.draw_elements(A, bad, 4, |_| panic!()), Draw::Invalid);
    }
    assert_eq!(s.draw_elements(A, e, 3, |_| panic!()), Draw::Invalid);
    assert_eq!(s.draw_elements(A, e, 5, |_| panic!()), Draw::Invalid);
    s.bind_buffer(A, INDEX, 4, 91).unwrap();
    s.upload(A, INDEX, data.len(), |dst| dst.copy_from_slice(&data), || 0)
        .unwrap();
    e.offset = 1;
    assert_eq!(s.draw_elements(A, e, 0, |_| panic!()), Draw::IndexedBuffer);
    assert_eq!(s.draw_elements(A, e, 4, |_| panic!()), Draw::Invalid);
    assert_eq!(
        s.draw_elements(
            A,
            Elements {
                offset: u32::MAX,
                ..e
            },
            0,
            |_| panic!()
        ),
        Draw::Invalid
    );
    s.patch(A, INDEX, 1, 2, |dst| dst.fill(255)).unwrap();
    assert_eq!(s.draw_elements(A, e, 0, |_| panic!()), Draw::Invalid);
    e.expected = 65536;
    assert_eq!(s.draw_elements(A, e, 0, |_| panic!()), Draw::Invalid);
    send(&mut s, A, input, 65536).unwrap();
    assert_eq!(s.draw_elements(A, e, 0, |_| panic!()), Draw::IndexedBuffer);
}

#[test]
fn layouts_match_an_independent_byte_range_model() {
    let mut s = setup();
    s.enable_array(A, 15, true).unwrap();
    let mut seed = 0x7365_301au32;
    let mut rand = || {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        seed
    };
    for _ in 0..20_000 {
        let (kind, width) = [
            (0x1400, 1),
            (0x1401, 1),
            (0x1402, 2),
            (0x1403, 2),
            (0x1406, 4),
            (0x140c, 4),
        ][rand() as usize % 6];
        let size = rand() % 4 + 1;
        let stride = [0, 1, 3, 16, 17, 128, 65536][rand() as usize % 7];
        let n = rand() % 32 + 1;
        let bytes = rand() % 512 + 1;
        let format = Format {
            size,
            kind,
            stride,
            normalized: rand() % 256,
        };
        send(
            &mut s,
            A,
            Input {
                format,
                index: 15,
                ..CLIENT
            },
            bytes,
        )
        .unwrap();
        let size = size * width;
        let mut cursor = 0;
        let fits = (0..n).all(|_| {
            let complete = cursor + size <= bytes;
            cursor += if stride == 0 { size } else { stride };
            complete
        });
        assert_eq!(s.draw_arrays(A, n - 1, 1) == Draw::Direct, fits);
        let args = Elements {
            count: 3,
            kind: 0x1401,
            offset: 0,
            expected: n,
        };
        let indices = [0, (n - 1) as u8, 0];
        assert_eq!(
            s.draw_elements(A, args, 3, |k| indices[k]) == Draw::Direct,
            fits
        );
    }
    send(
        &mut s,
        A,
        Input {
            index: 15,
            format: Format { size: 4, ..BYTE },
            ..CLIENT
        },
        4 * 65536,
    )
    .unwrap();
    assert_eq!(s.draw_arrays(A, 0, 65536), Draw::Direct);
}
