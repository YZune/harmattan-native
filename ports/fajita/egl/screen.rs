// SPDX-License-Identifier: GPL-2.0-or-later
//! Match the ARGB32 automatic redirect used by the compositor. A second
//! full XRender Src operation must reach the RGB24 screen before scanout.
#![deny(unsafe_op_in_unsafe_fn)]

#[unsafe(no_mangle)]
pub extern "C" fn screen_layout(pitch: u32, bytes: i64) -> u32 {
    crate::dmabuf::screen_layout(pitch, bytes)
}

// Xorg rotates through a small set of GBM objects. Retain only mappings
// whose CPU access has ended. The open fd prevents inode reuse. Rust only
// moves the opaque address, never dereferences the server's pixels.
#[repr(C)]
#[derive(Default)]
pub struct Mapping {
    device: u64,
    inode: u64,
    length: u32,
    fd: i32,
    pixels: *mut core::ffi::c_void,
}

#[repr(C)]
#[derive(Default)]
pub struct Mappings {
    idle: [Mapping; 3],
    next: u32,
    reused: u32,
}

const _: () = assert!(size_of::<Mapping>() == 32 && size_of::<Mappings>() == 104);

// Keep the new descriptor in the pixmap. On a hit the old pin belongs
// to the caller again. A miss leaves the incoming descriptor untouched.
#[unsafe(no_mangle)]
pub extern "C" fn screen_reuse(maps: &mut Mappings, view: &mut Mapping) -> i32 {
    if view.inode == 0 || view.length == 0 || view.fd < 0 || !view.pixels.is_null() {
        return -1;
    }
    for old in &mut maps.idle {
        if old.device == view.device && old.inode == view.inode && old.length == view.length {
            let prior = core::mem::take(old);
            view.pixels = prior.pixels;
            maps.reused = maps.reused.saturating_add(1);
            return prior.fd;
        }
    }
    -1
}

