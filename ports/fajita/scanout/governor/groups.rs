// SPDX-License-Identifier: GPL-2.0-or-later
//! PID 1 places processes once. The display thread changes the same groups'
//! utilization floors, independently of which applications are installed.
#![forbid(unsafe_code)]

use super::boost::{BOOST_IDLE, BOOST_INTERACT, BOOST_LAUNCH};
use core::ffi::CStr;

pub struct Group {
    pub name: &'static CStr,
    pub weight: &'static CStr,
    pub path: &'static CStr,
    interact: &'static CStr,
    launch: &'static CStr,
}

// A utilization floor is a hint for runnable work. No CPU is pinned or
// kept busy. Only a bounded launch window includes the unfocused group.
const ACTIVE: &CStr = c"100.00";
// Keep full performance for the UI and the active window. Newly launched
// clients share the lower floor with other processes awaiting a window.
const STARTING: &CStr = c"60.00";
const UI: Group = Group {
    name: c"ui",
    weight: c"1000",
    path: c"/sys/fs/cgroup/ui/cpu.uclamp.min",
    interact: ACTIVE,
    launch: ACTIVE,
};
const FG: Group = Group {
    name: c"fg",
    weight: c"1000",
    path: c"/sys/fs/cgroup/fg/cpu.uclamp.min",
    interact: ACTIVE,
    launch: ACTIVE,
};
const APPS: Group = Group {
    name: c"apps",
    weight: c"100",
    path: c"/sys/fs/cgroup/apps/cpu.uclamp.min",
    interact: c"0",
    launch: STARTING,
};
pub const GROUPS: [Group; 3] = [UI, FG, APPS];

pub fn placement(path: &[u8]) -> Option<&'static CStr> {
    match path {
        b"/usr/bin/Xorg"
        | b"/usr/bin/mcompositor"
        | b"/usr/bin/meegotouchhome"
        | b"/usr/bin/sysuid"
        | b"/usr/bin/meego-im-uiserver"
        | b"/bin/xbridge"
        | b"/bin/gles-worker"
        | b"/bin/app-gles-hub" => Some(UI.name),
        b"/usr/bin/applauncherd.bin" => Some(APPS.name),
        _ => None,
    }
}

impl Group {
    fn floor(&self, level: i32) -> &'static CStr {
        match level {
            BOOST_INTERACT => self.interact,
            BOOST_LAUNCH => self.launch,
            _ => c"0",
        }
    }
}

/// Avoid rewriting unchanged active floors on the input thread. Only
/// BoostState orders rollback. Idle and unknown state always write all groups.
pub fn write_level(applied: i32, level: i32, mut write: impl FnMut(&CStr, &CStr) -> bool) -> bool {
    if !matches!(level, BOOST_IDLE | BOOST_INTERACT | BOOST_LAUNCH) {
        return false;
    }
    let active_change = level != BOOST_IDLE && matches!(applied, BOOST_INTERACT | BOOST_LAUNCH);
    let mut success = true;
    for group in &GROUPS {
        let value = group.floor(level);
        if active_change && value == group.floor(applied) {
            continue;
        }
        if !write(group.path, value) {
            if level != BOOST_IDLE {
                return false;
            }
            success = false;
        }
    }
    success
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_exact_paths_are_placed_at_exec() {
        assert_eq!(placement(b"/usr/bin/Xorg"), Some(UI.name));
        assert_eq!(placement(b"/usr/bin/applauncherd.bin"), Some(APPS.name));
        for path in [
            b"Xorg".as_slice(),
            b"/usr/bin/Xorg.bin",
            b"/tmp/xbridge",
            b"",
        ] {
            assert_eq!(placement(path), None);
        }
    }

    #[test]
    fn only_background_floor_changes_between_active_levels() {
        for (from, to, expected) in [
            (BOOST_INTERACT, BOOST_LAUNCH, STARTING),
            (BOOST_LAUNCH, BOOST_INTERACT, c"0"),
        ] {
            for ok in [true, false] {
                let mut count = 0;
                let success = write_level(from, to, |path, value| {
                    count += 1;
                    assert_eq!((path, value), (APPS.path, expected));
                    ok
                });
                assert_eq!((count, success), (1, ok));
            }
        }
    }

    #[test]
    fn promotion_stops_on_error_and_restoration_attempts_every_group_once() {
        for level in [BOOST_IDLE, BOOST_INTERACT, BOOST_LAUNCH] {
            for fail in 0..=GROUPS.len() {
                let mut calls = 0;
                let result = write_level(-1, level, |path, _| {
                    assert_eq!(path, GROUPS[calls].path);
                    calls += 1;
                    calls != fail + 1
                });
                assert_eq!(result, fail == GROUPS.len());
                assert_eq!(
                    calls,
                    if level == BOOST_IDLE {
                        3
                    } else {
                        (fail + 1).min(3)
                    }
                );
            }
        }
    }
}
