// SPDX-License-Identifier: GPL-2.0-or-later
//! EGLImage imports are serialized by XLockDisplay, including XFreePixmap
//! from outside GL. Only the GL thread changes texture siblings. A draw
//! needs no display lock to find the texture or decide whether to sample.
use super::display::Display;
use super::images::{FREE_PIXMAP, Image, KEEP, Texture};
use alloc::alloc::{Layout, alloc};
use alloc::boxed::Box;
use alloc::vec::Vec;

// C holds a nullable opaque pointer per store. Never lend a vector element
// to Xlib or GL. Each call returns a copy and ends its borrow before I/O.
type Store<T> = Option<Box<Vec<T>>>;

fn reserve<T>(store: &mut Store<T>) -> bool {
    if let Some(v) = store {
        return v.try_reserve(1).is_ok();
    }
    let mut entries = Vec::new();
    if entries.try_reserve(1).is_err() {
        return false;
    }
    // SAFETY: fresh, nonempty layout. Use the same fallible allocator as
    // the ARM32 client. The last removal drops both the box and the vector.
    unsafe {
        let p = alloc(Layout::new::<Vec<T>>()).cast::<Vec<T>>();
        if p.is_null() {
            return false;
        }
        p.write(entries);
        *store = Some(Box::from_raw(p));
    }
    true
}

fn remove<T>(store: &mut Store<T>, index: usize) -> T {
    let items = store.as_mut().unwrap();
    let item = items.remove(index);
    if items.is_empty() {
        *store = None;
    }
    item
}

// Keep the values in sync with enum pixmap_source.
const ORDINARY: u32 = 0;
pub const DIRECT_BACKING: u32 = 2;
const FINAL_BACKING: u32 = 3;

// id stays unique after the public handle dies, including across teardown.
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Import {
    pub id: u32,
    pub pixmap: u32,
    pub width: u32,
    pub height: u32,
    pub depth: u32,
    pub gl_slot: u32,
    pub source: u32,
}

pub struct Entry {
    info: Import,
    life: Image,
}

type Images = Store<Entry>;

