// SPDX-License-Identifier: GPL-2.0-or-later
//! Foreground window `_NET_WM_PID` cache and PropertyChange watch table.
//! Windows that cannot fit in the watch table are never cached or served
//! from cache, so subsequent PID updates are always observed.
#![forbid(unsafe_code)]

pub const PID_CACHE_CAP: usize = 32;

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct PidCacheEntry {
    pub window: u64,
    pub pid: u64,
    pub seen: i32,
    pub _pad: i32,
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct PidWatchEntry {
    pub window: u64,
    pub seen: i32,
    pub _pad: i32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PidCache {
    pub entries: [PidCacheEntry; PID_CACHE_CAP],
    pub watched: [PidWatchEntry; PID_CACHE_CAP],
}

impl Default for PidCache {
    fn default() -> Self {
        Self {
            entries: [PidCacheEntry::default(); PID_CACHE_CAP],
            watched: [PidWatchEntry::default(); PID_CACHE_CAP],
        }
    }
}

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct PidLookup {
    pub pid: u64,
    pub need_watch: i32,
    pub cacheable: i32,
}

impl PidCache {
    pub fn begin_scan(&mut self) {
        for entry in &mut self.entries {
            entry.seen = 0;
        }
        for watch in &mut self.watched {
            watch.seen = 0;
        }
    }

    /// Drop any cached PID on property/map/unmap notifications while keeping
    /// the watch slot intact.
    pub fn invalidate_property(&mut self, window: u64) {
        for entry in &mut self.entries {
            if entry.window == window {
                *entry = PidCacheEntry::default();
            }
        }
    }

    /// Drop both cached PID and watch slot on destroy/create notifications so
    /// client exit and XID reuse always start fresh.
    pub fn invalidate_window(&mut self, window: u64) {
        self.invalidate_property(window);
        for watch in &mut self.watched {
            if watch.window == window {
                *watch = PidWatchEntry::default();
            }
        }
    }

    fn is_watched(&self, window: u64) -> bool {
        self.watched.iter().any(|w| w.window == window)
    }

    /// Ensure `window` has a watch slot before serving any cached PID.
    /// If the watch table is full, drop any stale entry for `window` and
    /// mark the lookup non-cacheable.
    pub fn prepare_lookup(&mut self, window: u64) -> PidLookup {
        if window == 0 {
            return PidLookup::default();
        }
        let mut need_watch = 0;
        let mut watched_ok = false;
        let mut free_watch = None;
        for (idx, watch) in self.watched.iter_mut().enumerate() {
            if watch.window == window {
                watch.seen = 1;
                watched_ok = true;
                break;
            }
            if free_watch.is_none() && watch.window == 0 {
                free_watch = Some(idx);
            }
        }
        if !watched_ok {
            if let Some(idx) = free_watch {
                self.watched[idx] = PidWatchEntry {
                    window,
                    seen: 1,
                    _pad: 0,
                };
                need_watch = 1;
            } else {
                self.invalidate_property(window);
                return PidLookup {
                    pid: 0,
                    need_watch: 0,
                    cacheable: 0,
                };
            }
        }
        for entry in &mut self.entries {
            if entry.window == window && entry.pid != 0 {
                entry.seen = 1;
                return PidLookup {
                    pid: entry.pid,
                    need_watch,
                    cacheable: 1,
                };
            }
        }
        PidLookup {
            pid: 0,
            need_watch,
            cacheable: 1,
        }
    }

    /// Store a non-zero PID only if `window` is actively watched.
    pub fn store(&mut self, window: u64, pid: u64) {
        if window == 0 || pid == 0 || !self.is_watched(window) {
            return;
        }
        let mut free_slot = None;
        for (idx, entry) in self.entries.iter_mut().enumerate() {
            if entry.window == window {
                entry.pid = pid;
                entry.seen = 1;
                return;
            }
            if free_slot.is_none() && entry.window == 0 {
                free_slot = Some(idx);
            }
        }
        if let Some(idx) = free_slot {
            self.entries[idx] = PidCacheEntry {
                window,
                pid,
                seen: 1,
                _pad: 0,
            };
        }
    }

    /// Sweep entries and watches not observed during the current scan, and
    /// drop any entry whose watch was swept.
    pub fn end_scan(&mut self) {
        for watch in &mut self.watched {
            if watch.window != 0 && watch.seen == 0 {
                let w = watch.window;
                *watch = PidWatchEntry::default();
                for entry in &mut self.entries {
                    if entry.window == w {
                        *entry = PidCacheEntry::default();
                    }
                }
            }
        }
        for entry in &mut self.entries {
            if entry.window != 0 && entry.seen == 0 {
                *entry = PidCacheEntry::default();
            }
        }
    }
}
