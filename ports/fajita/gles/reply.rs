// SPDX-License-Identifier: GPL-2.0-or-later
//! Validate request capacities before Mesa, and actual counts before
//! publishing a variable reply. Counts here never include packet padding.
#![forbid(unsafe_code)]

use crate::wire::{Op, Packet, VECTOR};

pub const CAPACITY: u32 = 854 * 480 * 4;
const NAME: u32 = 4096;
const ACTIVE_HEADER: u32 = 12;

#[derive(Default, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Reply {
    pub result: u32,
    pub length: u32,
    pub failure: u32,
}

// A zero length is also the initial state of a variable reply. ReadPixels
// gets its final length from the current context's validated pixel rows.
pub fn planned(op: Op, a: &[u32; 10]) -> Option<u32> {
    use Op::*;
    let bytes = match op {
        // MIT-SHM swaps and recovery confirm a whole image. A shared
        // offer returns only a ticket and the optional replay grid.
        Swap => match a[1] {
            0 | 2 => CAPACITY,
            1 => size_of::<[u32; 4]>() as u32,
            _ => return None,
        },
        ProbeStats => match a[0] {
            1 => 4,
            2 => 24,
            _ => 12,
        },
        CreateContext | GetTexParameterfv | GetTexParameteriv => 4,
        GetShaderPrecisionFormat => 12,
        GenBuffers | GenTextures | GenFramebuffers | GenRenderbuffers => {
            (a[0] <= VECTOR).then_some(())?;
            a[0] * 4
        }
        GetIntegerv
        | GetProgramiv
        | GetShaderiv
        | GetRenderbufferParameteriv
        | GetBufferParameteriv => {
            (1..=VECTOR).contains(&a[2]).then_some(())?;
            a[2] * 4
        }
        GetBooleanv | GetFloatv => {
            (1..=VECTOR).contains(&a[1]).then_some(())?;
            a[1] * if op == GetBooleanv { 1 } else { 4 }
        }
        GetVertexAttribfv | GetVertexAttribiv => {
            (1..=4).contains(&a[2]).then_some(())?;
            a[2] * 4
        }
        GetProgramInfoLog | GetShaderInfoLog | GetShaderSource | GetAttachedShaders
            if a[1] > VECTOR =>
        {
            return None;
        }
        GetActiveAttrib | GetActiveUniform if a[2] > NAME => return None,
        _ => 0,
    };
    (bytes <= CAPACITY).then_some(bytes)
}

pub fn actual(p: &Packet, count: i32) -> Option<u32> {
    use Op::*;
    let n = u32::try_from(count).ok()?;
    let a = &p.args;
    let bytes = match p.operation()? {
        // Logs omit the terminator on the wire. Names and strings include it.
        GetProgramInfoLog | GetShaderInfoLog | GetShaderSource
            if n <= a[1].saturating_sub(1) && a[1] <= VECTOR =>
        {
            n
        }
        GetString if n < VECTOR => n + 1,
        GetActiveUniform | GetActiveAttrib if n <= a[2].saturating_sub(1) && a[2] <= NAME => {
            ACTIVE_HEADER + n + 1
        }
        GetAttachedShaders if n <= a[1] && a[1] <= VECTOR => n * 4,
        // A uniform location resolves to at most one mat4.
        GetUniformfv | GetUniformiv if matches!(n, 0..=4 | 9 | 16) => n * 4,
        GetFramebufferAttachmentParameteriv if n <= 1 => n * 4,
        _ => return None,
    };
    (bytes <= CAPACITY).then_some(bytes)
}
