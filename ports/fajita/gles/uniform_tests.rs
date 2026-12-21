// SPDX-License-Identifier: GPL-2.0-or-later
use super::allocation::fail_after;
use crate::objects::Error;
use crate::uniforms::{Active, words};

#[test]
fn both_name_allocations_are_recoverable() {
    // A single element may need its base alias. A longer array needs a
    // subscript. The driver does not assign adjacent locations.
    for (size, target) in [(1, c"arr"), (2, c"arr[1]")] {
        let query = || {
            words(
                8,
                1,
                7,
                |_, name| {
                    name[..7].copy_from_slice(b"arr[0]\0");
                    Active {
                        length: 6,
                        size,
                        kind: 0x8b52,
                    }
                },
                |name| if name == target { 8 } else { 3 },
                false,
            )
        };
        for allocation in [0, 1] {
            assert_eq!(fail_after(allocation, query), Err(Error::NoMemory));
            assert_eq!(query(), Ok(Some(4)));
        }
    }
}

fn query(raw: &[u8], size: i32, kind: u32, target: &[u8]) -> Result<Option<u32>, Error> {
    words(
        47,
        1,
        raw.len() as i32,
        |_, name| {
            name[..raw.len()].copy_from_slice(raw);
            Active {
                length: raw.len() as i32,
                size,
                kind,
            }
        },
        |name| if name.to_bytes() == target { 47 } else { -1 },
        false,
    )
}

#[test]
fn a_location_returns_only_its_element_even_at_the_vector_limit() {
    for (width, kinds) in [
        (1, &[0x1406, 0x1404, 0x8b56, 0x8b5e, 0x8b60][..]),
        (2, &[0x8b50, 0x8b53, 0x8b57]),
        (3, &[0x8b51, 0x8b54, 0x8b58]),
        (4, &[0x8b52, 0x8b55, 0x8b59, 0x8b5a]),
        (9, &[0x8b5b]),
        (16, &[0x8b5c]),
    ] {
        let size = 65536 / width;
        let target = format!("u[{}]", size - 1);
        for &kind in kinds {
            assert_eq!(
                query(b"u", size, kind, target.as_bytes()),
                Ok(Some(width as u32))
            );
            assert_eq!(query(b"u[0]", size + 1, kind, b"u[0]"), Err(Error::Invalid));
        }
    }
}

#[test]
fn nested_structures_and_member_arrays_keep_their_suffixes() {
    let name = b"lights[0].surface[0].weights[0].x";
    for i in 0..5 {
        for j in 0..5 {
            for k in 0..5 {
                let target = format!("lights[{i}].surface[{j}].weights[{k}].x");
                assert_eq!(query(name, 5, 0x1406, target.as_bytes()), Ok(Some(1)));
            }
        }
    }
    // 16 cubed fits the combination budget exactly. At 17 only first
    // and last dimensions are expanded, including on product overflow.
    let corner = b"lights[15].surface[15].weights[15].x";
    assert_eq!(query(name, 16, 0x1406, corner), Ok(Some(1)));
    for size in [17, 2048] {
        assert_eq!(query(name, size, 0x1406, corner), Ok(None));
        for target in [
            b"lights[12].surface[0].weights[0].x",
            b"lights[0].surface[0].weights[12].x",
        ] {
            assert_eq!(query(name, size, 0x1406, target), Ok(Some(1)));
        }
    }
    let deep = b"a[0][0][0][0][0][0][0][0][0]";
    assert_eq!(
        query(deep, 2, 0x1406, b"a[1][1][1][1][1][1][1][1][0]"),
        Ok(Some(1))
    );
    assert_eq!(
        query(deep, 2, 0x1406, b"a[0][0][0][0][0][0][0][0][1]"),
        Ok(Some(1))
    );
}

#[test]
fn enumeration_distinguishes_misses_from_bad_driver_metadata() {
    for (count, max) in [(-1, 0), (1025, 8), (1, -1), (1, 65535), (1, i32::MAX)] {
        assert_eq!(
            words(1, count, max, |_, _| panic!(), |_| panic!(), false),
            Err(Error::Invalid)
        );
    }
    for (location, count) in [(-1, 1), (1, 0)] {
        assert_eq!(
            words(location, count, 0, |_, _| panic!(), |_| panic!(), false),
            Ok(None)
        );
    }
    for length in [-1, 0, 65536, i32::MAX] {
        assert_eq!(
            words(
                1,
                1,
                0,
                |_, _| Active {
                    length,
                    size: 1,
                    kind: 0x1406
                },
                |_| panic!(),
                false
            ),
            Err(Error::Invalid)
        );
    }
    for size in [0, -1, i32::MAX] {
        assert_eq!(query(b"v", size, 0x8b51, b"v"), Err(Error::Invalid));
    }
    assert_eq!(query(b"v", 1, 0, b"v"), Err(Error::Invalid));
    assert_eq!(query(b"v\0x", 1, 0x8b51, b"v"), Err(Error::Invalid));
    assert_eq!(query(b"v", 1, 0x8b51, b"vx"), Ok(None));
    assert_eq!(
        words(
            47,
            1024,
            65534,
            |i, name| {
                name[0] = if i == 1023 { b'z' } else { b'a' };
                Active {
                    length: 1,
                    size: 1,
                    kind: 0x8b51,
                }
            },
            |name| if name == c"z" { 47 } else { 11 },
            true
        ),
        Ok(Some(3))
    );
}

#[test]
fn retries_a_long_name_once_and_propagates_growth_failures() {
    let long = [b'a'; 65535]; // The final byte of the 64 KiB buffer must hold NUL.
    let run = || {
        words(
            2,
            1,
            0,
            |_, name| {
                if name.len() > long.len() {
                    name[..long.len()].copy_from_slice(&long);
                }
                Active {
                    length: long.len() as i32,
                    size: 1,
                    kind: 0x8b5b,
                }
            },
            |name| if name.to_bytes() == long { 2 } else { -1 },
            false,
        )
    };
    assert_eq!(fail_after(1, run), Err(Error::NoMemory));
    assert_eq!(run(), Ok(Some(9)));
    assert_eq!(
        words(
            2,
            1,
            0,
            |_, name| Active {
                length: name.len() as i32,
                size: 1,
                kind: 0x8b5b
            },
            |_| panic!(),
            false
        ),
        Err(Error::Invalid)
    );
}

#[test]
fn a_later_uniform_can_grow_the_candidate_before_resolving() {
    let run = || {
        words(
            99,
            2,
            512,
            |i, name| {
                let length = if i == 0 { 1 } else { 300 };
                name[..length].fill(b'v');
                Active {
                    length: length as i32,
                    size: 3,
                    kind: 0x8b54,
                }
            },
            |name| {
                let key = name.to_bytes();
                if key.len() == 303 && key.ends_with(b"[2]") {
                    99
                } else {
                    -1
                }
            },
            false,
        )
    };
    assert_eq!(fail_after(2, run), Err(Error::NoMemory));
    assert_eq!(run(), Ok(Some(3)));
}
