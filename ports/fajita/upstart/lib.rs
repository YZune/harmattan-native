// SPDX-License-Identifier: GPL-2.0-or-later
//! The outer PID 1 keeps its namespaces. Compare the kernel's two PID views
//! before publishing the original init's children to the desktop observers.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

const SERVICES: usize = 27;
const INIT: usize = SERVICES;
const CLIPBOARD: usize = 20;
const XORG: i32 = 3;
const TIMED: i32 = 7;
const THEME: i32 = 8;
const CONTEXT: i32 = 9;
const LAUNCHER: i32 = 10;
const COMPOSITOR: i32 = 11;
const SYSTEM_UI: i32 = 12;
const KEYS: i32 = 13;
const KEYBOARD: i32 = 14;
const HOME: i32 = 15;
const FEEDBACK: core::ops::RangeInclusive<i32> = 23..=25;
const PLAYER: i32 = 26;

// Only jobs needing a handoff receive a log and their own board channels.
// No display controller, render node, USB or physical input descriptors.
#[unsafe(no_mangle)]
pub extern "C" fn up_channels(slot: i32) -> i32 {
    match slot {
        XORG => 4,
        COMPOSITOR | PLAYER => 3,
        KEYBOARD | SYSTEM_UI | LAUNCHER | THEME => 1,
        n if FEEDBACK.contains(&n) => 1,
        HOME => 2,
        _ => -1,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn up_client(slot: i32, request: u8, pid: i32, uid: u32, gid: u32) -> i32 {
    (up_channels(slot) > 0 && i32::from(request) == slot && pid > 1 && uid == 0 && gid == 0) as i32
}

// These Linux arm64 signal numbers belong to the three locked jobs.
// The caller must check the executable and the guest parent before sending.
fn signal(job: &[u8], pid: &[u8]) -> Option<(i32, i32)> {
    let sig = match job {
        b"xsession/mpi-animation" => 16,
        b"xsession/mwelcome" => 12,
        b"xsession/signal-applauncherd" => 10,
        _ => return None,
    };
    if !pid.iter().all(u8::is_ascii_digit) || pid.starts_with(b"0") {
        return None;
    }
    let id = core::str::from_utf8(pid).ok()?.parse::<i32>().ok()?;
    (id > 1).then_some((sig, id))
}

// SO_PEERCRED, GetConnectionUnixProcessID and all desktop clients must
// share the PID namespace of the two supervised dbus-daemon instances.
fn bus_slot(command: &[u8]) -> i32 {
    match command {
        b"/bin/dbus-daemon\0--system\0--nofork\0" => 0,
        b"/bin/dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0" => 2,
        _ => -1,
    }
}

// sensor_dsp creates this symlink only after matching inputN/eventN and
// the evdev name. The PR1.3 InputDevAdaptor scans indices 0 through 15.
fn input_number(link: &[u8]) -> i32 {
    match link.strip_prefix(b"/dev/input/event") {
        Some([d @ b'0'..=b'9']) => (d - b'0') as i32,
        Some([b'1', d @ b'0'..=b'5']) => 10 + (d - b'0') as i32,
        _ => -1,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn up_peer(expected: i32, peer: i32, uid: u32, gid: u32) -> i32 {
    (expected > 1 && peer == expected && uid == 1000 && gid == 1000) as i32
}

fn key_subscription(
    mut ready: impl FnMut() -> bool,
    connect: impl FnOnce() -> i32,
    mut wait: impl FnMut(),
    end: impl FnOnce(i32, bool, bool) -> bool,
) -> bool {
    let previous = ready();
    let fd = connect();
    if fd < 0 {
        return false;
    }
    // The PR1.3 event loop handles a connection asynchronously.
    let reopened = (0..40).any(|_| {
        wait();
        ready()
    });
    end(fd, previous, reopened) && reopened
}

fn publication(pid: i32, number: &[u8], address: &[u8], export: &[u8]) -> bool {
    export.strip_prefix(b"export DBUS_SESSION_BUS_ADDRESS=") == Some(address)
        && session_info(pid, number, address)
}

fn session_info(pid: i32, pid_file: &[u8], address: &[u8]) -> bool {
    let Some(name) = address.strip_prefix(b"unix:path=/tmp/bus") else {
        return false;
    };
    let valid = name.is_empty()
        || name
            .strip_prefix(b",guid=")
            .is_some_and(|id| id.len() == 32 && id.iter().all(|v| v.is_ascii_hexdigit()));
    valid
        && pid > 1
        && core::str::from_utf8(pid_file)
            .ok()
            .and_then(|v| v.parse::<i32>().ok())
            == Some(pid)
}

// Boosters and applications share the launcher's executable. Select
// the main daemon by the authenticated socket peer in the inner namespace.
fn launcher_main(data: &[u8], peer: i32) -> Option<bool> {
    let mut rows = data
        .split(|b| *b == b'\n')
        .filter_map(|r| r.strip_prefix(b"NSpid:"));
    let mut fields = core::str::from_utf8(rows.next()?)
        .ok()?
        .split_ascii_whitespace();
    let outer = fields.next()?.parse::<i32>().ok()?;
    let inner = fields.next()?.parse::<i32>().ok()?;
    (outer > 1 && inner > 1 && fields.next().is_none() && rows.next().is_none())
        .then_some(inner == peer)
}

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

    fn playing(&self, home: i32) -> bool {
        self.owners[INIT].inner == 1
            && self.owners[..=HOME as usize].iter().all(|r| r.inner > 1)
            && self.owners[HOME as usize].inner == home
            && self.owners[PLAYER as usize].inner > 1
    }

    fn ready(&self, services: usize) -> bool {
        self.matches(services, false)
    }

    fn matches(&self, services: usize, allow_player: bool) -> bool {
        let end = if allow_player { PLAYER as usize } else { INIT };
        self.owners[INIT].inner == 1
            && self.owners[..services].iter().all(|r| r.inner > 1)
            && self.owners[services..end].iter().all(|r| r.outer == 0)
    }
}

// A replacement is valid only for the requested child. In particular
// the original init, X server, Home and both buses must all survive.
fn changed(before: &Snapshot, after: &Snapshot, slot: usize, stopped: bool) -> bool {
    let old = before.owners[slot];
    let new = after.owners[slot];
    after
        .owners
        .iter()
        .enumerate()
        .all(|(i, pid)| i == slot || *pid == before.owners[i])
        && if stopped {
            new == Owner::default()
        } else {
            new.inner > 1 && new.inner != old.inner && new.outer > 1 && new.outer != old.outer
        }
}

#[unsafe(no_mangle)]
pub extern "C" fn up_replaceable(slot: i32) -> i32 {
    i32::from(matches!(slot, COMPOSITOR | KEYBOARD))
}

// PR1.3 stops the keyboard with mcompositor, then starts it again on
// mcompositor-restarted. An isolated keyboard failure must preserve the WM.
fn replacement(before: &Snapshot, after: &Snapshot, wm: Option<i32>, ime: i32) -> bool {
    let fresh = |index: usize, pid: i32| {
        let old = before.owners[index];
        let new = after.owners[index];
        old.inner > 1
            && new.inner == pid
            && pid > 1
            && new.outer > 1
            && !before
                .owners
                .iter()
                .any(|p| p.inner == pid || p.outer == new.outer)
    };
    after.owners.iter().enumerate().all(|(i, row)| {
        if i == KEYBOARD as usize {
            fresh(i, ime)
        } else if let Some(pid) = wm.filter(|_| i == COMPOSITOR as usize) {
            fresh(i, pid)
        } else {
            *row == before.owners[i]
        }
    })
}

fn main_pid(group: &[u8], status: &[u8]) -> Option<i32> {
    let digits = status
        .strip_prefix(group)?
        .strip_prefix(b" start/running, process ")?
        .strip_suffix(b"\n")?;
    if !digits.iter().all(u8::is_ascii_digit) {
        return None;
    }
    core::str::from_utf8(digits)
        .ok()?
        .parse::<i32>()
        .ok()
        .filter(|&pid| pid > 1)
}

// The task list can change between readlink(exe) and reading status. A
// forked child also retains its parent's executable until exec. Discard
// the whole inconsistent view and stay within the original poll budget.
fn sample(
    polls: u32,
    mut scan: impl FnMut(&mut Snapshot) -> bool,
    ready: impl Fn(&Snapshot) -> bool,
    mut wait: impl FnMut(),
) -> Option<Snapshot> {
    for _ in 0..polls {
        let mut rows = Snapshot::default();
        if scan(&mut rows) && ready(&rows) {
            return Some(rows);
        }
        wait();
    }
    None
}

// A live main process can still be in post-start. The parent group
// waits for the service's readiness script before reporting running.
fn running(group: &[u8], status: &[u8]) -> bool {
    let Some(state) = status.strip_prefix(group) else {
        return false;
    };
    if group == b"xsession/dbus" || group == b"xsession/mthome" {
        return main_pid(group, status).is_some();
    }
    state == b" start/running\n"
}

#[cfg(not(test))]
mod native {
    use super::*;
    use core::{
        ffi::{CStr, c_char},
        ptr,
    };

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_signal(job: *const c_char, pid: *const c_char, value: &mut i32) -> i32 {
        // SAFETY: init passes the NUL-terminated job name and status field.
        let Some((sig, id)) = signal(
            unsafe { CStr::from_ptr(job) }.to_bytes(),
            unsafe { CStr::from_ptr(pid) }.to_bytes(),
        ) else {
            return 0;
        };
        *value = id;
        sig
    }

    unsafe extern "C" {
        fn up_ctl(
            label: *const c_char,
            args: *const *const c_char,
            out: *mut u8,
            len: usize,
        ) -> i32;
        fn up_give(slot: i32) -> i32;
        fn up_retire_renderer() -> i32;
        fn up_exited(slot: i32, timeout: i32) -> i32;
        fn up_interrupt(slot: i32, pid: i32) -> i32;
        fn up_diagnose(slot: i32, pid: i32) -> i32;
        fn up_reconnect(slot: i32, old: i32) -> i32;
        fn up_joined(slot: i32, row: &Owner) -> i32;
        fn up_player(rows: &Snapshot);
        fn up_count() -> usize;
        fn up_scan(rows: &mut Snapshot) -> i32;
        fn up_report(label: *const c_char, rows: &Snapshot, count: usize);
        fn up_wait(ms: u32);
        fn up_fault(slot: i32, pid: i32) -> i32;
        fn up_key_subscribe() -> i32;
        fn up_key_ready() -> i32;
        fn up_key_end(fd: i32, previous: i32, ready: i32) -> i32;
        fn up_policy_return(slot: i32, row: &Owner) -> i32;
        fn up_probe(slot: usize, row: &Owner);
    }

    // SAFETY: both callers supply bounded live buffers for this call only.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_bus_slot(data: *const u8, len: usize) -> i32 {
        bus_slot(unsafe { core::slice::from_raw_parts(data, len) })
    }

    // SAFETY: the caller supplies the exact number of bytes read by readlink.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_input(data: *const u8, len: usize) -> i32 {
        input_number(unsafe { core::slice::from_raw_parts(data, len) })
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_session_info(
        pid: i32,
        number: *const c_char,
        address: *const c_char,
        published: *const c_char,
    ) -> i32 {
        publication(
            pid,
            unsafe { CStr::from_ptr(number) }.to_bytes(),
            unsafe { CStr::from_ptr(address) }.to_bytes(),
            unsafe { CStr::from_ptr(published) }.to_bytes(),
        ) as i32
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
        launcher: i32,
    ) -> i32 {
        let data = unsafe { core::slice::from_raw_parts(data, len) };
        if slot == LAUNCHER as usize {
            match launcher_main(data, launcher) {
                Some(false) => return 1,
                None => return 0,
                Some(true) => {}
            }
        }
        s.insert(slot, pid, init, data) as i32
    }

    fn control(label: &CStr, args: &[&CStr]) -> bool {
        let mut argv = [ptr::null(); 7];
        argv[0] = c"/sbin/initctl".as_ptr();
        for (slot, arg) in argv[1..].iter_mut().zip(args) {
            *slot = arg.as_ptr();
        }
        let mut out = [0u8; 3072];
        // SAFETY: fixed NUL-terminated arguments and a live output buffer until waitpid.
        args.len() <= 5
            && unsafe { up_ctl(label.as_ptr(), argv.as_ptr(), out.as_mut_ptr(), out.len()) >= 0 }
    }

    fn group_ready(count: usize) -> bool {
        let group = match count {
            2 => c"group-dbus",
            3 => c"xsession/dbus",
            4 => c"group-x",
            5 => c"group-dsme",
            7 => c"group-mce",
            n if n == HOME as usize + 1 => c"xsession/mthome",
            _ => return true,
        };
        let args = [
            c"/sbin/initctl".as_ptr(),
            c"status".as_ptr(),
            group.as_ptr(),
            ptr::null(),
        ];
        let mut response = [0u8; 192];
        // SAFETY: no trace label for a transient status. The final list is captured separately.
        let len = unsafe {
            up_ctl(
                ptr::null(),
                args.as_ptr(),
                response.as_mut_ptr(),
                response.len(),
            )
        };
        len > 0 && running(group.to_bytes(), &response[..len as usize])
    }

    fn observe(label: &CStr, count: usize, polls: u32) -> bool {
        if let Some(rows) = sample(
            polls,
            // SAFETY: synchronous iteration, up_scan holds no pointer after return.
            |rows| unsafe { up_scan(rows) == 1 },
            |rows| {
                // The load queue can finish before the introductory movie does.
                rows.matches(count, label == c"session") && group_ready(count)
            },
            || unsafe { up_wait(50) },
        ) {
            // SAFETY: up_report only reads the counted prefix and init record.
            unsafe { up_report(label.as_ptr(), &rows, count) };
            return control(label, &[c"list"]);
        }
        control(c"missing", &[c"list"]);
        false
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_boot() -> i32 {
        // A partial "and" match can hold its first event until the second
        // prerequisite. Release the producer and verify the resulting jobs.
        (observe(c"before", 0, 30)
            && control(
                c"level",
                &[
                    c"emit",
                    c"--no-wait",
                    c"runlevel",
                    c"RUNLEVEL=2",
                    c"PREVLEVEL=N",
                ],
            )
            && observe(c"system", 2, 110)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_desktop() -> i32 {
        (control(
            c"request",
            &[c"emit", c"--no-wait", c"fajita-session-requested"],
        ) && observe(c"buses", 3, 110)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_mode() -> i32 {
        (control(c"mode", &[c"emit", c"--no-wait", c"fajita-mode-ready"])
            && observe(c"dsme", 5, 30)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_sensors() -> i32 {
        (control(c"samples", &[c"emit", c"fajita-sensors-ready"]) && observe(c"devices", 7, 30))
            as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_graphics(slot: i32) -> i32 {
        let requested = match slot {
            XORG => control(c"panel", &[c"emit", c"--no-wait", c"fajita-x-ready"]),
            PLAYER => control(
                c"desktop",
                &[c"emit", c"--no-wait", c"fajita-desktop-ready"],
            ),
            THEME | LAUNCHER | COMPOSITOR | SYSTEM_UI | KEYBOARD | HOME => true,
            n if FEEDBACK.contains(&n) => true,
            _ => false,
        };
        if !requested {
            return 0;
        }
        // SAFETY: each accepted slot has a fixed descriptor contract.
        let pid = unsafe { up_give(slot) };
        if pid <= 1 {
            control(c"missing", &[c"list"]);
            return 0;
        }
        if slot == XORG && !observe(c"x", 4, 80) {
            return 0;
        }
        if slot == HOME {
            // Both Xorg and Home use the PR1.3 expect-stop protocol. Wait
            // for Upstart to continue Home before calling its launch method.
            let rows = sample(
                100,
                |s| unsafe { up_scan(s) == 1 },
                |s| s.playing(pid) && group_ready(HOME as usize + 1),
                || unsafe { up_wait(50) },
            );
            let Some(rows) = rows else {
                control(c"missing", &[c"list"]);
                return 0;
            };
            // SAFETY: the player is live at Home prestart and has a real guest parent.
            unsafe { up_player(&rows) };
            if !control(c"player", &[c"status", c"xsession/mprogressindicator"]) {
                return 0;
            }
        }
        pid
    }

    fn persistent() -> usize {
        // SAFETY: derived from the compiled, offline probe selection.
        unsafe { up_count() }
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_welcome() -> i32 {
        control(c"welcome", &[c"emit", c"fajita-welcome-ready"]) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_session() -> i32 {
        // GROUP_DESKTOP_DONE releases the original load launcher after the
        // normal three plus three seconds. Keep its existing ten-second budget.
        observe(c"session", persistent(), 320) as i32
    }

    fn confirm(slot: i32, label: &CStr, job: &CStr, after: &Snapshot) -> bool {
        let row = &after.owners[slot as usize];
        let args = [
            c"/sbin/initctl".as_ptr(),
            c"status".as_ptr(),
            job.as_ptr(),
            ptr::null(),
        ];
        let mut response = [0u8; 192];
        // SAFETY: fixed argv, bounded output, synchronous status and owner callbacks.
        let len = unsafe {
            up_ctl(
                label.as_ptr(),
                args.as_ptr(),
                response.as_mut_ptr(),
                response.len(),
            )
        };
        len > 0
            && main_pid(job.to_bytes(), &response[..len as usize]) == Some(row.inner)
            && unsafe { up_joined(slot, row) == 1 }
    }

    // Upstart owns the restart policy. The board only renews channels for
    // a replacement after the previous pidfd signals death.
    fn rebind(slot: i32, live: &mut Snapshot, test: bool) -> bool {
        let count = persistent();
        if !live.ready(count) {
            return false;
        }
        let wm = if slot == COMPOSITOR {
            // Never let two workers publish to the same X server endpoint.
            let mut retired = 0;
            for _ in 0..80 {
                retired = unsafe { up_retire_renderer() };
                if retired != 0 {
                    break;
                }
                unsafe { up_wait(10) };
            }
            if retired != 1 || unsafe { up_exited(KEYBOARD, 1500) } != 1 {
                return false;
            }
            let pid = unsafe { up_reconnect(COMPOSITOR, live.owners[COMPOSITOR as usize].inner) };
            if pid <= 1 {
                return false;
            }
            Some(pid)
        } else {
            None
        };
        let ime = unsafe { up_reconnect(KEYBOARD, live.owners[KEYBOARD as usize].inner) };
        if ime <= 1 {
            return false;
        }
        let Some(after) = sample(
            80,
            |s| unsafe { up_scan(s) == 1 },
            |s| s.ready(count) && replacement(live, s, wm, ime),
            || unsafe { up_wait(25) },
        ) else {
            return false;
        };
        let keyboard = if wm.is_some() {
            if !confirm(COMPOSITOR, c"wm-rejoined", c"xsession/mcompositor", &after) {
                return false;
            }
            c"ime-followed"
        } else {
            c"ime-rejoined"
        };
        if !confirm(KEYBOARD, keyboard, c"xsession/meego-im-uiserver", &after) {
            return false;
        }
        *live = after;
        if test {
            unsafe { up_wait(600) };
            if unsafe { up_diagnose(slot, ime) } != 1 {
                return false;
            }
        }
        true
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_monitor(live: &mut Snapshot, test: i32) -> i32 {
        // Service an observed compositor loss first. In the dedicated test
        // exercise an isolated keyboard failure, then the dependent pair.
        let roles = if test == 1 {
            [KEYBOARD, COMPOSITOR]
        } else {
            [COMPOSITOR, KEYBOARD]
        };
        for slot in roles {
            if test == 1
                && (!live.ready(persistent())
                    || unsafe { up_interrupt(slot, live.owners[slot as usize].inner) } != 1)
            {
                return 0;
            }
            match unsafe { up_exited(slot, if test == 1 { 1500 } else { 0 }) } {
                0 if test == 0 => (),
                1 if rebind(slot, live, test == 1) => (),
                _ => return 0,
            }
        }
        1
    }

    fn policy_recovery() -> bool {
        let mut before = Snapshot::default();
        if unsafe { up_scan(&mut before) } != 1 || !before.ready(persistent()) {
            return false;
        }
        for (slot, label, name) in [
            (TIMED, c"time-restarted", c"xsession/timed"),
            (CONTEXT, c"context-restarted", c"xsession/policy-cfd"),
            (KEYS, c"keys-restarted", c"xsession/qmkeyd"),
        ] {
            let index = slot as usize;
            if unsafe { up_fault(slot, before.owners[index].inner) } != 1 {
                return false;
            }
            let Some(after) = sample(
                60,
                |rows| unsafe { up_scan(rows) == 1 },
                |rows| changed(&before, rows, index, false),
                || unsafe { up_wait(25) },
            ) else {
                return false;
            };
            unsafe { up_wait(500) };
            if unsafe { up_policy_return(slot, &after.owners[index]) } != 1
                || (slot == KEYS
                    && !key_subscription(
                        || unsafe { up_key_ready() == 1 },
                        || unsafe { up_key_subscribe() },
                        || unsafe { up_wait(25) },
                        |fd, previous, ready| unsafe {
                            up_key_end(fd, previous as i32, ready as i32) == 0
                        },
                    ))
                || !control(label, &[c"status", name])
            {
                return false;
            }
            before = after;
        }
        true
    }

    fn recovery() -> bool {
        let mut before = Snapshot::default();
        // SAFETY: the supervisor is the sole caller, after the UI worker has exited.
        if unsafe { up_scan(&mut before) } != 1 || !before.ready(persistent()) {
            return false;
        }
        let steps = [c"again1", c"again2", c"again3", c"limited", c"manual"];
        for (i, label) in steps.iter().enumerate() {
            if i == 4 {
                if !control(c"start", &[c"start", c"xsession/clipboard"]) {
                    return false;
                }
            } else if unsafe { up_fault(-1, before.owners[CLIPBOARD].inner) } != 1 {
                return false;
            }
            let Some(after) = sample(
                30,
                |rows| unsafe {
                    up_wait(25);
                    up_scan(rows) == 1
                },
                |rows| changed(&before, rows, CLIPBOARD, i == 3),
                || {},
            ) else {
                return false;
            };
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
        let stable = observe(c"final", persistent(), 1);
        let tested = stable
            && match replay {
                0 => true,
                1 => recovery(),
                2 => policy_recovery(),
                _ => false,
            };
        let stopped = control(c"stop", &[c"stop", c"xomap"]);
        let down = control(c"shutdown", &[c"emit", c"core_shutdown"]);
        let power = control(c"power", &[c"emit", c"dsme_shutdown"]);
        (observe(c"stopped", 0, 40) && tested && stopped && down && power) as i32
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
    fn distinguish_the_same_binary_and_authenticate_the_address() {
        let published = b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus";
        assert!(publication(5, b"5", b"unix:path=/tmp/bus", published));
        assert!(!publication(5, b"5", b"unix:path=/tmp/bus", b"stale"));
        assert_eq!(bus_slot(b"/bin/dbus-daemon\0--system\0--nofork\0"), 0);
        assert_eq!(
            bus_slot(b"/bin/dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0"),
            2
        );
        assert_eq!(bus_slot(b"/bin/dbus-daemon\0--system\0--fork\0"), -1);
        assert!(session_info(
            23,
            b"23",
            b"unix:path=/tmp/bus,guid=0123456789abcdef0123456789abcdef"
        ));
        assert!(!session_info(23, b"24", b"unix:path=/tmp/bus"));
        assert!(!session_info(23, b"23", b"unix:path=/tmp/bus-extra"));
        assert!(!session_info(23, b"23", b"unix:path=/tmp/bus,guid=123"));
    }

    #[test]
    fn discard_inconsistent_scans_within_the_same_deadline() {
        let mut calls = 0;
        let mut waits = 0;
        let result = sample(
            3,
            |rows| {
                calls += 1;
                assert!(rows.insert(INIT, 34, 34, INIT_STATUS));
                if calls == 1 {
                    assert!(rows.insert(0, 88, 34, GCONF));
                    return false;
                }
                if calls == 2 {
                    return true;
                }
                rows.insert(0, 88, 34, GCONF)
            },
            |rows| rows.ready(1),
            || waits += 1,
        );
        assert!(result.is_some());
        assert_eq!((calls, waits), (3, 2));
        assert!(sample(2, |_| false, |_| true, || waits += 1).is_none());
        assert_eq!(waits, 4);
    }

    #[test]
    fn signal_jobs_only_target_a_positive_main_pid() {
        assert_eq!(signal(b"xsession/mpi-animation", b"11"), Some((16, 11)));
        assert_eq!(signal(b"xsession/mwelcome", b"11"), Some((12, 11)));
        assert_eq!(
            signal(b"xsession/signal-applauncherd", b"51"),
            Some((10, 51))
        );
        assert_eq!(signal(b"xsession/sysuid", b"11"), None);
        for bad in ["", "0", "1", "-5", "+11", "5\n", "55 1", "2147483648"] {
            assert_eq!(signal(b"xsession/mwelcome", bad.as_bytes()), None);
        }
    }

    #[test]
    fn player_is_a_required_child_until_home_and_must_leave_by_final() {
        assert_eq!(launcher_main(GCONF, 5), Some(true));
        assert_eq!(launcher_main(GCONF, 6), Some(false));
        assert_eq!(launcher_main(b"NSpid: 22", 22), None);
        let mut s = Snapshot::default();
        s.owners[INIT] = Owner {
            outer: 34,
            inner: 1,
        };
        for i in 0..23 {
            s.owners[i] = Owner {
                outer: 100 + i as i32,
                inner: 10 + i as i32,
            };
        }
        assert!(!s.playing(25));
        s.owners[PLAYER as usize] = Owner {
            outer: 89,
            inner: 8,
        };
        assert!(s.playing(25));
        assert!(!s.playing(24));
        assert!(s.matches(23, true));
        assert!(!s.matches(26, true));
        assert!(!s.ready(23));
        s.owners[PLAYER as usize] = Owner::default();
        assert!(s.ready(23));
    }

    #[test]
    fn key_subscription_requires_a_live_peer_and_reopened_input() {
        let mut samples = [false, false, true].into_iter();
        assert!(key_subscription(
            || samples.next().unwrap(),
            || 9,
            || {},
            |fd, previous, current| (fd, previous, current) == (9, false, true)
        ));
        assert!(!key_subscription(
            || true,
            || -1,
            || panic!(),
            |_, _, _| panic!()
        ));
        let mut released = false;
        assert!(!key_subscription(
            || false,
            || 7,
            || {},
            |fd, _, current| {
                released = fd == 7 && !current;
                true
            }
        ));
        assert!(released);
        assert!(!key_subscription(|| true, || 8, || {}, |_, _, _| false));
    }

    #[test]
    fn descriptor_and_peer_contracts() {
        assert_eq!([TIMED, CONTEXT, KEYS].map(|s| up_channels(s)), [-1; 3]);
        assert_eq!(
            [XORG, COMPOSITOR, KEYBOARD, HOME].map(|s| up_channels(s)),
            [4, 3, 1, 2]
        );
        for slot in 0..SERVICES as i32 {
            let allowed = matches!(slot, 3 | 8 | 10..=12 | 14 | 15 | 23..=26);
            assert_eq!(up_client(slot, slot as u8, 15, 0, 0), i32::from(allowed));
            assert_eq!(up_client(slot, slot as u8 + 1, 15, 0, 0), 0);
            assert_eq!(up_client(slot, slot as u8, 1, 0, 0), 0);
            assert_eq!(up_client(slot, slot as u8, 15, 1000, 1000), 0);
        }
        assert!(running(
            b"xsession/mthome",
            b"xsession/mthome start/running, process 7\n"
        ));
        assert!(!running(
            b"xsession/mthome",
            b"xsession/mthome start/spawned, process 7\n"
        ));
    }

    #[test]
    fn require_completed_post_start() {
        let group = b"xsession/group-desktop";
        assert!(running(group, b"xsession/group-desktop start/running\n"));
        assert!(!running(
            group,
            b"xsession/group-desktop start/post-start, (post-start) process 14\n"
        ));
        assert!(!running(group, b"xsession/dbus start/running\n"));
        assert!(!running(group, b"xsession/group-desktop stop/waiting\n"));
    }

    #[test]
    fn only_original_sensorfw_input_numbers() {
        assert_eq!(input_number(b"/dev/input/event0"), 0);
        assert_eq!(input_number(b"/dev/input/event15"), 15);
        for link in [
            &b"/dev/input/event16"[..],
            b"/dev/input/event01",
            b"/dev/input/event1\n",
            b"/dev/input/event",
            b"event1",
        ] {
            assert_eq!(input_number(link), -1);
        }
    }

    #[test]
    fn only_the_supervised_user_can_answer() {
        assert_eq!(up_peer(7, 7, 1000, 1000), 1);
        assert_eq!(up_peer(7, 8, 1000, 1000), 0);
        assert_eq!(up_peer(7, 7, 0, 1000), 0);
        assert_eq!(up_peer(7, 7, 1000, 0), 0);
        assert_eq!(up_peer(0, 0, 1000, 1000), 0);
    }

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
        assert!(changed(&a, &b, CLIPBOARD, true));
        assert!(!changed(&a, &b, CLIPBOARD, false));
        b.owners[CLIPBOARD] = Owner {
            inner: 7,
            outer: 89,
        };
        assert!(changed(&a, &b, CLIPBOARD, false));
        assert!(!changed(&a, &b, CLIPBOARD, true));
        b.owners[0] = Owner {
            inner: 8,
            outer: 90,
        };
        assert!(!changed(&a, &b, CLIPBOARD, false));
    }

    #[test]
    fn only_matching_graphics_children_can_reattach() {
        let job = b"xsession/mcompositor";
        assert_eq!(
            main_pid(job, b"xsession/mcompositor start/running, process 24\n"),
            Some(24)
        );
        for row in [
            b"xsession/mcompositor start/spawned, process 24\n".as_slice(),
            b"xsession/mthome start/running, process 24\n",
            b"xsession/mcompositor start/running, process +24\n",
            b"xsession/mcompositor start/running, process 1\n",
            b"xsession/mcompositor start/running, process 24\nsecond\n",
        ] {
            assert_eq!(main_pid(job, row), None);
        }
        let mut before = Snapshot::default();
        let mut after = Snapshot::default();
        for s in [&mut before, &mut after] {
            s.owners[COMPOSITOR as usize] = Owner {
                inner: 23,
                outer: 90,
            };
            s.owners[KEYBOARD as usize] = Owner {
                inner: 24,
                outer: 91,
            };
        }
        after.owners[KEYBOARD as usize] = Owner {
            inner: 25,
            outer: 92,
        };
        assert!(replacement(&before, &after, None, 25));
        assert!(!replacement(&before, &after, None, 26));
        assert!(!replacement(&before, &after, Some(23), 25));
        after.owners[COMPOSITOR as usize] = Owner {
            inner: 26,
            outer: 93,
        };
        assert!(replacement(&before, &after, Some(26), 25));
        assert!(!replacement(&before, &after, None, 25));
        after.owners[KEYBOARD as usize].outer = 91;
        assert!(!replacement(&before, &after, Some(26), 25));
        after.owners[KEYBOARD as usize].outer = 92;
        after.owners[XORG as usize] = Owner {
            inner: 27,
            outer: 94,
        };
        assert!(!replacement(&before, &after, Some(26), 25));
        for slot in 0..SERVICES as i32 {
            assert_eq!(
                up_replaceable(slot),
                i32::from(matches!(slot, COMPOSITOR | KEYBOARD))
            );
        }
        assert_eq!(up_replaceable(-1), 0);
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
