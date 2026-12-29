// SPDX-License-Identifier: GPL-2.0-or-later
//! The outer PID 1 keeps its namespaces. Compare the kernel's two PID views
//! before publishing the original init's children to the desktop observers.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

const SERVICES: usize = 8;
const INIT: usize = SERVICES;
const CLIPBOARD: usize = 5;

#[derive(Clone, Copy, Default, Eq, PartialEq, Debug)]
#[repr(C)]
pub struct Owner {
    outer: i32,
    inner: i32,
}

fn owner(data: &[u8], pid: i32, parent: i32) -> Option<Owner> {
    let field = |key: &[u8]| {
        let mut rows = data
            .split(|b| *b == b'\n')
            .filter_map(|r| r.strip_prefix(key));
        let row = rows.next()?;
        if rows.next().is_some() {
            return None;
        }
        Some(core::str::from_utf8(row).ok()?.split_ascii_whitespace())
    };
    let mut pp = field(b"PPid:")?;
    let mut ns = field(b"NSpid:")?;
    let p = pp.next()?.parse::<i32>().ok()?;
    let outer = ns.next()?.parse::<i32>().ok()?;
    let inner = ns.next()?.parse::<i32>().ok()?;
    (pp.next().is_none()
        && ns.next().is_none()
        && outer == pid
        && pid > 1
        && p == parent
        && ((p == 1 && inner == 1) || (p > 1 && inner > 1 && p != outer)))
        .then_some(Owner { outer, inner })
}

#[derive(Default)]
#[repr(C)]
pub struct Snapshot {
    owners: [Owner; SERVICES + 1],
}

impl Snapshot {
    fn insert(&mut self, slot: usize, pid: i32, init: i32, data: &[u8]) -> bool {
        let parent = if slot == INIT && pid == init {
            1
        } else if slot < SERVICES {
            init
        } else {
            return false;
        };
        let Some(row) = owner(data, pid, parent) else {
            return false;
        };
        if init <= 1
            || self.owners[slot].outer != 0
            || self
                .owners
                .iter()
                .any(|p| p.outer == pid || p.inner == row.inner)
        {
            return false;
        }
        self.owners[slot] = row;
        true
    }

    fn ready(&self, services: usize) -> bool {
        self.owners[INIT].inner == 1
            && self.owners[..services].iter().all(|r| r.inner > 1)
            && self.owners[services..INIT].iter().all(|r| r.outer == 0)
    }
}

// Only the clipboard may change in the isolated post-replay recovery test.
fn changed(before: &Snapshot, after: &Snapshot, stopped: bool) -> bool {
    let old = before.owners[CLIPBOARD];
    let new = after.owners[CLIPBOARD];
    after
        .owners
        .iter()
        .enumerate()
        .all(|(i, pid)| i == CLIPBOARD || *pid == before.owners[i])
        && if stopped {
            new == Owner::default()
        } else {
            new.inner > 1 && new.inner != old.inner && new.outer > 1 && new.outer != old.outer
        }
}

#[cfg(not(test))]
mod native {
    use super::*;
    use core::{
        ffi::{CStr, c_char},
        ptr,
    };

    unsafe extern "C" {
        fn up_spawn() -> i32;
        fn up_ctl(label: *const c_char, args: *const *const c_char) -> i32;
        fn up_scan(rows: &mut Snapshot) -> i32;
        fn up_report(label: *const c_char, rows: &Snapshot, count: usize);
        fn up_wait(ms: u32);
        fn up_fault(pid: i32) -> i32;
        fn up_probe(slot: usize, row: &Owner);
    }

