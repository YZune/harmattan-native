// SPDX-License-Identifier: GPL-2.0-or-later
//! Private entry points for gles-client.c. The GL mutex covers each
//! operation through the last synchronous channel callback.
use super::buffers::Client;
use super::draw::{Draw, VECTOR};
use super::locations::NAME;
use super::packet::{BATCH, MAX_DATA, fgl_string_bytes};
use super::vertices::{Format, Packet};
use alloc::alloc::{Layout, alloc};
use alloc::boxed::Box;
use core::ptr;

const _: () = {
    assert!(size_of::<Format>() == 16 && size_of::<Draw>() == 12);
    assert!(size_of::<Packet>() == 32 + size_of::<*const u8>());
};

#[unsafe(no_mangle)]
pub extern "C" fn fgl_new() -> *mut Client {
    // SAFETY: nonempty layout. The caller receives either a fresh Client
    // for fgl_free or a null pointer on allocation failure.
    unsafe {
        let p = alloc(Layout::new::<Client>()).cast::<Client>();
        if !p.is_null() {
            p.write(Client::default());
        }
        p
    }
}

/// # Safety
/// The caller returns the unique live pointer from fgl_new exactly once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_free(p: *mut Client) {
    // SAFETY: C retains no references after display teardown.
    unsafe { drop(Box::from_raw(p)) }
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_attach(s: &mut Client, token: u32, group: u32) -> bool {
    s.attach(token, group)
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_detach(s: &mut Client, token: u32, last: bool) {
    s.detach(token, last);
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_has_context(s: Option<&Client>, token: u32) -> bool {
    s.is_some_and(|s| s.context(token).is_some())
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_pixel_store(s: Option<&mut Client>, token: u32, name: u32, value: u32) {
    if let Some(c) = s.and_then(|s| s.context_mut(token)) {
        c.pixels.set(name, value);
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_pixel_alignment(s: Option<&Client>, token: u32, name: u32) -> u32 {
    s.and_then(|s| s.context(token))
        .map_or(4, |c| c.pixels.alignment(name))
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_forget_locations(s: Option<&mut Client>, token: u32, program: u32) {
    if let Some(s) = s
        && let Some(c) = s.context(token)
    {
        s.locations.forget(c.group, Some(program));
    }
}

type Query = extern "C" fn(u32, u32, *const u8, u32) -> i32;

/// # Safety
/// A non-null name is readable through its NUL or VECTOR bytes. The
/// synchronous callback only submits a packet and never re-enters s.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_location(
    s: Option<&mut Client>,
    token: u32,
    op: u32,
    program: u32,
    name: *const u8,
    issue: Query,
) -> i32 {
    // SAFETY: the caller supplies the same bounded name as glBindAttribLocation.
    let bytes = unsafe { fgl_string_bytes(name, VECTOR) };
    let send = || issue(op, program, name, bytes);
    if bytes == 0 || bytes as usize > NAME {
        return send();
    }
    let Some(s) = s else { return send() };
    let Some(c) = s.context(token) else {
        return send();
    };
    // SAFETY: the bounded scan read these bytes, including the terminator.
    let key = unsafe { core::slice::from_raw_parts(name, bytes as usize) };
    s.locations.query(c.group, op, program, key, send)
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_stats(s: &Client, objects: &mut u32, bytes: &mut u32) {
    (*objects, *bytes) = s.stats();
}

type Bind = extern "C" fn(u32, u32, bool) -> bool;
type Upload = extern "C" fn(u32, u32, *const u8, u32, *mut u8) -> bool;
type Emit = extern "C" fn(&Packet, u32);

#[unsafe(no_mangle)]
pub extern "C" fn fgl_bind(
    s: &mut Client,
    token: u32,
    target: u32,
    name: u32,
    fail: bool,
    issue: Bind,
) -> bool {
    s.bind(token, target, name, fail, |sync| issue(target, name, sync))
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_delete(s: &mut Client, token: u32, name: u32) {
    s.delete(token, name);
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_data(
    s: Option<&mut Client>,
    token: u32,
    target: u32,
    size: u32,
    data: *const u8,
    usage: u32,
    fail: bool,
    issue: Upload,
) -> bool {
    if size > BATCH || (!data.is_null() && size > MAX_DATA) {
        return false;
    }
    let send = |shadow: Option<&mut [u8]>| {
        let dest = shadow.map_or(ptr::null_mut(), <[u8]>::as_mut_ptr);
        issue(target, size, data, usage, dest)
    };
    if let Some(s) = s {
        s.upload(token, target, size as usize, fail, send)
    } else {
        send(None);
        true
    }
}

/// # Safety
/// src covers the size bytes just copied into the unsubmitted packet.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_sub_data(
    s: &mut Client,
    token: u32,
    target: u32,
    offset: u32,
    size: u32,
    src: *const u8,
) {
    s.patch(token, target, offset as usize, size as usize, |dst| {
        if !dst.is_empty() {
            // SAFETY: the private shadow and packet cannot overlap.
            unsafe { src.copy_to_nonoverlapping(dst.as_mut_ptr(), dst.len()) };
        }
    });
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_enable(s: &mut Client, token: u32, index: u32, enabled: bool) -> bool {
    s.context_mut(token)
        .and_then(|c| c.arrays.enable(index, enabled))
        .is_some()
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_pointer(
    s: &mut Client,
    token: u32,
    index: u32,
    format: Format,
    pointer: *const u8,
    emit: Emit,
) -> bool {
    let Some(meta) = s.define(token, index, format, pointer) else {
        return false;
    };
    emit(&meta, 0);
    true
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_get_pointer(s: &Client, token: u32, index: u32) -> *const u8 {
    s.context(token)
        .and_then(|c| c.arrays.pointer(index))
        .unwrap_or(ptr::null())
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_vertices(s: &Client, token: u32, required: u32, emit: Emit) -> bool {
    s.context(token)
        .and_then(|c| c.arrays.upload(required, |p| emit(&p, required)))
        .is_some()
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_arrays(first: u32, count: u32) -> u32 {
    Draw::arrays(first, count).map_or(0, |d| d.required)
}

/// # Safety
/// With no element buffer, the caller supplies count readable indices
/// for supported types. A bound buffer uses only the numeric offset.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_elements(
    s: &Client,
    token: u32,
    count: u32,
    kind: u32,
    ptr: *const u8,
) -> Draw {
    Draw::elements(s, token, count, kind, ptr.addr(), |i| {
        // SAFETY: only called for an in-range byte of non-null client
        // indices. Byte loads permit an unaligned short array.
        unsafe { ptr.add(i).read() }
    })
    .unwrap_or_default()
}
