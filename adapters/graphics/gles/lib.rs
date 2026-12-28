// SPDX-License-Identifier: GPL-2.0-or-later
//! C boundary of the single-threaded Mesa worker. See gles_objects.h
//! and gles_protocol.h.
//! No channel pointer or C callback is retained across a call.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

extern crate alloc;
#[path = "../backend.rs"]
mod backend;
#[path = "../dmabuf.rs"]
mod dmabuf;
mod errors;
mod objects;
mod pvrtc;
#[path = "../readback.rs"]
mod readback;
mod reply;
#[cfg(not(test))]
mod runtime;
mod screen;
#[cfg(test)]
mod tests;
mod uniforms;
mod wire;

use alloc::alloc::{Layout, alloc};
use alloc::boxed::Box;
use core::ffi::{c_char, c_void};
use core::ptr;
use errors::{
    EGL_BAD_ALLOC, EGL_BAD_CONTEXT, EGL_BAD_PARAMETER, EGL_BAD_SURFACE, EGL_SUCCESS, Errors,
    GL_INVALID_OPERATION, GL_OUT_OF_MEMORY,
};
use objects::display::{self, Activation, Native};
use objects::images::{self, Image};
use objects::pbuffers::{self, Driver, Planes, SurfaceId, Target};
use objects::pixels::Rect;
use objects::vertices::{Draw, Elements, Format, Input, Pointer};
use objects::{ContextId, Error, Failure, Kind, Store};
use reply::Reply;
use wire::{Packet, Record};

const _: () = {
    assert!(size_of::<Record>() == 12 && size_of::<Reply>() == 12);
    assert!(size_of::<Errors>() == 40 && align_of::<Errors>() == 4);
};

