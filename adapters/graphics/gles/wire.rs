// SPDX-License-Identifier: GPL-2.0-or-later
//! One ARM32 command at a time. The worker has copied its header, not its
//! payload. Only terminated strings need a byte read during framing.
#![forbid(unsafe_code)]

use crate::errors::{EGL_BAD_ALLOC, EGL_BAD_PARAMETER, GL_OUT_OF_MEMORY};
use crate::reply;

include!(env!("FAJITA_GLES_OPS"));

pub const BATCH: u32 = 8 * 1024 * 1024;
pub const VECTOR: u32 = 65536;
pub const HEADER: u32 = size_of::<Packet>() as u32;
const _: () = assert!(HEADER == 48 && align_of::<Packet>() == 4);

#[derive(Default, Debug)]
#[repr(C)]
pub struct Packet {
    pub op: u32,
    pub bytes: u32,
    pub args: [u32; 10],
}

#[derive(Default, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Record {
    pub step: u32,
    pub length: u32,
    pub error: u32,
}

impl Packet {
    pub fn operation(&self) -> Option<Op> {
        OPS.get(self.op as usize).copied()
    }

    // Zero step rejects the stream. A complete record may instead report
    // an API error and leave the next command in the same batch runnable.
    pub fn decode(&self, remaining: u32, byte: impl FnOnce(usize) -> u8) -> Option<Record> {
        if remaining > BATCH || self.bytes > BATCH - HEADER {
            return None;
        }
        let step = HEADER + self.bytes.next_multiple_of(4);
        if step > remaining {
            return None;
        }
        let op = self.operation()?;
        let a = &self.args;
        let n = self.bytes;
        let mut error = 0;
        use Op::*;
        let valid = match op {
            // A client pointer is resolved locally and is never a worker command.
            GetVertexAttribPointerv => false,
            SetError => n == 0 && a[0] == GL_OUT_OF_MEMORY,
            MakeCurrent => n == 0 && (a[0] != 0 || (a[1] == 0 && a[2] == 0)),
            CreateSurface if n != 0 => {
                error = EGL_BAD_ALLOC;
                true
            }
            ImageDestroy if n != 0 => {
                error = EGL_BAD_PARAMETER;
                true
            }
            ShaderSource | BindAttribLocation | GetAttribLocation | GetUniformLocation => {
                (1..=VECTOR).contains(&n) && byte(n as usize - 1) == 0
            }
            ShaderBinary => a[0] <= VECTOR && a[2] <= BATCH && n == a[0] * 4 + a[2],
            DeleteBuffers | DeleteTextures | DeleteFramebuffers | DeleteRenderbuffers => {
                a[0] <= VECTOR && n == a[0] * 4
            }
            BufferData => {
                // A null upload requests allocation without any inline data.
                if n == 0 && a[1] > BATCH {
                    error = GL_OUT_OF_MEMORY;
                }
                n == 0 || n == a[1]
            }
            BufferSubData => a[1] <= BATCH && n == a[2],
            CompressedTexImage2D => n == a[6],
            CompressedTexSubImage2D => n == a[7],
            // The context's pixel store, attribute or element buffer decides
            // the exact extent before Mesa can consume these four payloads.
            TexImage2D | TexSubImage2D | VertexAttribPointer | DrawElements => true,
            _ => match vector(op) {
                Some((width, vertex)) => {
                    a[1] <= VECTOR && (!vertex || a[1] == 1) && n == a[1] * width * 4
                }
                None => n == 0,
            },
        };
        if !valid {
            return None;
        }
        Some(Record {
            step,
            length: reply::planned(op, a)?,
            error,
        })
    }
}