// Reserve before asking the worker for an image. Only GL can publish or
// remove an entry. A concurrent Xlib free can only mark an existing one.
#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_reserve(images: &mut Images) -> bool {
    reserve(images)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_publish(images: &mut Images, next: &mut u32, mut info: Import) -> u32 {
    let Some(v) = images else { return 0 };
    let mut life = Image::default();
    if (info.pixmap == 0 && info.gl_slot == 0) || v.len() == v.capacity() || life.publish(next) == 0
    {
        if v.is_empty() {
            *images = None;
        }
        return 0;
    }
    if info.pixmap != 0
        && let Some(old) = v.iter().rev().find(|i| i.info.pixmap == info.pixmap)
    {
        info.source = old.info.source;
    }
    info.id = life.handle;
    v.push(Entry { info, life });
    info.id
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_lookup(images: &Images, handle: u32) -> Import {
    if handle == 0 {
        return Import::default();
    }
    images
        .as_ref()
        .and_then(|v| v.iter().rev().find(|i| i.life.handle == handle))
        .map_or(Default::default(), |i| i.info)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_defer(images: &mut Images, pixmap: u32) -> bool {
    let Some(entry) = images.as_mut().and_then(|v| {
        v.iter_mut()
            .rev()
            .find(|i| i.info.pixmap == pixmap && i.info.source != ORDINARY)
    }) else {
        return false;
    };
    entry.life.defer();
    true
}

// A zero id requests the newest remaining handle during display teardown.
// Return an XID only for the last reference across *all* its imports.
#[unsafe(no_mangle)]
pub extern "C" fn fegl_image_put(images: &mut Images, id: u32, handle: bool) -> u32 {
    let Some(v) = images else { return 0 };
    let Some(index) = v
        .iter()
        .rposition(|i| i.info.id == id || (id == 0 && handle))
    else {
        return 0;
    };
    let action = v[index].life.release(handle);
    if action == KEEP {
        return 0;
    }
    let pixmap = remove(images, index).info.pixmap;
    if action == FREE_PIXMAP && !fegl_defer(images, pixmap) {
        pixmap
    } else {
        0
    }
}

#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct Sample {
    pub image: Import,
    pub texture: Texture,
    pub damage: u32,
    pub resample: bool,
    pub pixels: *mut u8,
}

pub struct Sibling {
    sample: Sample,
    checked: Option<u32>,
}

type Links = Store<Sibling>;

const _: () = {
    assert!(size_of::<Import>() == 28);
    assert!(size_of::<Sample>() == 48 + size_of::<*mut u8>());
    assert!(size_of::<Images>() == size_of::<*mut u8>());
    assert!(size_of::<Links>() == size_of::<*mut u8>());
};

#[unsafe(no_mangle)]
pub extern "C" fn fegl_link(
    images: &mut Images,
    links: &mut Links,
    id: u32,
    texture: Texture,
    damage: u32,
    pixels: *mut u8,
) -> bool {
    let Some(i) = images
        .as_mut()
        .and_then(|v| v.iter_mut().find(|i| i.life.handle == id && id != 0))
    else {
        return false;
    };
    if i.info.pixmap == 0 || !i.life.retain() {
        return false;
    }
    if !reserve(links) {
        i.life.release(false);
        return false;
    }
    let sample = Sample {
        image: i.info,
        texture,
        damage,
        resample: false,
        pixels,
    };
    links.as_mut().unwrap().push(Sibling {
        sample,
        checked: None,
    });
    true
}

// Newest first, matching the order of imports and XDamage subscriptions.
#[unsafe(no_mangle)]
pub extern "C" fn fegl_sibling(links: &Links, index: u32) -> Sample {
    links
        .as_ref()
        .and_then(|v| v.iter().rev().nth(index as usize))
        .map_or(Default::default(), |s| s.sample)
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_unlink(links: &mut Links, key: Texture, deleted: bool) -> Sample {
    let Some(v) = links else {
        return Sample::default();
    };
    let old = if deleted { key.named() } else { key };
    let Some(index) = v.iter().rposition(|s| s.sample.texture == old) else {
        return Sample::default();
    };
    if old != key {
        // A peer still holds this instance after glDeleteTextures.
        v[index].sample.texture = key;
        return Sample::default();
    }
    remove(links, index).sample
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_reap(links: &mut Links, display: Option<&Display>) -> Sample {
    let Some(v) = links else {
        return Sample::default();
    };
    let Some(index) = v
        .iter()
        .rposition(|s| display.is_none_or(|d| !d.retained(s.sample.texture)))
    else {
        return Sample::default();
    };
    remove(links, index).sample
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_resample(links: &mut Links, key: Texture) -> bool {
    let Some(s) = links
        .as_mut()
        .and_then(|v| v.iter_mut().rev().find(|s| s.sample.texture == key))
    else {
        return false;
    };
    // Only direct or final window backing can have a last paint newer
    // than the damage event during PR1.3's temporary unbind.
    if !matches!(s.sample.image.source, DIRECT_BACKING | FINAL_BACKING) {
        return false;
    }
    s.sample.resample = true;
    s.checked = None;
    true
}

#[unsafe(no_mangle)]
pub extern "C" fn fegl_next_sample(
    links: &mut Links,
    display: &Display,
    current: u32,
    frame: u32,
    cursor: &mut u32,
    unit: &mut u32,
) -> Sample {
    let Some(v) = links else {
        return Sample::default();
    };
    for s in v.iter_mut().rev().skip(*cursor as usize) {
        *cursor += 1;
        if s.checked != Some(frame)
            && let Some(slot) = display.bound_unit(current, s.sample.texture)
        {
            *unit = slot as u32;
            s.checked = Some(frame);
            let sample = s.sample;
            s.sample.resample = false;
            return sample;
        }
    }
    Sample::default()
}