// Return the evicted mapping to C for munmap and close. In particular,
// never retain a mapping without an independently verified identity.
#[unsafe(no_mangle)]
pub extern "C" fn screen_retire(maps: &mut Mappings, view: &mut Mapping) {
    if view.inode == 0 || view.length == 0 || view.fd < 0 || view.pixels.is_null() {
        return;
    }
    let index = maps
        .idle
        .iter()
        .position(|v| v.length == 0)
        .unwrap_or_else(|| {
            let i = maps.next as usize;
            maps.next = ((i + 1) % maps.idle.len()) as u32;
            i
        });
    core::mem::swap(&mut maps.idle[index], view);
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct Target {
    x: i32,
    y: i32,
    width: u32,
    height: u32,
    depth: u32,
    bits: u32,
    viewable: u32,
    backing: u32,
    boxes: u32,
    clip: [i32; 4],
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_covers(t: &Target) -> bool {
    (t.x, t.y, t.width, t.height) == (0, 0, 854, 480)
        && (t.depth, t.bits) == (32, 32)
        && t.viewable == 1
        && t.backing == 1
        && t.boxes == 1
        && t.clip == [0, 0, 854, 480]
}

#[repr(C)]
#[derive(Default)]
pub struct Scene {
    pub published: u32,
    pub copies: u32,
    pub current: u32,
    ticket: [u32; 2],
}

// While either source is on loan, unrelated X requests may run. Before
// the next write, replacement, sample or reset, consume this ticket once.
#[unsafe(no_mangle)]
pub extern "C" fn screen_lend(scene: &mut Scene, low: u32, high: u32) -> bool {
    if scene.ticket != [0, 0] || low | high == 0 {
        return false;
    }
    scene.ticket = [low, high];
    true
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_recall(scene: &mut Scene, ticket: &mut [u32; 2]) -> bool {
    *ticket = core::mem::take(&mut scene.ticket);
    *ticket != [0, 0]
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_changed(scene: &mut Scene) {
    scene.current = 0;
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_published(scene: &mut Scene) {
    scene.published = scene.published.wrapping_add(1).max(1);
    screen_changed(scene);
}

// Any damage to either pixmap revokes equivalence. Even a new compositor
// frame can be coalesced before Xorg's automatic update runs.
#[unsafe(no_mangle)]
pub extern "C" fn screen_copied(scene: &mut Scene, t: &Target, exact: bool) {
    if exact && screen_covers(t) {
        scene.copies = scene.copies.saturating_add(1);
        scene.current = scene.published;
    }
}

// Bound the entire source handoff, including interrupted waits and the
// optional sync_file. Leave room for the existing 300 ms Vulkan timeout.
#[unsafe(no_mangle)]
pub extern "C" fn screen_remaining(start: u32, now: u32) -> i32 {
    500u32.saturating_sub(now.wrapping_sub(start)) as i32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reuse_exactly_one_ended_mapping_with_the_same_storage_and_extent() {
        let mut cache = Mappings::default();
        let new = |device, inode, length, fd| Mapping {
            device,
            inode,
            length,
            fd,
            ..Mapping::default()
        };
        let address = core::ptr::dangling_mut();
        for fd in 10..14 {
            let mut view = new(2, fd as u64, 480 * 3584, fd);
            view.pixels = address;
            screen_retire(&mut cache, &mut view);
            if fd == 13 {
                assert_eq!((view.fd, view.pixels), (10, address));
            } else {
                assert_eq!(view.length, 0);
            }
        }
        for mut miss in [
            new(2, 10, 480 * 3584, 20),
            new(3, 11, 480 * 3584, 20),
            new(2, 11, 480 * 3456, 20),
            new(2, 0, 480 * 3584, 20),
        ] {
            assert_eq!(screen_reuse(&mut cache, &mut miss), -1);
            assert!(miss.pixels.is_null());
        }
        let mut hit = new(2, 11, 480 * 3584, 21);
        assert_eq!(screen_reuse(&mut cache, &mut hit), 11);
        assert_eq!((hit.fd, hit.pixels), (21, address));
        assert_eq!(
            screen_reuse(&mut cache, &mut new(2, 11, 480 * 3584, 22)),
            -1
        );
        screen_retire(&mut cache, &mut hit);
        assert_eq!((hit.length, cache.reused), (0, 1));
        let mut unpinned = new(2, 0, 480 * 3584, 22);
        unpinned.pixels = address;
        screen_retire(&mut cache, &mut unpinned);
        assert_eq!((unpinned.fd, unpinned.pixels), (22, address));
    }

    #[test]
    fn writes_must_recover_the_previous_loan_exactly_once() {
        let mut scene = Scene::default();
        let mut ticket = [1, 1];
        assert!(!screen_recall(&mut scene, &mut ticket));
        assert!(!screen_lend(&mut scene, 0, 0));
        assert!(screen_lend(&mut scene, 1, 9));
        assert!(!screen_lend(&mut scene, 5, 6));
        assert!(screen_recall(&mut scene, &mut ticket));
        assert_eq!(ticket, [1, 9]);
        assert!(!screen_recall(&mut scene, &mut ticket));
        assert!(screen_lend(&mut scene, 5, 6));
    }

    #[test]
    fn interruptions_do_not_restart_the_deadline() {
        assert_eq!(screen_remaining(u32::MAX - 19, 27), 453);
        assert_eq!(screen_remaining(10, 510), 0);
        assert_eq!(screen_remaining(10, 511), 0);
    }

    #[test]
    fn clip_and_redirect_are_authoritative() {
        let full = Target {
            x: 0,
            y: 0,
            width: 854,
            height: 480,
            depth: 32,
            bits: 32,
            viewable: 1,
            backing: 1,
            boxes: 1,
            clip: [0, 0, 854, 480],
        };
        assert!(screen_covers(&full));
        let mut scene = Scene::default();
        screen_published(&mut scene);
        screen_copied(&mut scene, &full, false);
        assert_eq!(scene.current, 0);
        screen_copied(&mut scene, &full, true);
        assert_eq!(scene.current, 1);
        screen_changed(&mut scene);
        assert_eq!(scene.current, 0);
        screen_published(&mut scene);
        for other in [
            Target { x: -1, ..full },
            Target {
                height: 479,
                ..full
            },
            Target { depth: 24, ..full },
            Target {
                viewable: 0,
                ..full
            },
            Target { backing: 0, ..full },
            Target { boxes: 2, ..full },
            Target {
                clip: [0, 0, 853, 480],
                ..full
            },
        ] {
            assert!(!screen_covers(&other));
            screen_copied(&mut scene, &other, true);
            assert_eq!(scene.current, 0);
        }
        screen_copied(&mut scene, &full, true);
        assert_eq!(scene.current, 2);
    }
}
