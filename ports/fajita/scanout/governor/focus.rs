// SPDX-License-Identifier: GPL-2.0-or-later
//! Foreground cgroup promotion/demotion policy for the Linux 7.3.9 governor.
//! Demotes all other `fg` PIDs to `apps`, then promotes `pid` from `apps`
//! to `fg`. When `pid == 0` (Home returned), demotes all `fg` PIDs.
#![forbid(unsafe_code)]

use super::boost::{BoostState, parse_cgroup_is_apps, parse_u64_prefix};

pub const BOOST_FOCUS_RETRIES: i32 = 3;

#[repr(C)]
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub struct FocusState {
    pub target_pid: u64,
    pub retries: i32,
    pub _pad: i32,
}

impl FocusState {
    pub fn request(&mut self, pid: u64) {
        self.target_pid = pid;
        self.retries = BOOST_FOCUS_RETRIES;
    }

    /// Runs one attempt if retries remain. Returns `true` if an attempt ran.
    pub fn service(&mut self, state: &mut BoostState, io: &mut dyn FocusIo) -> bool {
        if self.retries <= 0 {
            return false;
        }
        if apply_focus(self.target_pid, state, io) {
            self.retries = 0;
        } else {
            self.retries -= 1;
        }
        true
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum IoErr {
    Gone,
    Failed,
}

pub trait FocusIo {
    fn read_fg_procs(&mut self, buf: &mut [u8]) -> Result<usize, IoErr>;
    fn move_to_apps(&mut self, pid: u64) -> Result<(), IoErr>;
    fn read_proc_cgroup(&mut self, pid: u64, buf: &mut [u8]) -> Result<usize, IoErr>;
    fn move_to_fg(&mut self, pid: u64) -> Result<(), IoErr>;
}

/// Returns `true` when the transition finished cleanly (or the target exited),
/// or `false` when a real read/write error warrants a bounded retry.
pub fn apply_focus(pid: u64, state: &mut BoostState, io: &mut dyn FocusIo) -> bool {
    let mut complete = true;
    let mut list = [0u8; 4096];
    match io.read_fg_procs(&mut list) {
        Ok(n) => {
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
                        Err(IoErr::Gone) => {}
                        Err(IoErr::Failed) => {
                            state.errors += 1;
                            complete = false;
                        }
                    }
                }
            }
        }
        Err(_) => {
            state.errors += 1;
            complete = false;
        }
    }
    if pid > 0 {
        let mut cg = [0u8; 256];
        match io.read_proc_cgroup(pid, &mut cg) {
            Ok(n) => {
                let n = n.min(cg.len());
                if parse_cgroup_is_apps(&cg[..n]) != 0 {
                    match io.move_to_fg(pid) {
                        Ok(()) => state.promotions += 1,
                        Err(IoErr::Gone) => {}
                        Err(IoErr::Failed) => {
                            state.errors += 1;
                            complete = false;
                        }
                    }
                }
            }
            Err(IoErr::Gone) => {}
            Err(IoErr::Failed) => {
                state.errors += 1;
                complete = false;
            }
        }
    }
    complete
}
