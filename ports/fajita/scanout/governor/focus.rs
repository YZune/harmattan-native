// SPDX-License-Identifier: GPL-2.0-or-later
//! Foreground cgroup promotion/demotion policy for the Linux 7.3.9 governor.
//! Demotes all other `fg` PIDs to `apps`, then promotes `pid` from `apps`
//! to `fg`. When `pid == 0` (Home returned), demotes all `fg` PIDs.
#![forbid(unsafe_code)]

use super::boost::{BoostState, parse_cgroup_is_apps, parse_u64_prefix};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WriteErr {
    Gone,
    Failed,
}

pub trait FocusIo {
    fn read_fg_procs(&mut self, buf: &mut [u8]) -> Option<usize>;
    fn move_to_apps(&mut self, pid: u64) -> Result<(), WriteErr>;
    fn read_proc_cgroup(&mut self, pid: u64, buf: &mut [u8]) -> Option<usize>;
    fn move_to_fg(&mut self, pid: u64) -> Result<(), WriteErr>;
}

pub fn apply_focus(pid: u64, state: &mut BoostState, io: &mut dyn FocusIo) {
    let mut list = [0u8; 4096];
    if let Some(n) = io.read_fg_procs(&mut list) {
        let n = n.min(list.len());
        let mut rest = &list[..n];
        while !rest.is_empty() {
            let skip = rest
                .iter()
                .position(|b| !matches!(b, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c));
            let Some(pos) = skip else {
                break;
            };
            rest = &rest[pos..];
            let Some((other, next)) = parse_u64_prefix(rest) else {
                break;
            };
            rest = next;
            if other != 0 && other != pid {
                match io.move_to_apps(other) {
                    Ok(()) => state.demotions += 1,
                    Err(WriteErr::Gone) => {}
                    Err(WriteErr::Failed) => state.errors += 1,
                }
            }
        }
    }
    if pid > 0 {
        let mut cg = [0u8; 256];
        if let Some(n) = io.read_proc_cgroup(pid, &mut cg) {
            let n = n.min(cg.len());
            if parse_cgroup_is_apps(&cg[..n]) != 0 {
                match io.move_to_fg(pid) {
                    Ok(()) => state.promotions += 1,
                    Err(WriteErr::Gone) => {}
                    Err(WriteErr::Failed) => state.errors += 1,
                }
            }
        }
    }
}