#[unsafe(no_mangle)]
pub extern "C" fn gles_start_window(
    window: &mut backend::Window,
    ops: &backend::Operations,
    startup: &backend::Startup,
    context: *mut c_void,
) -> i32 {
    window.start(ops, startup, context)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_open_window(
    window: &mut backend::Window,
    ops: &backend::Operations,
    boot: bool,
) -> u32 {
    window.open(ops, boot)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_close_window(window: &mut backend::Window, ops: &backend::Operations) {
    window.close(ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_linear_frame(
    width: u32,
    height: u32,
    argb: bool,
    planes: i32,
    offset: u32,
) -> bool {
    backend::linear_frame(width, height, argb, planes, offset)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_readback(dst: &mut readback::Page, src: &readback::Page) {
    readback::readback(dst, src)
}

/// # Safety
/// The header is a private copy. For a complete record, data covers the
/// remaining payload and padding. No RAM reference crosses a dispatch.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_decode(p: &Packet, remaining: u32, data: *const u8) -> Record {
    if p.bytes != 0 && data.is_null() {
        return Record::default();
    }
    p.decode(remaining, |offset| {
        // SAFETY: decode only requests the last byte of an in-bounds,
        // nonempty string. Never borrow the client's shared mapping.
        unsafe { data.add(offset).read() }
    })
    .unwrap_or_default()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_finish_reply(out: &mut Reply, p: &Packet, count: i32) -> bool {
    let Some(length) = reply::actual(p, count) else {
        return false;
    };
    out.length = length;
    true
}

type ReadError = extern "C" fn() -> u32;

#[unsafe(no_mangle)]
pub extern "C" fn gles_save_errors(errors: &mut Errors, read: ReadError) {
    errors.capture(|| read());
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_defer_error(errors: &mut Errors, code: u32) {
    errors.defer(code);
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_next_error(errors: Option<&mut Errors>, read: ReadError) -> u32 {
    match errors {
        Some(errors) => errors.next(|| read()),
        None => read(),
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_failure(errors: Option<&mut Errors>, op: u32, code: u32) -> Reply {
    errors::failure(errors, op, code)
}

type ActiveUniform = extern "C" fn(u32, u32, u32, *mut c_char) -> uniforms::Active;
type ResolveUniform = extern "C" fn(u32, *const c_char) -> i32;

#[unsafe(no_mangle)]
pub extern "C" fn gles_uniform_words(
    program: u32,
    location: i32,
    count: i32,
    max_length: i32,
    active: ActiveUniform,
    resolve: ResolveUniform,
    fail_candidate: bool,
) -> i32 {
    match uniforms::words(
        location,
        count,
        max_length,
        |index, buf| active(program, index, buf.len() as u32, buf.as_mut_ptr().cast()),
        |name| resolve(program, name.as_ptr()),
        fail_candidate,
    ) {
        Ok(words) => words.unwrap_or(0) as i32,
        Err(Error::Invalid) => -1,
        Err(Error::NoMemory) => -2,
    }
}

fn kind(raw: u32) -> Result<Kind, Error> {
    match raw {
        0 => Ok(Kind::Texture),
        1 => Ok(Kind::Renderbuffer),
        2 => Ok(Kind::Framebuffer),
        _ => Err(Error::Invalid),
    }
}

#[repr(C)]
pub struct Mapping {
    real: u32,
    error: u32,
}

impl From<Result<u32, Error>> for Mapping {
    fn from(result: Result<u32, Error>) -> Self {
        match result {
            Ok(real) => Mapping { real, error: 0 },
            Err(Error::Invalid) => Mapping {
                real: 0,
                error: GL_INVALID_OPERATION,
            },
            Err(Error::NoMemory) => Mapping {
                real: 0,
                error: GL_OUT_OF_MEMORY,
            },
        }
    }
}

#[repr(C)]
pub struct Framebuffer {
    name: u32,
    real: u32,
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_store_new() -> *mut Store {
    // SAFETY: Store is nonempty. The matching Box below takes this exact
    // allocation. Return null instead of invoking the infallible OOM handler.
    unsafe {
        let p = alloc(Layout::new::<Store>()).cast::<Store>();
        if !p.is_null() {
            p.write(Store::new());
        }
        p
    }
}

/// # Safety
/// The worker returns the unique, live pointer from gles_store_new exactly once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_store_free(p: *mut Store) {
    // SAFETY: the caller has relinquished the Store and all its borrows.
    unsafe { drop(Box::from_raw(p)) }
}

#[repr(C)]
pub struct CreatedImage {
    native: *mut c_void,
    error: u32,
}

type CreateImage = extern "C" fn(u32, u32, u32, u32) -> CreatedImage;
type ReleaseImage = extern "C" fn(*mut c_void) -> bool;

#[unsafe(no_mangle)]
pub extern "C" fn gles_image_create(
    store: &mut Store,
    context: u32,
    name: u32,
    level: u32,
    preserve: u32,
    create: CreateImage,
) -> Mapping {
    let slot = store.native(ContextId(context)).map_or(0, |n| n.slot);
    let result = store.create_image(ContextId(context), name, level, preserve, |real| {
        let image = create(slot, real, level, preserve);
        Image::new(image.native).ok_or(images::Error::Native(image.error))
    });
    let error = match result {
        Ok(token) => {
            return Mapping {
                real: token,
                error: 0,
            };
        }
        Err(images::Error::BadContext) => EGL_BAD_CONTEXT,
        Err(images::Error::Allocation) => EGL_BAD_ALLOC,
        Err(images::Error::BadParameter | images::Error::Native(0 | EGL_SUCCESS)) => {
            EGL_BAD_PARAMETER
        }
        Err(images::Error::Native(code)) => code,
    };
    Mapping { real: 0, error }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_image(store: &Store, token: u32) -> *mut c_void {
    store.image(token).map_or(ptr::null_mut(), Image::as_ptr)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_image_destroy(store: &mut Store, token: u32, release: ReleaseImage) -> bool {
    store.destroy_image(token, |ptr| release(ptr.as_ptr()))
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_image_release_all(store: &mut Store, release: ReleaseImage) -> bool {
    store.release_images(|ptr| release(ptr.as_ptr()))
}

fn egl_status(error: pbuffers::Error) -> u32 {
    match error {
        pbuffers::Error::Allocation => EGL_BAD_ALLOC,
        pbuffers::Error::BadContext => EGL_BAD_CONTEXT,
        pbuffers::Error::BadSurface => EGL_BAD_SURFACE,
        pbuffers::Error::Native(code) => code,
    }
}

fn transfer(code: u32) -> pbuffers::Result<()> {
    match code {
        EGL_SUCCESS => Ok(()),
        0 => Err(pbuffers::Error::Allocation),
        _ => Err(pbuffers::Error::Native(code)),
    }
}

#[repr(C)]
pub struct PbufferOps {
    fail_allocation: extern "C" fn(bool) -> bool,
    capture: unsafe extern "C" fn(Target, bool, *mut u8, *mut u8) -> u32,
    load: unsafe extern "C" fn(Target, bool, bool, *const u8, *const u8) -> u32,
    release: extern "C" fn(Native, u32, u32, u32),
}

impl Driver for PbufferOps {
    fn fail_allocation(&self, depth: bool) -> bool {
        (self.fail_allocation)(depth)
    }

    fn capture(&self, t: Target, temporary: bool, out: &mut Planes) -> pbuffers::Result<()> {
        out.check_extent(t)?;
        // SAFETY: both private planes cover this checked target. The callback
        // writes them synchronously, without borrowing the store again.
        transfer(unsafe {
            (self.capture)(t, temporary, out.color.as_mut_ptr(), out.depth.as_mut_ptr())
        })
    }

    fn load(
        &self,
        t: Target,
        new_backing: bool,
        new_fbo: bool,
        pixels: Option<&Planes>,
    ) -> pbuffers::Result<()> {
        let (color, depth) = if let Some(p) = pixels {
            p.check_extent(t)?;
            (p.color.as_ptr(), p.depth.as_ptr())
        } else {
            (ptr::null(), ptr::null())
        };
        // SAFETY: a saved pair belongs to this same immutable surface extent.
        // Mesa reads both planes before returning, or neither for a new surface.
        transfer(unsafe { (self.load)(t, new_backing, new_fbo, color, depth) })
    }

    fn release(&self, owner: Native, fbo: u32, color: u32, depth: u32) {
        (self.release)(owner, fbo, color, depth);
    }
}

#[repr(C)]
pub struct EglOps {
    pbuffers: PbufferOps,
    create_context: extern "C" fn(Native, u32) -> u32,
    destroy_context: extern "C" fn(u32),
    create_window: extern "C" fn(u32) -> u32,
    destroy_window: extern "C" fn(u32),
    activate: extern "C" fn(Native, Activation) -> u32,
    finish: extern "C" fn(u32, u32, u32) -> u32,
    release_buffer: extern "C" fn(u32),
}

impl display::Driver for EglOps {
    fn transfers(&self) -> &impl Driver {
        &self.pbuffers
    }
    fn create_context(&self, ctx: Native, share: u32) -> pbuffers::Result<()> {
        transfer((self.create_context)(ctx, share))
    }
    fn destroy_context(&self, slot: u32) {
        (self.destroy_context)(slot)
    }
    fn create_window(&self, slot: u32) -> pbuffers::Result<()> {
        transfer((self.create_window)(slot))
    }
    fn destroy_window(&self, slot: u32) {
        (self.destroy_window)(slot)
    }
    fn activate(&self, binding: Native, mode: Activation) -> pbuffers::Result<()> {
        transfer((self.activate)(binding, mode))
    }
    fn finish(&self, fbo: u32, width: u32, height: u32) -> pbuffers::Result<()> {
        transfer((self.finish)(fbo, width, height))
    }
    fn release_buffer(&self, buffer: u32) {
        (self.release_buffer)(buffer)
    }
}

#[repr(C)]
pub struct CreatedContext {
    token: u32,
    group: u32,
    error: u32,
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_create_context(
    store: &mut Store,
    share: u32,
    driver: &EglOps,
) -> CreatedContext {
    match store.create_context(ContextId(share), driver) {
        Ok((id, group)) => CreatedContext {
            token: id.0,
            group,
            error: 0,
        },
        Err(e) => CreatedContext {
            token: 0,
            group: 0,
            error: egl_status(e),
        },
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_create_surface(
    store: &mut Store,
    width: u32,
    height: u32,
    window: bool,
    driver: &EglOps,
) -> Mapping {
    match store.create_surface(width, height, window, driver) {
        Ok(id) => Mapping {
            real: id.0,
            error: 0,
        },
        Err(e) => Mapping {
            real: 0,
            error: egl_status(e),
        },
    }
}

fn status(result: pbuffers::Result<()>) -> u32 {
    result.map_or_else(egl_status, |()| EGL_SUCCESS)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_destroy_context(store: &mut Store, id: u32, driver: &EglOps) -> u32 {
    status(store.destroy_context(ContextId(id), false, driver))
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_destroy_surface(store: &mut Store, id: u32, driver: &EglOps) -> u32 {
    status(store.destroy_surface(SurfaceId(id), driver))
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_terminate(store: &mut Store, driver: &EglOps) -> u32 {
    status(store.terminate(driver))
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_make_current(
    store: &mut Store,
    id: u32,
    draw: u32,
    read: u32,
    driver: &EglOps,
) -> u32 {
    status(store.make_current(ContextId(id), SurfaceId(draw), SurfaceId(read), driver))
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_select_batch(
    store: &mut Store,
    id: u32,
    draw: u32,
    read: u32,
    driver: &EglOps,
) -> u32 {
    match store.select_batch(ContextId(id), SurfaceId(draw), SurfaceId(read), driver) {
        Err(pbuffers::Error::BadContext | pbuffers::Error::BadSurface) => 0,
        result => status(result),
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_swap_window(store: &Store, id: u32, draw: u32) -> u32 {
    store
        .swap_window(ContextId(id), SurfaceId(draw))
        .unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_target(store: &Store, id: u32, read: bool, default_only: bool) -> u32 {
    store
        .target(ContextId(id), read, default_only)
        .unwrap_or(u32::MAX)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_private_cursor(store: &Store) -> u32 {
    store.private_cursor()
}

/// # Safety
/// out points at count writable words in the worker's reply buffer. The
/// worker validates the request length and owns the channel until its reply.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_generate(
    store: &mut Store,
    id: u32,
    tag: u32,
    count: u32,
    out: *mut u32,
) -> bool {
    if count > wire::VECTOR || (count != 0 && out.is_null()) {
        return false;
    }
    let emit = |i, n| {
        // SAFETY: i < count. Do not construct Rust references to shared RAM.
        unsafe { out.add(i).write_unaligned(n) }
    };
    if tag == 3 {
        store
            .generate_buffers(ContextId(id), count as usize, emit)
            .is_ok()
    } else {
        kind(tag)
            .and_then(|k| store.generate(ContextId(id), k, count as usize, emit))
            .is_ok()
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_bind(
    store: &mut Store,
    id: u32,
    tag: u32,
    name: u32,
    target: u32,
    unit: u32,
    fail_object: bool,
    fail_slot: bool,
) -> Mapping {
    let failure = Failure {
        object: fail_object,
        slot: fail_slot,
    };
    kind(tag)
        .and_then(|k| store.bind(ContextId(id), k, name, target, unit, failure))
        .into()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_delete(store: &mut Store, id: u32, tag: u32, name: u32) -> u32 {
    kind(tag)
        .ok()
        .and_then(|k| store.delete(ContextId(id), k, name))
        .unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_attach(
    store: &mut Store,
    id: u32,
    tag: u32,
    name: u32,
    slot: u32,
    target: u32,
    level: i32,
) -> Mapping {
    kind(tag)
        .and_then(|k| store.attach(ContextId(id), k, name, slot, target, level))
        .into()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_current_fbo(store: &Store, id: u32) -> Framebuffer {
    let (name, real) = store.current(ContextId(id)).unwrap_or_default();
    Framebuffer { name, real }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_real(store: &Store, id: u32, tag: u32, name: u32) -> u32 {
    if tag == 3 {
        return store.buffer_real(ContextId(id), name).unwrap_or(0);
    }
    kind(tag)
        .ok()
        .and_then(|k| store.real(ContextId(id), k, name))
        .unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_visible(store: &Store, id: u32, tag: u32, real: u32) -> u32 {
    kind(tag)
        .ok()
        .and_then(|k| store.visible(ContextId(id), k, real))
        .unwrap_or(0)
}

/// # Safety
/// out points at six writable words in the local appgl probe result.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_stats(store: &Store, id: u32, tag: u32, out: *mut u32) -> bool {
    if out.is_null() {
        return false;
    }
    let Ok(stats) = kind(tag).and_then(|k| store.stats(ContextId(id), k)) else {
        return false;
    };
    // SAFETY: the worker passes its own aligned array, separate from Store.
    unsafe { ptr::copy_nonoverlapping(stats.as_ptr(), out, stats.len()) };
    true
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_bound_buffer(store: &Store, id: u32, slot: u32) -> u32 {
    store.bound(ContextId(id), slot as usize).unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_bind_buffer(
    store: &mut Store,
    id: u32,
    slot: u32,
    name: u32,
    real: u32,
) -> bool {
    store
        .bind_buffer(ContextId(id), slot as usize, name, real)
        .is_ok()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_delete_buffer(store: &mut Store, id: u32, name: u32) -> u32 {
    store.delete_buffer(ContextId(id), name).unwrap_or(0)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_reap_buffers(
    store: &mut Store,
    id: u32,
    release: extern "C" fn(u32),
) -> bool {
    store.reap_buffers(ContextId(id), |r| release(r)).is_ok()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_pixel_store(store: &mut Store, id: u32, name: u32, value: u32) -> bool {
    store.pixel_store(ContextId(id), name, value)
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_pixel_bytes(
    store: &Store,
    id: u32,
    op: u32,
    rect: Rect,
    payload: u32,
) -> i32 {
    store
        .pixel_bytes(ContextId(id), op, rect, payload)
        .map_or(-1, |n| n as i32)
}

/// # Safety
/// The input packet contains `bytes` readable bytes. The callback consumes
/// width × width RGBA pixels synchronously and must not retain the pointer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_pvrtc_upload(
    width: u32,
    bytes: u32,
    rgba: bool,
    data: *const u8,
    upload: unsafe extern "C" fn(u32, *const u8),
) -> u32 {
    if data.is_null() {
        return GL_INVALID_OPERATION;
    }
    match pvrtc::decode(width, bytes, rgba, |offset| {
        debug_assert!(offset + 8 <= bytes as usize);
        // SAFETY: the power-of-two block grid maps onto exactly bytes/8
        // eight-byte blocks. Copy one block without borrowing shared memory.
        unsafe { data.add(offset).cast::<[u8; 8]>().read() }
    }) {
        Ok(pixels) => {
            // SAFETY: decode produced width² consecutive four-byte pixels.
            unsafe { upload(width, pixels.as_ptr().cast()) };
            0
        }
        Err(Error::Invalid) => GL_INVALID_OPERATION,
        Err(Error::NoMemory) => GL_OUT_OF_MEMORY,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_enable_array(store: &mut Store, id: u32, index: u32, enabled: bool) -> bool {
    store.enable_array(ContextId(id), index, enabled).is_ok()
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_vertex_format(store: &Store, id: u32, index: u32) -> Format {
    store
        .vertex_format(ContextId(id), index)
        .unwrap_or_default()
}

#[repr(C)]
pub struct VertexBinding {
    data: *const u32,
    buffer: u32,
    error: u32,
}

/// # Safety
/// data covers bytes readable packet bytes when nonempty. The returned client
/// pointer belongs to this attribute's private heap allocation. Mesa may read
/// it for draws before the next pointer update or context close. The worker
/// must bind the new pointer before issuing any draw and never write to it.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_vertex_pointer(
    store: &mut Store,
    id: u32,
    input: Input,
    bytes: u32,
    data: *const u8,
    fail: bool,
) -> VertexBinding {
    let mut binding = VertexBinding {
        data: ptr::null(),
        buffer: 0,
        error: 0,
    };
    if bytes != 0 && data.is_null() {
        binding.error = GL_INVALID_OPERATION;
        return binding;
    }
    match store.vertex_pointer(ContextId(id), input, bytes, fail, |words| {
        // SAFETY: the checked destination contains ceil(bytes / 4) private
        // words. Never form a Rust reference to the shared input packet.
        unsafe { ptr::copy_nonoverlapping(data, words.as_mut_ptr().cast(), bytes as usize) };
    }) {
        Ok(Pointer::Client(words)) => binding.data = words.as_ptr(),
        Ok(Pointer::Buffer(real)) => binding.buffer = real,
        Ok(Pointer::Missing) => {}
        Err(Error::NoMemory) => binding.error = GL_OUT_OF_MEMORY,
        Err(Error::Invalid) => binding.error = GL_INVALID_OPERATION,
    }
    binding
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_draw_arrays(store: &Store, id: u32, first: u32, count: u32) -> Draw {
    store.draw_arrays(ContextId(id), first, count)
}

/// # Safety
/// A nonempty inline index packet covers bytes readable bytes. No pointer is
/// retained. The element-buffer variant reads only the worker's private copy.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_draw_elements(
    store: &Store,
    id: u32,
    args: Elements,
    bytes: u32,
    data: *const u8,
) -> Draw {
    if bytes != 0 && data.is_null() {
        return Draw::Invalid;
    }
    store.draw_elements(ContextId(id), args, bytes, |i| {
        // SAFETY: only called for inline indices, after checking their full
        // extent. Read single bytes because the base can be unaligned.
        unsafe { data.add(i).read() }
    })
}

/// # Safety
/// A non-null data pointer covers size readable bytes in the validated input
/// packet. submit consumes them synchronously and must not re-enter the store.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_upload(
    store: &mut Store,
    id: u32,
    slot: u32,
    target: u32,
    size: u32,
    data: *const u8,
    usage: u32,
    submit: unsafe extern "C" fn(u32, u32, *const u8, u32) -> u32,
) -> u32 {
    if size > wire::BATCH {
        return GL_OUT_OF_MEMORY;
    }
    let result = store.upload(
        ContextId(id),
        slot as usize,
        size as usize,
        |dest| {
            if !data.is_null() {
                // SAFETY: the destination is private, newly allocated and sized to this packet.
                unsafe { ptr::copy_nonoverlapping(data, dest.as_mut_ptr(), dest.len()) }
            }
        },
        || {
            // SAFETY: same validated input. Only the C worker talks to Mesa.
            unsafe { submit(target, size, data, usage) }
        },
    );
    match result {
        Ok(gl_error) => gl_error,
        Err(Error::NoMemory) => GL_OUT_OF_MEMORY,
        Err(Error::Invalid) => GL_INVALID_OPERATION,
    }
}

/// # Safety
/// data covers size readable bytes, disjoint from the store's private storage.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_sub_data(
    store: &mut Store,
    id: u32,
    slot: u32,
    offset: u32,
    size: u32,
    data: *const u8,
) {
    if data.is_null() || size == 0 || size > wire::BATCH {
        return;
    }
    // Mesa reports invalid ranges. Do not touch the shadow on a rejected range.
    let _ = store.patch(
        ContextId(id),
        slot as usize,
        offset as usize,
        size as usize,
        |dest| {
            // SAFETY: dest is the checked subrange of the bound buffer.
            unsafe { ptr::copy_nonoverlapping(data, dest.as_mut_ptr(), dest.len()) }
        },
    );
}

/// # Safety
/// out points at three aligned writable words in the worker's local probe.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gles_buffer_stats(store: &Store, out: *mut u32) {
    // SAFETY: the caller provides a private array disjoint from Store.
    unsafe { ptr::copy_nonoverlapping(store.buffer_stats().as_ptr(), out, 3) };
}

#[unsafe(no_mangle)]
pub extern "C" fn gles_bound_name(store: &Store, id: u32, slot: u32) -> u32 {
    store.bound_name(ContextId(id), slot as usize).unwrap_or(0)
}
