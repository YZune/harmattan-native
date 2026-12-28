// SPDX-License-Identifier: GPL-2.0-or-later
use crate::errors::{Errors, GL_OUT_OF_MEMORY, failure};
use crate::reply::{self, Reply};
use crate::wire::{BATCH, HEADER, OPS, Op::*, Packet, Record, VECTOR};

fn packet(op: crate::wire::Op, bytes: u32) -> Packet {
    Packet {
        op: op as u32,
        bytes,
        ..Packet::default()
    }
}

fn decode(p: &Packet) -> Option<Record> {
    p.decode(BATCH, |_| panic!("unexpected payload read"))
}

#[test]
fn framing_precedes_payload_reads_and_excludes_padding() {
    let mut p = packet(ShaderSource, 0);
    for n in [
        0,
        1,
        2,
        3,
        4,
        5,
        VECTOR - 1,
        VECTOR,
        VECTOR + 1,
        BATCH,
        u32::MAX,
    ] {
        p.bytes = n;
        if !(1..=VECTOR).contains(&n) {
            assert!(decode(&p).is_none());
            continue;
        }
        let step = HEADER + n.div_ceil(4) * 4;
        assert!(p.decode(step - 1, |_| unreachable!()).is_none());
        assert!(p.decode(step, |_| 1).is_none());
        let r = p
            .decode(step, |offset| {
                assert_eq!(offset + 1, n as usize);
                0
            })
            .unwrap();
        assert_eq!(
            r,
            Record {
                step,
                length: 0,
                error: 0
            }
        );
    }
    for op in [BindAttribLocation, GetAttribLocation, GetUniformLocation] {
        let p = packet(op, 1);
        assert!(p.decode(BATCH + 1, |_| unreachable!()).is_none());
        assert_eq!(p.decode(HEADER + 4, |_| 0).unwrap().step, HEADER + 4);
    }
    for op in [OPS.len() as u32, u32::MAX, GetVertexAttribPointerv as u32] {
        assert!(
            decode(&Packet {
                op,
                ..Packet::default()
            })
            .is_none()
        );
    }
    assert!(decode(&packet(Clear, 1)).is_none());
    assert!(decode(&packet(GetString, 1)).is_none());
}

#[test]
fn vectors_and_names_match_their_counts_exactly() {
    for (op, width) in [
        (Uniform1iv, 1),
        (Uniform2iv, 2),
        (Uniform3iv, 3),
        (Uniform4iv, 4),
        (Uniform1fv, 1),
        (Uniform2fv, 2),
        (Uniform3fv, 3),
        (Uniform4fv, 4),
        (UniformMatrix2fv, 4),
        (UniformMatrix3fv, 9),
        (UniformMatrix4fv, 16),
    ] {
        for count in [0, 1, VECTOR, VECTOR + 1, u32::MAX] {
            let mut p = packet(op, count.wrapping_mul(width * 4));
            p.args[1] = count;
            assert_eq!(decode(&p).is_some(), count <= VECTOR);
            p.bytes ^= 1;
            assert!(decode(&p).is_none());
        }
    }
    for (i, op) in [
        VertexAttrib1fv,
        VertexAttrib2fv,
        VertexAttrib3fv,
        VertexAttrib4fv,
    ]
    .into_iter()
    .enumerate()
    {
        for count in [0, 1, 2] {
            let mut p = packet(op, count * (i as u32 + 1) * 4);
            p.args[1] = count;
            assert_eq!(decode(&p).is_some(), count == 1);
        }
    }
    for op in [
        DeleteBuffers,
        DeleteTextures,
        DeleteRenderbuffers,
        DeleteFramebuffers,
    ] {
        let mut p = packet(op, 4 * VECTOR);
        p.args[0] = VECTOR;
        assert!(decode(&p).is_some());
        p.bytes -= 4;
        assert!(decode(&p).is_none());
        p.args[0] = u32::MAX;
        assert!(decode(&p).is_none());
    }
}

#[test]
fn variable_attachments_and_null_allocations_are_distinct() {
    let mut p = packet(ShaderBinary, 11);
    p.args[0] = 2;
    p.args[2] = 3;
    assert_eq!(decode(&p).unwrap().step, HEADER + 12);
    for (count, size) in [(2, 4), (VECTOR + 1, 3), (3, u32::MAX), (u32::MAX, 15)] {
        p.args[0] = count;
        p.args[2] = size;
        assert!(decode(&p).is_none());
    }
    for (op, index) in [
        (BufferSubData, 2),
        (CompressedTexImage2D, 6),
        (CompressedTexSubImage2D, 7),
    ] {
        let mut p = packet(op, BATCH - HEADER);
        p.args[index] = p.bytes;
        assert_eq!(decode(&p).unwrap().step, BATCH);
        p.bytes -= 1;
        assert!(decode(&p).is_none());
    }
    let mut p = packet(BufferData, 0);
    p.args[1] = BATCH;
    assert_eq!(decode(&p).unwrap().error, 0);
    p.args[1] += 1;
    assert_eq!(decode(&p).unwrap().error, GL_OUT_OF_MEMORY);
    p.bytes = 4;
    assert!(decode(&p).is_none());
    assert_eq!(decode(&packet(CreateSurface, 4)).unwrap().error, 0x3003);
    assert_eq!(decode(&packet(ImageDestroy, 4)).unwrap().error, 0x300c);
    let mut p = packet(MakeCurrent, 0);
    p.args[1] = 1;
    assert!(decode(&p).is_none());
    let mut p = packet(SetError, 0);
    assert!(decode(&p).is_none());
    p.args[0] = GL_OUT_OF_MEMORY;
    assert!(decode(&p).is_some());
}

