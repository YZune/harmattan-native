// SPDX-License-Identifier: GPL-2.0-or-later
//! The bridge borrows at most one screen at once. Imports live across
//! swaps, with one open fd per cache entry to prevent inode recycling.
#![deny(unsafe_op_in_unsafe_fn)]
use crate::dmabuf::screen_layout;

#[derive(Clone, Copy, Default, Eq, PartialEq)]
#[repr(C)]
pub struct Key {
    device: u64,
    inode: u64,
    size: i64,
    pitch: u32,
}

#[derive(Default)]
#[repr(C)]
pub struct Cache {
    keys: [Key; 4],
    next: u32,
    active: u32,
}

const _: () = assert!(size_of::<Cache>() == 136);
type Bind = extern "C" fn(u32, i32, u32, i64) -> bool;

impl Cache {
    fn acquire(&mut self, key: Key, fd: i32, bind: impl FnOnce(u32, i32, u32, i64) -> bool) -> u32 {
        let length = screen_layout(key.pitch, key.size);
        if self.active != 0 || fd < 0 || key.inode == 0 || length == 0 {
            return 0;
        }
        let index = if let Some(i) = self.keys.iter().position(|k| k == &key) {
            i as u32
        } else {
            let i = self.next;
            self.keys[i as usize] = Key::default();
            if !bind(i, fd, length, key.size) {
                return 0;
            }
            self.keys[i as usize] = key;
            self.next = (i + 1) % self.keys.len() as u32;
            i
        };
        self.active = index + 1;
        self.active
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_import(cache: &mut Cache, key: &Key, fd: i32, bind: Bind) -> u32 {
    cache.acquire(*key, fd, |i, f, len, size| bind(i, f, len, size))
}

// A failed wait must never let the X server or Mesa reuse this input.
#[unsafe(no_mangle)]
pub extern "C" fn screen_release(cache: &mut Cache, completed: bool) -> bool {
    if completed {
        cache.active = 0;
    }
    completed
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_memory_type(available: u32, required: u32, count: u32) -> u32 {
    let index = (available & required).trailing_zeros();
    if index < count { index } else { 32 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_eviction_until_the_fence_and_no_stale_hit_after_a_failed_import() {
        let mut c = Cache::default();
        let key = |inode| Key {
            device: 2,
            inode,
            size: 3584 * 480,
            pitch: 3584,
        };
        for n in 1..=4 {
            assert_eq!(
                c.acquire(key(n), 4, |i, _, _, _| i as u64 + 1 == n),
                n as u32
            );
            assert_eq!(c.acquire(key(n), 4, |_, _, _, _| panic!()), 0);
            assert!(screen_release(&mut c, true));
        }
        assert_eq!(c.acquire(key(1), 9, |_, _, _, _| panic!()), 1);
        assert!(screen_release(&mut c, true));
        assert_eq!(c.acquire(key(5), 9, |_, _, _, _| false), 0);
        assert_eq!(c.acquire(key(1), 4, |i, _, _, _| i == 0), 1);
        assert!(!screen_release(&mut c, false));
        assert_eq!(c.acquire(key(3), 4, |_, _, _, _| panic!()), 0);
    }

    #[test]
    fn reject_unusable_storage() {
        assert_eq!(screen_memory_type(2, 4, 3), 32);
        assert_eq!(screen_memory_type(6, 4, 2), 32);
        assert_eq!(screen_memory_type(6, 4, 3), 2);
        let mut c = Cache::default();
        assert_eq!(c.acquire(Key::default(), 3, |_, _, _, _| panic!()), 0);
    }
}
