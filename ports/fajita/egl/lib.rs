// SPDX-License-Identifier: GPL-2.0-or-later
//! Private ABI of both ARMv7 EGL adapters. See egl_objects.h.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

mod display;
mod images;
#[cfg(test)]
mod tests;

use display::{Binding, Changes, Display, Driver, LIMIT};
use images::{Image, Texture, UNITS};

const _: () = {
    assert!(size_of::<Display>() == 4 * (2 + LIMIT * (10 + 2 * UNITS)));
    assert!(align_of::<Display>() == 4);
    assert!(size_of::<Binding>() == 12 && size_of::<Changes>() == 16);
    assert!(size_of::<Texture>() == 12 && size_of::<Image>() == 12);
};

#[unsafe(no_mangle)]
pub extern "C" fn fegl_initialized(d: &Display) -> bool {
    d.initialized()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_closing(d: &Display) -> bool {
    d.closing()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_initialize(d: &mut Display) {
    d.initialize()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_terminate(d: &mut Display, ops: &Driver) -> Changes {
    d.terminate(ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_create_context(
    d: &mut Display,
    ops: &Driver,
    share: u32,
    error: &mut u32,
) -> u32 {
    *error = 0;
    d.create_context(share, ops).unwrap_or_else(|e| {
        *error = e;
        0
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_context_token(d: &Display, handle: u32) -> u32 {
    d.context_token(handle)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_has_surface_slot(d: &Display) -> bool {
    d.next_surface().is_some()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_create_surface(
    d: &mut Display,
    ops: &Driver,
    width: u32,
    height: u32,
    window: bool,
    index: &mut u32,
    error: &mut u32,
) -> u32 {
    match d.create_surface(width, height, window, ops) {
        Ok((i, h)) => {
            *error = 0;
            *index = i as u32;
            h
        }
        Err(e) => {
            *error = e;
            0
        }
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_surface_token(
    d: &Display,
    handle: u32,
    current: bool,
    index: &mut u32,
) -> u32 {
    if let Some((i, token)) = d.surface(handle, current) {
        *index = i as u32;
        token
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_destroy(
    d: &mut Display,
    ops: &Driver,
    handle: u32,
    context: bool,
) -> Changes {
    d.destroy(handle, context, ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_bind(
    d: &mut Display,
    ops: &Driver,
    previous: u32,
    next: Binding,
) -> Changes {
    d.bind(previous, next, ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_binding(d: &Display, current: u32) -> Binding {
    d.binding(current)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_drain(d: &mut Display, ops: &Driver) -> Changes {
    d.drain(ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_select(d: &mut Display, current: u32, unit: u32) {
    d.select(current, unit)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_unit(d: &Display, current: u32) -> u32 {
    d.unit(current)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_texture(d: &Display, current: u32) -> Texture {
    d.texture(current)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_bind_texture(d: &mut Display, current: u32, name: u32) -> Texture {
    d.bind_texture(current, name)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_delete_texture(d: &mut Display, current: u32, name: u32) -> Texture {
    d.delete_texture(current, name)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_bound_unit(d: &Display, current: u32, key: Texture) -> u32 {
    d.bound_unit(current, key).unwrap_or(UNITS) as u32
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_retained(d: &Display, key: Texture) -> bool {
    d.retained(key)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_publish(image: &mut Image, next: &mut u32) -> u32 {
    image.publish(next)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_retain(image: &mut Image) -> bool {
    image.retain()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_defer(image: &mut Image) {
    image.defer()
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_release(image: &mut Image, handle: bool) -> u32 {
    image.release(handle)
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    // SAFETY: only an internal invariant failure reaches libc abort.
    unsafe { abort() }
}
