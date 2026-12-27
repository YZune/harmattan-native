// SPDX-License-Identifier: GPL-2.0-or-later
//! Observe XQueryTree children in stacking order and identify the foreground
//! for the governor. mcompositor still owns focus and stacking.
#![forbid(unsafe_code)]

// Replies for a whole batch can already be on the wire when another
// client changes its window. Xlib expands event serials to unsigned long
// on this 64-bit target. An event with the tree request's own serial can
// already describe a change *after* that snapshot. Leave later changes
// queued for the next inspection instead of spinning under continuous churn.
pub fn refresh_tree(refreshed: &mut i32, tree: u64, latest: impl FnOnce() -> u64) -> bool {
    if *refreshed != 0 {
        return false;
    }
    let serial = latest();
    if serial == 0 || serial < tree {
        return false;
    }
    *refreshed = 1;
    true
}

// Only non-viewable and undersized root children are stable rejections.
// A visible window's class, PID or override-redirect bit can change without
// a root structure notification. Never cache a positive result here.
// An odd prime mixes the client and resource bits of XIDs. Collisions cost
// another query, never a false hit. Stacking order is deliberately absent.
const SLOTS: usize = 257;

#[repr(C)]
pub struct RejectedChildren {
    ids: [u64; SLOTS],
}

impl RejectedChildren {
    pub fn contains(&self, id: u64) -> bool {
        id != 0 && self.ids[id as usize % SLOTS] == id
    }

    pub fn record(&mut self, id: u64) {
        self.ids[id as usize % SLOTS] = id;
    }

    pub fn invalidate(&mut self, id: u64) {
        if self.contains(id) {
            self.ids[id as usize % SLOTS] = 0;
        }
    }
}

