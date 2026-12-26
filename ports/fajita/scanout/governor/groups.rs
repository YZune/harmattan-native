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

const UI: Group = Group {
    name: c"ui",
    weight: c"1000",
    path: c"/sys/fs/cgroup/ui/cpu.uclamp.min",
    interact: c"40.00",
    launch: c"40.00",
};
const FG: Group = Group {
    name: c"fg",
    weight: c"1000",
    path: c"/sys/fs/cgroup/fg/cpu.uclamp.min",
    interact: c"40.00",
    launch: c"60.00",
};
const APPS: Group = Group {
    name: c"apps",
    weight: c"100",
    path: c"/sys/fs/cgroup/apps/cpu.uclamp.min",
    interact: c"0",
    launch: c"60.00",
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

/// Apply one level. Stop a promotion on its first error. For an idle request
/// always visit all groups, even if one failed. Only BoostState orders rollback.
pub fn write_level(level: i32, mut write: impl FnMut(&CStr, &CStr) -> bool) -> bool {
    let mut success = true;
    for group in &GROUPS {
        let value = match level {
            BOOST_INTERACT => group.interact,
            BOOST_LAUNCH => group.launch,
            BOOST_IDLE => c"0",
            _ => return false,
        };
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
    fn promotion_stops_on_error_and_restoration_attempts_every_group_once() {
        for level in [BOOST_IDLE, BOOST_INTERACT, BOOST_LAUNCH] {
            for fail in 0..=GROUPS.len() {
                let mut calls = 0;
                let result = write_level(level, |path, _| {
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