#[test]
fn fixed_replies_use_the_request_unit_and_bound() {
    for (op, index, unit, min, max) in [
        (GenTextures, 0, 4, 0, VECTOR),
        (GenFramebuffers, 0, 4, 0, VECTOR),
        (GenRenderbuffers, 0, 4, 0, VECTOR),
        (GenBuffers, 0, 4, 0, VECTOR),
        (GetBooleanv, 1, 1, 1, VECTOR),
        (GetFloatv, 1, 4, 1, VECTOR),
        (GetIntegerv, 2, 4, 1, VECTOR),
        (GetVertexAttribfv, 2, 4, 1, 4),
        (GetVertexAttribiv, 2, 4, 1, 4),
    ] {
        for n in [0, 1, max, max + 1, u32::MAX] {
            let mut p = packet(op, 0);
            p.args[index] = n;
            let bytes = (min..=max).contains(&n).then(|| n * unit);
            assert_eq!(decode(&p).map(|r| r.length), bytes);
        }
    }
    for (op, len) in [
        (CreateContext, 4),
        (Swap, reply::CAPACITY),
        (GetShaderPrecisionFormat, 12),
        (GetTexParameteriv, 4),
        (GetTexParameterfv, 4),
    ] {
        assert_eq!(decode(&packet(op, 0)).unwrap().length, len);
    }
}

#[test]
fn swap_offers_do_not_claim_a_pixel_payload() {
    let mut p = packet(Swap, 0);
    for (mode, expected) in [
        (0, Some(reply::CAPACITY)),
        (1, Some(16)),
        (2, Some(reply::CAPACITY)),
        (3, None),
        (u32::MAX, None),
    ] {
        p.args[1] = mode;
        assert_eq!(decode(&p).map(|v| v.length), expected);
    }
}

#[test]
fn variable_replies_check_driver_count_and_terminator_conventions() {
    for (op, index, limit, overhead, unit) in [
        (GetActiveUniform, 2, 4096, 13, 1),
        (GetActiveAttrib, 2, 4096, 13, 1),
        (GetShaderInfoLog, 1, VECTOR, 0, 1),
        (GetShaderSource, 1, VECTOR, 0, 1),
        (GetProgramInfoLog, 1, VECTOR, 0, 1),
        (GetAttachedShaders, 1, VECTOR, 0, 4),
    ] {
        for cap in [0, 1, 2, limit, limit + 1, u32::MAX] {
            let mut p = packet(op, 0);
            p.args[index] = cap;
            assert_eq!(decode(&p).is_some(), cap <= limit);
            for n in [-1, 0, 1, 2, limit as i32 - 1, limit as i32, i32::MAX] {
                let fits = n >= 0
                    && cap <= limit
                    && (n == 0 || (n as u32) < cap || (unit == 4 && n as u32 == cap));
                assert_eq!(
                    reply::actual(&p, n),
                    fits.then(|| overhead + n as u32 * unit)
                );
            }
        }
    }
    let p = packet(GetString, 0);
    assert_eq!(reply::actual(&p, VECTOR as i32 - 1), Some(VECTOR));
    assert_eq!(reply::actual(&p, VECTOR as i32), None);
    for op in [GetUniformfv, GetUniformiv] {
        let p = packet(op, 0);
        for n in 0..=17 {
            let valid = [0, 1, 2, 3, 4, 9, 16].contains(&n);
            assert_eq!(reply::actual(&p, n), valid.then_some(n as u32 * 4));
        }
    }
}

#[test]
fn saved_then_native_then_first_deferred_error_stay_context_local() {
    let mut a = Errors::default();
    let mut b = Errors::default();
    a.defer(0x0501);
    a.capture(|| 0x0500);
    let mut polls = 0;
    a.capture(|| {
        polls += 1;
        if polls == 3 { 0 } else { 0x0502 }
    });
    assert_eq!(polls, 3);
    for op in [GetUniformLocation, GetAttribLocation, BufferData] {
        let r = failure(Some(&mut a), op as u32, GL_OUT_OF_MEMORY);
        let result = if op == BufferData { 0 } else { u32::MAX };
        assert_eq!(
            r,
            Reply {
                result,
                length: 0,
                failure: GL_OUT_OF_MEMORY
            }
        );
    }
    assert_eq!(
        failure(Some(&mut b), MakeCurrent as u32, 0x3002).failure,
        0x3002
    );
    assert_eq!(b.next(|| 0), 0);
    for _ in 0..8 {
        assert_eq!(a.next(|| unreachable!()), 0x0500);
    }
    assert_eq!(a.next(|| 0x0502), 0x0502);
    assert_eq!(a.next(|| 0), 0x0501);
    assert_eq!(a.next(|| 0), 0);
    failure(Some(&mut a), BufferData as u32, 0x0502);
    assert_eq!(a.next(|| unreachable!()), 0x0502);
    assert_eq!(a.next(|| 0), 0);
}
