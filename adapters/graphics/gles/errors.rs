// SPDX-License-Identifier: GPL-2.0-or-later
//! GL errors follow the native context. A failed EGL call instead reports
//! its status to the submitter without changing the GL error stream.
#![forbid(unsafe_code)]

use crate::reply::Reply;
use crate::wire::{OPS, Op};

pub const GL_INVALID_OPERATION: u32 = 0x0502;
pub const GL_OUT_OF_MEMORY: u32 = 0x0505;
pub const EGL_SUCCESS: u32 = 0x3000;
pub const EGL_BAD_ALLOC: u32 = 0x3003;
pub const EGL_BAD_CONTEXT: u32 = 0x3006;
pub const EGL_BAD_PARAMETER: u32 = 0x300c;
pub const EGL_BAD_SURFACE: u32 = 0x300d;

#[repr(C)]
#[derive(Default)]
pub struct Errors {
    saved: [u32; 8],
    count: u32,
    synthetic: u32,
}

impl Errors {
    fn save(&mut self, error: u32) {
        if let Some(slot) = self.saved.get_mut(self.count as usize) {
            *slot = error;
            self.count += 1;
        }
    }

    // Drain Mesa before private framebuffer work, even if the queue is full.
    pub fn capture(&mut self, mut read: impl FnMut() -> u32) {
        for _ in 0..self.saved.len() {
            let error = read();
            if error == 0 {
                break;
            }
            self.save(error);
        }
    }

    pub fn defer(&mut self, error: u32) {
        if self.synthetic == 0 {
            self.synthetic = error;
        }
    }

    pub fn next(&mut self, read: impl FnOnce() -> u32) -> u32 {
        if self.count != 0 {
            let first = self.saved[0];
            self.saved.copy_within(1..self.count as usize, 0);
            self.count -= 1;
            return first;
        }
        match read() {
            0 => core::mem::take(&mut self.synthetic),
            error => error,
        }
    }
}

pub fn failure(errors: Option<&mut Errors>, op: u32, code: u32) -> Reply {
    let operation = OPS.get(op as usize);
    if let Some(errors) = errors {
        if code == GL_OUT_OF_MEMORY {
            errors.defer(code);
        } else if operation == Some(&Op::BufferData) && code < EGL_SUCCESS {
            // The upload already consumed this native error.
            errors.save(code);
        }
    }
    let location = matches!(
        operation,
        Some(Op::GetAttribLocation | Op::GetUniformLocation)
    );
    Reply {
        result: if location && code == GL_OUT_OF_MEMORY {
            u32::MAX
        } else {
            0
        },
        length: 0,
        failure: code,
    }
}