// Xlib owns the event queue. Batch only checked, read-only XCB requests on
// the same connection. Every submitted triple must be collected, even if
// the window goes away between QueryTree and the first reply.
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct ChildQuery {
    pub index: u32,
    pub attributes: u32,
    pub geometry: u32,
    pub class_hint: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct ChildBatch {
    pending: [ChildQuery; 32],
    cursor: u32,
    read: u32,
    queued: u32,
}

impl ChildBatch {
    pub fn next(
        &mut self,
        rejected: &RejectedChildren,
        children: &[u64],
        mut submit: impl FnMut(u32) -> ChildQuery,
    ) -> Option<ChildQuery> {
        if self.read == self.queued {
            self.read = 0;
            self.queued = 0;
            while (self.queued as usize) < self.pending.len() {
                let Some(&id) = children.get(self.cursor as usize) else {
                    break;
                };
                if !rejected.contains(id) {
                    let mut request = submit(id as u32);
                    request.index = self.cursor;
                    self.pending[self.queued as usize] = request;
                    self.queued += 1;
                }
                self.cursor += 1;
            }
        }
        if self.read >= self.queued {
            return None;
        }
        let request = *self.pending.get(self.read as usize)?;
        self.read += 1;
        Some(request)
    }
}

// Borrow a complete pair of X11 STRINGs only. For unusual WM_CLASS
// properties the caller falls back to the original XGetClassHint decoder.
pub fn class_offset(bytes: &[u8]) -> Option<usize> {
    let second = bytes.iter().position(|&b| b == 0)? + 1;
    bytes[second..].contains(&0).then_some(second)
}

#[repr(C)]
#[derive(Default)]
pub struct Foreground {
    window: u64,
    pid: u64,
    canvas_width: i32,
    canvas_height: i32,
}

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct WindowInfo {
    window: u64,
    width: i32,
    height: i32,
    depth: i32,
    input_output: i32,
    override_redirect: i32,
    home: i32,
    keyboard: i32,
    lock_surface: i32,
}

impl Foreground {
    pub fn observe(&mut self, w: &WindowInfo, lookup: impl FnOnce(u64) -> u64) {
        if w.input_output == 0
            || w.override_redirect != 0
            || w.width != self.canvas_width
            || w.height != self.canvas_height
        {
            return;
        }
        // Home obscures everything below it, even if its own PID is present.
        if w.home != 0 {
            self.window = 0;
            self.pid = 0;
        } else if w.keyboard == 0 && w.lock_surface == 0 && w.depth != 32 {
            // Query late. An overlay must not consume a PID watch slot, and
            // a client without a PID must not obscure a known foreground app.
            let pid = lookup(w.window);
            if pid != 0 {
                self.window = w.window;
                self.pid = pid;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refresh_only_for_changes_at_or_after_the_tree_request_and_only_once() {
        let tree = (1u64 << 32) + 9;
        for event in [0, 9, tree - 1, tree, tree + 2] {
            let mut refreshed = 0;
            assert_eq!(refresh_tree(&mut refreshed, tree, || event), event >= tree);
            if event < tree {
                assert!(refresh_tree(&mut refreshed, tree, || tree));
            }
            assert!(!refresh_tree(&mut refreshed, tree + 3, || panic!(
                "unbounded rescan"
            )));
        }
    }

    #[test]
    fn window_batches_use_tree_order_and_drain_every_cookie_once() {
        let mut rejected = RejectedChildren { ids: [0; SLOTS] };
        let children: std::vec::Vec<_> = (0x40_0011..0x40_00ab).rev().collect();
        for &id in children.iter().step_by(3) {
            rejected.record(id);
        }
        let mut batch = ChildBatch::default();
        let (mut submitted, mut read) = (0, 0);
        let mut replies = std::vec::Vec::new();
        while let Some(q) = batch.next(&rejected, &children, |id| {
            submitted += 1;
            ChildQuery {
                attributes: id,
                geometry: submitted,
                class_hint: id + 1,
                ..ChildQuery::default()
            }
        }) {
            read += 1;
            if read == 1 {
                assert_eq!(submitted, 32);
            }
            assert_eq!(q.geometry, read);
            assert_eq!(q.class_hint, q.attributes + 1);
            assert_eq!(u64::from(q.attributes), children[q.index as usize]);
            replies.push(q.index as usize);
        }
        assert_eq!(submitted, read);
        assert!(
            replies
                .into_iter()
                .eq((0..children.len()).filter(|i| i % 3 != 0))
        );
        assert!(
            ChildBatch::default()
                .next(&rejected, &[], |_| unreachable!())
                .is_none()
        );
    }

    #[test]
    fn class_hints_borrow_only_complete_pairs() {
        assert_eq!(class_offset(b"future\0NewApp\0"), Some(7));
        assert_eq!(class_offset(b"\0\0"), Some(1));
        for bytes in [b"".as_slice(), b"one", b"one\0", b"one\0two"] {
            assert_eq!(class_offset(bytes), None);
        }
    }

    #[test]
    fn rejected_children_follow_ids_across_restacking_and_eviction() {
        let mut cache = RejectedChildren { ids: [0; SLOTS] };
        let a = 0x20_0035;
        let b = a + SLOTS as u64;
        assert!(!cache.contains(0));
        for id in a..b {
            cache.record(id);
        }
        for id in (a..b).rev() {
            assert!(cache.contains(id));
        }
        assert!(!cache.contains(b));
        cache.record(b);
        assert!(!cache.contains(a));
        cache.invalidate(a);
        assert!(cache.contains(b));
        cache.invalidate(b);
        assert!(!cache.contains(b));
        assert!(cache.contains(a + 1));
    }

    #[test]
    fn overlays_do_not_need_pid_lookups_and_home_clears_lower_apps() {
        for (width, height) in [(854, 480), (480, 854)] {
            let mut scan = Foreground {
                canvas_width: width,
                canvas_height: height,
                ..Foreground::default()
            };
            let app = WindowInfo {
                window: 100,
                width,
                height,
                depth: 24,
                input_output: 1,
                ..WindowInfo::default()
            };
            scan.observe(&app, |w| w + 1);
            for overlay in [
                WindowInfo {
                    input_output: 0,
                    ..app
                },
                WindowInfo {
                    override_redirect: 1,
                    home: 1,
                    ..app
                },
                WindowInfo {
                    width: width - 1,
                    home: 1,
                    ..app
                },
                WindowInfo {
                    height: height + 1,
                    ..app
                },
                WindowInfo { keyboard: 1, ..app },
                WindowInfo {
                    lock_surface: 1,
                    ..app
                },
                WindowInfo { depth: 32, ..app },
            ] {
                scan.observe(&overlay, |_| unreachable!());
                assert_eq!((scan.window, scan.pid), (100, 101));
            }
            let above = WindowInfo { window: 200, ..app };
            scan.observe(&above, |_| 0);
            assert_eq!((scan.window, scan.pid), (100, 101));
            scan.observe(
                &WindowInfo {
                    home: 1,
                    depth: 32,
                    ..app
                },
                |_| unreachable!(),
            );
            assert_eq!((scan.window, scan.pid), (0, 0));
            scan.observe(&above, |_| 456);
            assert_eq!((scan.window, scan.pid), (200, 456));
        }
    }
}