    // SAFETY: up_scan passes its unique snapshot and a live /proc status buffer.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_record(
        s: &mut Snapshot,
        slot: usize,
        pid: i32,
        init: i32,
        data: *const u8,
        len: usize,
    ) -> i32 {
        s.insert(slot, pid, init, unsafe {
            core::slice::from_raw_parts(data, len)
        }) as i32
    }

    fn control(label: &CStr, args: &[&CStr]) -> bool {
        let mut argv = [ptr::null(); 6];
        argv[0] = c"/sbin/initctl".as_ptr();
        for (slot, arg) in argv[1..].iter_mut().zip(args) {
            *slot = arg.as_ptr();
        }
        // SAFETY: only fixed NUL-terminated command arguments, borrowed until waitpid.
        args.len() <= 4 && unsafe { up_ctl(label.as_ptr(), argv.as_ptr()) == 1 }
    }

    fn observe(label: &CStr, count: usize, polls: u32) -> bool {
        for _ in 0..polls {
            let mut rows = Snapshot::default();
            // SAFETY: synchronous iteration, up_scan holds no pointer after return.
            if unsafe { up_scan(&mut rows) } != 1 {
                break;
            }
            if rows.ready(count) {
                // SAFETY: up_report only reads the counted prefix and init record.
                unsafe { up_report(label.as_ptr(), &rows, count) };
                return control(label, &[c"list"]);
            }
            unsafe { up_wait(50) };
        }
        control(c"missing", &[c"list"]);
        false
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_boot() -> i32 {
        // SAFETY: only called once by the outer supervisor, after its bus probe.
        (unsafe { up_spawn() } == 1
            && observe(c"before", 0, 30)
            && control(
                c"level",
                &[c"emit", c"runlevel", c"RUNLEVEL=2", c"PREVLEVEL=N"],
            )
            && observe(c"system", 1, 30)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_session() -> i32 {
        (control(c"home", &[c"emit", c"--no-wait", c"fajita-home-started"])
            && observe(c"session", SERVICES, 200)) as i32
    }

    fn recovery() -> bool {
        let mut before = Snapshot::default();
        // SAFETY: the supervisor is the sole caller, after the UI worker has exited.
        if unsafe { up_scan(&mut before) } != 1 || !before.ready(SERVICES) {
            return false;
        }
        let steps = [c"again1", c"again2", c"again3", c"limited", c"manual"];
        for (i, label) in steps.iter().enumerate() {
            if i == 4 {
                if !control(c"start", &[c"start", c"xsession/clipboard"]) {
                    return false;
                }
            } else if unsafe { up_fault(before.owners[CLIPBOARD].outer) } != 1 {
                return false;
            }
            let mut after = Snapshot::default();
            for _ in 0..30 {
                unsafe { up_wait(25) };
                after = Snapshot::default();
                if unsafe { up_scan(&mut after) } != 1 {
                    return false;
                }
                if changed(&before, &after, i == 3) {
                    break;
                }
            }
            if !changed(&before, &after, i == 3) {
                return false;
            }
            // Wait out the exec handoff. A restart in progress must not pass as stopped.
            unsafe { up_wait(150) };
            unsafe { up_probe(i, &after.owners[CLIPBOARD]) };
            if !control(label, &[c"status", c"xsession/clipboard"]) {
                return false;
            }
            before = after;
        }
        true
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_shutdown(replay: i32) -> i32 {
        let stable = observe(c"final", SERVICES, 1);
        let tested = stable && (replay == 0 || recovery());
        let stopped = control(c"stop", &[c"stop", c"xsession"]);
        let down = control(c"shutdown", &[c"emit", c"core_shutdown"]);
        (observe(c"stopped", 0, 40) && tested && stopped && down) as i32
    }
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    unsafe { abort() }
}

#[cfg(test)]
mod tests {
    use super::*;
    const INIT_STATUS: &[u8] = b"Name:\tinit\nPPid:\t1\nNSpid:\t34\t1\n";
    const GCONF: &[u8] = b"PPid:\t34\nNSpid:\t88\t5\n";

    #[test]
    fn two_views() {
        let mut s = Snapshot::default();
        assert!(!s.ready(0));
        assert!(s.insert(INIT, 34, 34, INIT_STATUS));
        assert!(s.ready(0));
        assert!(s.insert(0, 88, 34, GCONF));
        assert!(s.ready(1));
        assert!(!s.ready(0) && !s.ready(SERVICES));
        assert!(!s.insert(0, 88, 34, GCONF));
        assert!(!s.insert(1, 89, 34, b"PPid: 34\nNSpid: 89 5"));
        assert!(!s.insert(1, 88, 34, b"PPid: 34\nNSpid: 88 6"));
    }

    #[test]
    fn only_the_test_job_can_change() {
        let mut a = Snapshot::default();
        a.owners[CLIPBOARD] = Owner {
            inner: 6,
            outer: 88,
        };
        let mut b = Snapshot::default();
        assert!(changed(&a, &b, true));
        assert!(!changed(&a, &b, false));
        b.owners[CLIPBOARD] = Owner {
            inner: 7,
            outer: 89,
        };
        assert!(changed(&a, &b, false));
        assert!(!changed(&a, &b, true));
        b.owners[0] = Owner {
            inner: 8,
            outer: 90,
        };
        assert!(!changed(&a, &b, false));
    }

    #[test]
    fn reject_foreign_processes_and_ambiguous_status() {
        for bytes in [
            b"PPid: 1\nNSpid: 88 5".as_slice(),
            b"PPid: 34\nNSpid: 88",
            b"PPid: 34\nNSpid: 99 5",
            b"PPid: 34\nNSpid: 88 1",
            b"PPid: 34\nNSpid: 88 5 2",
            b"PPid: 34\nNSpid: 88 5\nPPid: 1",
        ] {
            assert!(owner(bytes, 88, 34).is_none());
        }
        assert!(!Snapshot::default().insert(INIT, 34, 35, INIT_STATUS));
    }
}
