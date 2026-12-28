// SPDX-License-Identifier: GPL-2.0-or-later
//! Lifetime of a worker drawable. Guest EGL handles, draw/read bindings
//! and application offscreen FBOs belong to gles/display and gles/pbuffers.
#![forbid(unsafe_code)]

use crate::errors::{EGL_BAD_ALLOC, EGL_BAD_SURFACE, EGL_SUCCESS};
use core::ffi::c_void;

type Handle = *mut c_void;
type Release = extern "C" fn(Handle);

#[repr(C)]
#[derive(Default)]
pub struct Window {
    egl: Handle,
    backing: Handle,
}

// A native window has paired allocation and release callbacks. A surfaceless
// pbuffer has neither. The optional retire hook drains outstanding X receipts.
#[repr(C)]
pub struct Operations {
    allocate: Option<extern "C" fn(bool) -> Handle>,
    attach: extern "C" fn(Handle, bool) -> Handle,
    error: extern "C" fn() -> u32,
    retire: Option<Release>,
    destroy: Release,
    release: Option<Release>,
}

// A failed startup test still owns a current context. Detach it before
// asking EGL to destroy it, including on a renderer or pixel mismatch.
#[repr(C)]
pub struct Startup {
    bind: extern "C" fn(Handle, Handle) -> bool,
    check: extern "C" fn(&Window) -> i32,
    destroy: Release,
}

const _: () = {
    assert!(size_of::<Startup>() == 3 * size_of::<Handle>());
    assert!(size_of::<Window>() == 2 * size_of::<Handle>());
    assert!(size_of::<Operations>() == 6 * size_of::<Handle>());
};

impl Window {
    pub fn open(&mut self, ops: &Operations, boot: bool) -> u32 {
        if !self.egl.is_null() || !self.backing.is_null() {
            return EGL_BAD_SURFACE;
        }
        let backing = match (ops.allocate, ops.release) {
            (Some(allocate), Some(_)) => {
                let handle = allocate(boot);
                if handle.is_null() {
                    return EGL_BAD_ALLOC;
                }
                handle
            }
            (None, None) if ops.retire.is_none() => core::ptr::null_mut(),
            _ => return EGL_BAD_ALLOC,
        };
        let egl = (ops.attach)(backing, boot);
        if egl.is_null() {
            // Read the EGL error before releasing the failed allocation.
            let error = (ops.error)();
            if let Some(release) = ops.release {
                release(backing);
            }
            return error;
        }
        *self = Self { egl, backing };
        EGL_SUCCESS
    }

    pub fn start(&mut self, ops: &Operations, startup: &Startup, context: Handle) -> i32 {
        const BIND_FAILED: i32 = 6;
        let mut status = BIND_FAILED;
        if self.open(ops, true) == EGL_SUCCESS && (startup.bind)(self.egl, context) {
            status = (startup.check)(self);
            if !(startup.bind)(core::ptr::null_mut(), core::ptr::null_mut()) {
                status = BIND_FAILED;
            }
        }
        (startup.destroy)(context);
        status
    }

    pub fn close(&mut self, ops: &Operations) {
        if self.egl.is_null() {
            return;
        }
        if let Some(retire) = ops.retire {
            retire(self.backing);
        }
        (ops.destroy)(self.egl);
        if let Some(release) = ops.release {
            release(self.backing);
        }
        *self = Self::default();
    }
}

pub fn linear_frame(width: u32, height: u32, argb: bool, planes: i32, offset: u32) -> bool {
    argb && width == 854 && height == 480 && planes == 1 && offset == 0
}
