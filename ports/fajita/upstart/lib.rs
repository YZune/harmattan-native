// SPDX-License-Identifier: GPL-2.0-or-later
//! The outer PID 1 keeps its namespaces. Compare the kernel's two PID views
//! before publishing the original init's children to the desktop observers.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(any(test, pr13_bluetooth))]
mod bluetooth;
#[cfg(all(daily, pr13_networks))]
#[path = "../wcn739/requests.rs"]
pub mod requests;

// Only the direct desktop worker may request a real power action. The
// outer PID 1 decodes its normal exit after waitpid. Every other result,
// including a signal or an ordinary exit, retains the bootloader fallback.
const POWER_OFF_EXIT: i32 = 201;
const RESTART_EXIT: i32 = 202;

#[unsafe(no_mangle)]
pub extern "C" fn up_power_exit(action: i32) -> i32 {
    match action {
        1 => POWER_OFF_EXIT, // P_OFF, P_RESTART in power_menu.h
        2 => RESTART_EXIT,
        _ => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn up_power_action(code: i32) -> i32 {
    match code {
        POWER_OFF_EXIT => 1,
        RESTART_EXIT => 2,
        _ => 0,
    }
}

#[test]
fn only_explicit_worker_exits_request_power() {
    for code in -1..=255 {
        let action = up_power_action(code);
        assert_eq!(
            action,
            match code {
                201 => 1,
                202 => 2,
                _ => 0,
            }
        );
        assert_eq!(
            up_power_action(up_power_exit(code)),
            if matches!(code, 1 | 2) { code } else { 0 }
        );
    }
}

const SERVICES: usize = 37 + cfg!(daily) as usize;
const INIT: usize = SERVICES;
const CLIPBOARD: usize = 24;
const XORG: i32 = 3;
const OHM: i32 = 6;
const PULSE: usize = 8;
const CSD: usize = PULSE + 1;
const SSC: usize = CSD + 1;
const TIMED: i32 = 11;
const THEME: i32 = 12;
const CONTEXT: i32 = 13;
const LAUNCHER: i32 = 14;
const COMPOSITOR: i32 = 15;
const SYSTEM_UI: i32 = 16;
const KEYS: i32 = 17;
const KEYBOARD: i32 = 18;
const HOME: i32 = 19;
const FIFO: usize = 27;
const FEED: usize = FIFO - 1;
const DEVLOCK: usize = 28;
const CELL: usize = 29;
const PLAYER: i32 = 34;
const NETWORKS: usize = PLAYER as usize + 1;
const FEEDBACK: core::ops::RangeInclusive<i32> = CELL as i32 + 2..=PLAYER - 1;

#[cfg(any(test, pr13_setup))]
// Forward only the parameters used by the retail jobs. A respawn
// loses the wizard prestart flag and uses normal (non-boot) mail timing.
fn launch_arg(job: &[u8], param: &[u8], again: bool) -> &'static core::ffi::CStr {
    match (job, param, again) {
        (b"xsession/mstartup" | b"xsession/cherryui", b"-prestart", false) => c"-prestart",
        (b"xsession/messageserver", b"0", false) => c"0",
        (b"xsession/messageserver", _, _) => c"1",
        _ => c"",
    }
}

// Export only the counter state. The per-boot ID stays in the RAM session.
#[cfg(any(test, pr13_setup))]
fn boot_state(row: &[u8], id: &[u8], first: bool) -> i32 {
    if id.len() != 32 || !id.iter().all(u8::is_ascii_hexdigit) {
        return -1;
    }
    let mut fields = row.split(|&b| b == b' ').filter(|v| !v.is_empty());
    match (
        fields.next(),
        fields.next(),
        fields.next(),
        fields.next(),
        fields.next(),
    ) {
        (Some(b"1"), Some(b"0"), Some(b"0"), Some(b"0"), None) if first => 0,
        (Some(b"1"), Some(b"1"), Some(b"1"), Some(last), None) if !first && last == id => 1,
        _ => -1,
    }
}

fn launch_script(job: &[u8]) -> Option<&'static core::ffi::CStr> {
    match job {
        b"xsession/cherryui" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/cherryui.sh"),
        b"xsession/ui-startup/start-cherry" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/ui-startup/start-cherry.sh")
        }
        b"xsession/ui-startup/start-desktop" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/ui-startup/start-desktop.sh")
        }
        b"xsession/swipe-tutorial" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/swipe-tutorial.sh")
        }
        b"xsession/mstartup" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/mstartup.sh"),
        b"xsession/tracker-stop" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/tracker-stop.sh"),
        b"xsession/ui-startup/start-suw" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/ui-startup/start-suw.sh")
        }
        b"fajita-startup-signals" if cfg!(pr13_setup) => {
            Some(c"/etc/init/fajita-startup-signals.sh")
        }
        b"fajita-update-vkb" if cfg!(pr13_setup) => Some(c"/etc/init/fajita-update-vkb.sh"),
        b"xsession/msyncd" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/msyncd.sh"),
        b"xsession/conndlgs" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/conndlgs.sh"),
        b"xsession/mission-control" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/mission-control.sh")
        }
        b"xsession/active-syncd" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/active-syncd.sh"),
        b"xsession/messageserver" if cfg!(pr13_setup) => {
            Some(c"/etc/init/xsession/messageserver.sh")
        }
        b"xsession/applifed" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/applifed.sh"),
        b"xsession/ombengine" if cfg!(pr13_setup) => Some(c"/etc/init/xsession/ombengine.sh"),
        b"xsession/ui-startup/start-celluid" => {
            Some(c"/etc/init/xsession/ui-startup/start-celluid.sh")
        }
        b"xsession/ui-startup/start-devlock" => {
            Some(c"/etc/init/xsession/ui-startup/start-devlock.sh")
        }
        _ => None,
    }
}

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

// One desktop worker owns the listener. A failed send cannot be retried:
// initctl may already have delivered the event to the retail job.
#[derive(Default)]
struct OhmEvent(core::sync::atomic::AtomicU8);

impl OhmEvent {
    const PENDING: u8 = 0;
    const CONSUMED: u8 = 1;
    const DELIVERED: u8 = 2;

    fn poll(
        &self,
        take: impl FnOnce() -> i32,
        emit: impl FnOnce() -> Option<i32>,
        reply: impl FnOnce(i32, i32) -> bool,
    ) -> bool {
        use core::sync::atomic::Ordering::Relaxed;
        match self.0.load(Relaxed) {
            Self::PENDING => (),
            Self::DELIVERED => return true,
            _ => return false,
        }
        let client = take();
        if client == 0 {
            return false;
        }
        self.0.store(Self::CONSUMED, Relaxed);
        if client < 0 {
            return false;
        }
        let pid = emit().filter(|id| *id > 1);
        // Reply also closes the one-use connection on command failure.
        if reply(client, pid.unwrap_or_default()) && pid.is_some() {
            self.0.store(Self::DELIVERED, Relaxed);
            return true;
        }
        false
    }
}

// The existing volume clients must be the ones that reopen the input.
fn key_sample(
    mut ready: impl FnMut() -> bool,
    mut send: impl FnMut(bool) -> bool,
    mut wait: impl FnMut(u32),
) -> bool {
    for _ in 0..120 {
        if ready() {
            if !send(true) {
                return false;
            }
            wait(100);
            if !send(false) {
                return false;
            }
            wait(250);
            return ready();
        }
        wait(25);
    }
    false
}

// The private hardware pipe reports the native socket peer only after
// the monitor, PCM worker and card have delivered a complete block.
fn mix_event(previous: i32, line: &[u8]) -> i32 {
    if line.starts_with(b"AUDIO monitor_exit=") || line.starts_with(b"AUDIO fifo=0") {
        return -1;
    }
    let Some(data) = line.strip_prefix(b"AUDIO pr13=") else {
        return previous;
    };
    let parse = |v: &[u8]| {
        core::str::from_utf8(v)
            .ok()?
            .parse::<i32>()
            .ok()
            .filter(|v| *v > 1)
    };
    let mut fields = data.split(|b| *b == b' ');
    let mut record = || {
        let pid = parse(fields.next()?)?;
        let monitor = parse(fields.next()?.strip_prefix(b"monitor=")?)?;
        let worker = parse(fields.next()?.strip_prefix(b"worker=")?)?;
        (previous == 0
            && fields.next().is_none()
            && pid != monitor
            && pid != worker
            && monitor != worker)
            .then_some(pid)
    };
    record().unwrap_or(-1)
}

#[test]
fn sound_needs_one_complete_mix_and_live_workers() {
    let ready = b"AUDIO pr13=75 monitor=79 worker=80";
    assert_eq!(mix_event(0, ready), 75);
    assert_eq!(mix_event(75, b"AUDIO server=1 fifo=1"), 75);
    assert_eq!(mix_event(75, ready), -1);
    assert_eq!(mix_event(-1, ready), -1);
    for bad in [
        b"AUDIO pr13=75 monitor=79 worker=79".as_slice(),
        b"AUDIO pr13=1 monitor=79 worker=80",
        b"AUDIO pr13=75 monitor=79",
        b"AUDIO monitor_exit=3",
        b"AUDIO fifo=0 errno=11",
    ] {
        assert_eq!(mix_event(0, bad), -1);
    }
}

// The original ohm-session-agent announces the session at second-scale
// intervals. Never send NewSession from the board or start a second agent.
fn playback_ready(mut present: impl FnMut(i32) -> i32, mut wait: impl FnMut()) -> bool {
    for poll in 1..=26 {
        match present(poll) {
            1 => return true,
            0 if poll < 26 => wait(),
            _ => return false,
        }
    }
    false
}

fn publication(pid: i32, number: &[u8], address: &[u8], export: &[u8]) -> bool {
    export.strip_prefix(b"export DBUS_SESSION_BUS_ADDRESS=") == Some(address)
        && session_info(pid, number, address)
}

fn session_address(address: &[u8]) -> bool {
    let Some(name) = address.strip_prefix(b"unix:path=/tmp/bus") else {
        return false;
    };
    name.is_empty()
        || name
            .strip_prefix(b",guid=")
            .is_some_and(|id| id.len() == 32 && id.iter().all(|v| v.is_ascii_hexdigit()))
}

// dbus-daemon adds these only for its activated child. Do not publish
// the process environment, even when the evidence is malformed.
fn session_starter(env: &[u8]) -> bool {
    let (mut kind, mut address) = (false, false);
    for entry in env.split(|b| *b == 0) {
        if let Some(value) = entry.strip_prefix(b"DBUS_STARTER_BUS_TYPE=") {
            if kind || value != b"session" {
                return false;
            }
            kind = true;
        }
        if let Some(value) = entry.strip_prefix(b"DBUS_STARTER_ADDRESS=") {
            if address || !session_address(value) {
                return false;
            }
            address = true;
        }
    }
    kind && address && env.ends_with(&[0])
}

fn session_info(pid: i32, pid_file: &[u8], address: &[u8]) -> bool {
    session_address(address)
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

#[repr(C)]
pub struct Snapshot {
    owners: [Owner; SERVICES + 1],
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            owners: [Owner::default(); SERVICES + 1],
        }
    }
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
            && (0..=HOME as usize).all(|i| self.owners[i].inner > 1)
            && self.owners[HOME as usize].inner == home
            && self.owners[FIFO].inner > 1
            && self.owners[DEVLOCK].inner > 1
            && self.owners[PLAYER as usize].inner > 1
    }

    fn ready(&self, services: usize) -> bool {
        self.matches(services, false)
    }

    fn rebind_ready(&self, services: usize) -> bool {
        // The initial snapshot precedes both late groups. A rebind may
        // straddle MSTARTUP_DONE, but may never lose an existing owner.
        self.ready(services) || (cfg!(pr13_setup) && self.matches_feed(services, false, true, true))
    }

    fn matches(&self, services: usize, allow_player: bool) -> bool {
        self.matches_feed(services, allow_player, cfg!(pr13_setup), cfg!(pr13_fresh))
    }

    fn matches_feed(&self, services: usize, allow_player: bool, setup: bool, fresh: bool) -> bool {
        // Both kinds of WCN desktop have one live ICD. The protocol
        // bundle also supplies BlueZ. Neither may survive core shutdown.
        let end = if allow_player {
            PLAYER as usize
        } else {
            NETWORKS
        };
        let late = &self.owners[NETWORKS..INIT];
        let absent = late.iter().all(|r| r.outer == 0);
        let present = if cfg!(pr13_wireless) {
            late[0] == Owner::default() && late[1].inner > 1
        } else {
            late[..2].iter().all(|r| r.inner > 1)
                && (late.len() == 2 || cfg!(resident) || late[2].inner > 1)
        };
        services <= end
            && (absent || (services > CELL && !allow_player && present))
            && self.owners[INIT].inner == 1
            && self.owners[..services].iter().enumerate().all(|(i, r)| {
                if setup && i == FEED && (allow_player || fresh) {
                    *r == Owner::default()
                } else {
                    self.owners[i].inner > 1
                }
            })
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
        } else if ((NETWORKS..INIT).contains(&i) || (cfg!(pr13_setup) && i == FEED))
            && before.owners[i] == Owner::default()
        {
            // A first rebind after DEVICE_LOCK_DONE may see both late
            // owners for the first time. Later rebinds must preserve them.
            true
        } else {
            *row == before.owners[i]
        }
    })
}

// Other BusyBox instances include the shell jobs and the service sleeps.
// Only this exact script has the reader slot.
fn fifo_reader(command: &[u8]) -> bool {
    command == b"/bin/sh\0/etc/init/xsession/fifo-to-initctl.sh\0"
}

// The event job records two initctl status lines. A partial write, a stale
// PID or another job must never complete the welcome animation.
fn video_end(reader: i32, player: i32, receipt: &[u8]) -> bool {
    let mut lines = receipt.split_inclusive(|c| *c == b'\n');
    reader > 1
        && player > 1
        && reader != player
        && lines
            .next()
            .and_then(|line| main_pid(b"xsession/fifo-to-initctl", line))
            == Some(reader)
        && lines
            .next()
            .and_then(|line| main_pid(b"xsession/mprogressindicator", line))
            == Some(player)
        && lines.next().is_none()
}

// Observe the original providers once the packet service is published and
// again once the hardware monitor confirms a stable session. Neither
// observation starts a service or changes the radio state.
fn daily_readback(previous: u32, log: &[u8]) -> u32 {
    if previous >= 2 {
        return 0;
    }
    let mut published = false;
    let mut listening = false;
    let mut stable = false;
    let mut monitored = false;
    for line in log.rsplit(|b| *b == b'\n') {
        match line {
            b"MOBILE profile" => published = true,
            b"PHONE stage=listen" => listening = true,
            b"BASEBAND stable=1" => stable = true,
            s if s.starts_with(b"MODEM monitor running=1 ") => monitored = true,
            _ => continue,
        }
        if previous == 0 && published {
            return 1;
        }
        if previous == 1 && listening && stable && monitored {
            return 2;
        }
    }
    0
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn up_daily_readback(state: &mut u32, data: *const u8, len: usize) -> u32 {
    // SAFETY: PID 1 borrows the report synchronously and owns the state.
    let next = daily_readback(*state, unsafe { core::slice::from_raw_parts(data, len) });
    if next != 0 {
        *state = next;
    }
    next
}

// Only the RAM diagnostic calls this observer. The original FIFO and
// device lock own startup. Never move the jobs or synthesize their events.
#[derive(Default)]
#[repr(C)]
pub struct Reception {
    since: i64,
    phase: u32,
}

impl Reception {
    fn step(&mut self, now: i64, done: bool, report: &[u8]) -> u32 {
        if !done || self.phase >= 3 {
            return 0;
        }
        let Some(row) = report
            .rsplit(|&c| c == b'\n')
            .find(|s| s.starts_with(b"SERVING ") || s.starts_with(b"TRANSITION "))
        else {
            return 0;
        };
        let ready = if self.phase == 1 {
            row.starts_with(b"SERVING ")
                && row.ends_with(b"mode=1 ready=1 registration=0 bars=0 detached=1")
        } else {
            row.starts_with(b"SERVING ")
                && (row
                    .windows(15)
                    .any(|x| x == b" registration=1" || x == b" registration=2"))
                && !row.ends_with(b" bars=0 detached=0")
        };
        if !ready {
            self.since = 0;
            return 0;
        }
        if self.since == 0 {
            self.since = now;
        }
        if now - self.since < 1800 {
            return 0;
        }
        self.phase += 1;
        self.since = 0;
        self.phase
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn up_reception(
    state: &mut Reception,
    now: i64,
    done: i32,
    data: *const u8,
    len: usize,
) -> u32 {
    // SAFETY: PID 1 owns the fixed report and appends only between calls.
    state.step(now, done != 0, unsafe {
        core::slice::from_raw_parts(data, len)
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

// The load queue and the video run concurrently. Inspect the already
// prestarted clients on the first poll after welcome, while the video
// is playing. Never re-enter the subprocess runner from poll_indicator.
fn check_welcome(pending: &mut bool, welcomed: bool, check: impl FnOnce()) {
    if *pending && welcomed {
        *pending = false;
        check();
    }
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

    #[cfg(pr13_setup)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_boot_state(row: *const c_char, id: *const c_char, first: i32) -> i32 {
        // SAFETY: the report passes NUL-terminated file contents.
        unsafe {
            boot_state(
                CStr::from_ptr(row).to_bytes(),
                CStr::from_ptr(id).to_bytes(),
                first != 0,
            )
        }
    }

    #[cfg(pr13_setup)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_launch_arg(
        job: *const c_char,
        param: *const c_char,
        again: *const c_char,
    ) -> *const c_char {
        // SAFETY: init passes non-null, NUL-terminated environment strings.
        unsafe {
            launch_arg(
                CStr::from_ptr(job).to_bytes(),
                CStr::from_ptr(param).to_bytes(),
                CStr::from_ptr(again).to_bytes() == b"1",
            )
            .as_ptr()
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_launch(job: *const c_char) -> *const c_char {
        // SAFETY: PID 1 has checked the presence of UPSTART_JOB.
        launch_script(unsafe { CStr::from_ptr(job) }.to_bytes()).map_or(ptr::null(), CStr::as_ptr)
    }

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
            child: *mut i32,
        ) -> i32;
        fn up_give(slot: i32) -> i32;
        fn up_retire_renderer() -> i32;
        fn up_exited(slot: i32, timeout: i32) -> i32;
        fn up_interrupt(slot: i32, pid: i32) -> i32;
        fn up_diagnose(slot: i32, pid: i32) -> i32;
        fn up_reconnect(slot: i32, old: i32) -> i32;
        fn up_joined(slot: i32, row: &Owner) -> i32;
        fn up_player(rows: &Snapshot);
        fn up_ohm_owner() -> i32;
        fn up_ohm_take(wait: i32) -> i32;
        fn up_ohm_reply(client: i32, pid: i32) -> i32;
        fn up_count() -> usize;
        fn up_scan(rows: &mut Snapshot) -> i32;
        fn up_report(label: *const c_char, rows: &Snapshot, count: usize);
        fn up_wait(ms: u32);
        fn up_audio_poll();
        fn up_welcomed() -> i32;
        fn up_session_checks();
        fn up_fault(slot: i32, pid: i32) -> i32;
        fn up_key_ready() -> i32;
        fn up_key_write(up: i32, down: i32) -> i32;
        fn up_key_receipt(after: i32) -> i32;
        fn up_playback_present(poll: i32) -> i32;
        fn up_policy_return(slot: i32, row: &Owner) -> i32;
        fn up_probe(slot: usize, row: &Owner);
    }

    // SAFETY: both callers supply bounded live buffers for this call only.
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_fifo_reader(data: *const u8, len: usize) -> i32 {
        // SAFETY: /proc command bytes belong to the synchronous caller.
        fifo_reader(unsafe { core::slice::from_raw_parts(data, len) }) as i32
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_video_end(
        reader: i32,
        player: i32,
        data: *const u8,
        len: usize,
    ) -> i32 {
        // SAFETY: only the bytes returned by the receipt read are passed.
        video_end(reader, player, unsafe {
            core::slice::from_raw_parts(data, len)
        }) as i32
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_bus_slot(data: *const u8, len: usize) -> i32 {
        bus_slot(unsafe { core::slice::from_raw_parts(data, len) })
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_session_starter(data: *const u8, len: usize) -> i32 {
        // SAFETY: the caller passes the initialized bytes read from procfs.
        session_starter(unsafe { core::slice::from_raw_parts(data, len) }) as i32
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

    fn command(label: Option<&CStr>, args: &[&CStr], child: &mut i32) -> bool {
        let mut argv = [ptr::null(); 7];
        argv[0] = c"/sbin/initctl".as_ptr();
        for (slot, arg) in argv[1..].iter_mut().zip(args) {
            *slot = arg.as_ptr();
        }
        let mut out = [0u8; if cfg!(pr13_setup) { 4096 } else { 3072 }];
        // SAFETY: fixed NUL-terminated arguments and a live output buffer until waitpid.
        args.len() <= 5
            && unsafe {
                up_ctl(
                    label.map_or(ptr::null(), CStr::as_ptr),
                    argv.as_ptr(),
                    out.as_mut_ptr(),
                    out.len(),
                    child,
                ) >= 0
            }
    }

    fn control(label: &CStr, args: &[&CStr]) -> bool {
        command(Some(label), args, &mut 0)
    }

    // A single hardware event, independent of UIM, GPRS and NAS. Upstart
    // joins this with the request at the stock group-desktop position.
    #[cfg(daily)]
    #[unsafe(no_mangle)]
    extern "C" fn up_wlan_ready() -> i32 {
        use core::sync::atomic::{AtomicBool, Ordering};
        static SENT: AtomicBool = AtomicBool::new(false);
        if SENT.swap(true, Ordering::Relaxed) {
            return 0;
        }
        if command(None, &[c"emit", c"--no-wait", c"fajita-wlan-ready"], &mut 0) {
            1
        } else {
            -1
        }
    }

    // The plugin requests emission independently of the desktop timeline.
    // Only mwelcome needs to wait. A completed request is never reissued.
    #[unsafe(no_mangle)]
    extern "C" fn up_ohm_poll(wait: i32) -> i32 {
        static EVENT: OhmEvent = OhmEvent(core::sync::atomic::AtomicU8::new(OhmEvent::PENDING));
        EVENT.poll(
            // SAFETY: single desktop worker. A positive result transfers a verified descriptor.
            || unsafe { up_ohm_take(wait) },
            || {
                let mut pid = 0;
                command(None, &[c"emit", c"--no-wait", c"ohm-running"], &mut pid).then_some(pid)
            },
            // SAFETY: reply consumes the transferred descriptor exactly once.
            |fd, pid| unsafe { up_ohm_reply(fd, pid) == 1 },
        ) as i32
    }

    fn group_ready(count: usize) -> bool {
        let group = match count {
            2 => c"group-dbus",
            3 => c"xsession/dbus",
            4 => c"group-x",
            5 => c"group-dsme",
            n if n == SSC + 1 => {
                return started(c"group-mce") && started(c"group-hal");
            }
            n if n == HOME as usize + 1 => c"xsession/mthome",
            _ => return true,
        };
        started(group)
    }

    fn started(group: &CStr) -> bool {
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
                ptr::null_mut(),
            )
        };
        len > 0 && running(group.to_bytes(), &response[..len as usize])
    }

    use core::sync::atomic::{AtomicI32, Ordering::Relaxed};
    static MIX: AtomicI32 = AtomicI32::new(0);

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_audio_event(line: *const c_char) {
        // SAFETY: event_byte supplies one complete NUL-terminated line
        // on the same worker thread as observe().
        let data = unsafe { CStr::from_ptr(line) }.to_bytes();
        MIX.store(mix_event(MIX.load(Relaxed), data), Relaxed);
    }

    fn observe(label: &CStr, count: usize, polls: u32) -> bool {
        let mut pending = label == c"session";
        if let Some(rows) = sample(
            polls,
            // SAFETY: synchronous calls on the desktop worker. up_scan
            // holds no pointer after return.
            |rows| unsafe {
                check_welcome(&mut pending, up_welcomed() == 1, || up_session_checks());
                if label == c"devices" {
                    up_audio_poll();
                }
                up_scan(rows) == 1
            },
            |rows| {
                // The load queue can finish before the introductory movie does.
                (label != c"devices" || MIX.load(Relaxed) == rows.owners[PULSE].inner)
                    && rows.matches(count, label == c"session")
                    && (label != c"final"
                        || if cfg!(pr13_wireless) {
                            rows.owners[NETWORKS + 1].inner > 1
                        } else {
                            (rows.owners[NETWORKS].inner > 1) == cfg!(pr13_networks)
                        })
                    && group_ready(count)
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
        (control(c"samples", &[c"emit", c"fajita-sensors-ready"])
            && observe(c"devices", SSC + 1, 30)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_graphics(slot: i32) -> i32 {
        let requested = match slot {
            XORG => control(c"panel", &[c"emit", c"--no-wait", c"fajita-x-ready"]),
            PLAYER => {
                (unsafe { up_ohm_owner() == 1 })
                    && control(c"ohm", &[c"status", c"ohmd"])
                    && control(
                        c"desktop",
                        &[c"emit", c"--no-wait", c"fajita-desktop-ready"],
                    )
            }
            THEME | LAUNCHER | COMPOSITOR | SYSTEM_UI | KEYBOARD | HOME => true,
            n if FEEDBACK.contains(&n) => true,
            _ => false,
        };
        if !requested {
            return 0;
        }
        // The player loop may first run as late as the Home handshake.
        // Service plugin requests between the blocking desktop handoffs too.
        if slot != XORG {
            up_ohm_poll(0);
        }
        // SAFETY: each accepted slot has a fixed descriptor contract.
        let pid = unsafe { up_give(slot) };
        if slot != XORG {
            up_ohm_poll(0);
        }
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
        let args: &[&CStr] = &[c"status", c"xsession/mwelcome"];
        (up_ohm_poll(1200) == 1 && control(c"welcome", args)) as i32
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_session() -> i32 {
        // Wait for the original load queue after GROUP_DESKTOP_DONE.
        // The first-boot branch spends four extra seconds in group-desktop.
        let ok = observe(c"session", persistent(), 320);
        if !ok {
            control(c"stalled", &[c"list"]);
        }
        ok as i32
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
                ptr::null_mut(),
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
        if !live.rebind_ready(count) {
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
            |s| s.rebind_ready(count) && replacement(live, s, wm, ime),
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

    fn key_delivery(after: bool) -> bool {
        let ready = key_sample(
            || unsafe { up_key_ready() == 1 },
            |pressed| unsafe { up_key_write(after as i32, pressed as i32) == 1 },
            |ms| unsafe { up_wait(ms) },
        );
        unsafe { up_key_receipt(after as i32) == 1 && ready }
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
            (OHM, c"ohm-restarted", c"ohmd"),
        ] {
            if slot == KEYS && !key_delivery(false) {
                return false;
            }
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
            if slot == OHM
                && !playback_ready(
                    |i| unsafe { up_playback_present(i) },
                    || unsafe { up_wait(200) },
                )
            {
                return false;
            }
            if unsafe { up_policy_return(slot, &after.owners[index]) } != 1
                || (slot == KEYS && !key_delivery(true))
                || !control(label, &[c"status", name])
            {
                return false;
            }
            let mut stable = Snapshot::default();
            if unsafe { up_scan(&mut stable) } != 1 || stable.owners != after.owners {
                return false;
            }
            before = stable;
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
    fn only_the_session_daemon_may_start_a_desktop_service() {
        let env = b"X=1\0DBUS_STARTER_ADDRESS=unix:path=/tmp/bus\0DBUS_STARTER_BUS_TYPE=session\0";
        assert!(session_starter(env));
        assert!(!session_starter(&env[..env.len() - 1]));
        assert!(!session_starter(&[&env[..], &env[..]].concat()));
        assert!(!session_starter(
            b"DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\0"
        ));
        assert!(!session_starter(
            b"DBUS_STARTER_ADDRESS=unix:path=/tmp/bus\0DBUS_STARTER_BUS_TYPE=system\0"
        ));
        assert!(!session_starter(
            b"DBUS_STARTER_ADDRESS=unix:path=/tmp/bus2\0DBUS_STARTER_BUS_TYPE=session\0"
        ));
    }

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
    fn daily_observations_need_the_live_client_and_independent_refresh() {
        let first = b"MOBILE profile\n";
        let phone = b"PHONE stage=listen\n";
        let stable = b"BASEBAND stable=1\n";
        let running = b"MODEM monitor running=1 rmtfs=1 ipa=1\n";
        let all = [first.as_slice(), phone, stable, running].concat();
        assert_eq!(daily_readback(0, b"MOBILE libconic-error\n"), 0);
        assert_eq!(daily_readback(0, &all), 1);
        assert_eq!(daily_readback(1, first), 0);
        for missing in [phone.as_slice(), stable, running] {
            let log = [phone.as_slice(), stable, running]
                .into_iter()
                .filter(|x| *x != missing)
                .collect::<Vec<_>>()
                .concat();
            assert_eq!(daily_readback(1, &log), 0);
        }
        assert_eq!(daily_readback(1, &all), 2);
        assert_eq!(daily_readback(2, &all), 0);
    }

    #[test]
    fn reception_needs_fresh_state_each_time() {
        let mut r = Reception::default();
        let home = b"SERVING ms=8000 mode=2 ready=1 registration=1 bars=4 detached=0\n";
        let down = b"SERVING ms=35000 mode=1 ready=1 registration=0 bars=0 detached=1\n";
        assert_eq!(r.step(1, false, home), 0);
        for (i, sample) in [home.as_slice(), down, home].into_iter().enumerate() {
            let t = 3000 * (i + 1) as i64;
            assert_eq!(r.step(t, true, sample), 0);
            assert_eq!(r.step(t + 1800, true, sample), i as u32 + 1);
            assert_eq!(r.step(t + 2000, true, sample), 0);
        }
        assert_eq!(r.step(40000, true, home), 0);
    }

    #[test]
    fn only_the_current_fifo_and_player_can_end_the_movie() {
        assert!(fifo_reader(
            b"/bin/sh\0/etc/init/xsession/fifo-to-initctl.sh\0"
        ));
        assert!(!fifo_reader(
            b"/bin/sh\0/etc/init/xsession/load-launcher.sh\0"
        ));
        assert!(!fifo_reader(
            b"/bin/sh\0/etc/init/xsession/fifo-to-initctl.sh\0extra\0"
        ));
        let ok = b"xsession/fifo-to-initctl start/running, process 21\nxsession/mprogressindicator start/running, process 22\n";
        assert!(video_end(21, 22, ok));
        for n in 0..ok.len() {
            assert!(!video_end(21, 22, &ok[..n]));
        }
        assert!(!video_end(20, 22, ok));
        assert!(!video_end(21, 23, ok));
        assert!(!video_end(22, 21, ok));
        assert!(!video_end(21, 22, &[&ok[..], b"\n"].concat()));
    }

    #[test]
    fn only_user_mode_launchers_have_scripts() {
        assert_eq!(
            launch_script(b"xsession/ui-startup/start-celluid"),
            Some(c"/etc/init/xsession/ui-startup/start-celluid.sh")
        );
        assert_eq!(
            launch_script(b"xsession/ui-startup/start-devlock"),
            Some(c"/etc/init/xsession/ui-startup/start-devlock.sh")
        );
        assert_eq!(launch_script(b"xsession/celluid"), None);
        assert_eq!(
            launch_script(b"xsession/ui-startup/start-devlock/extra"),
            None
        );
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
        for i in 0..=CELL {
            s.owners[i] = Owner {
                outer: 100 + i as i32,
                inner: 10 + i as i32,
            };
        }
        let player = Owner {
            outer: 89,
            inner: 8,
        };
        assert!(!s.playing(29));
        s.owners[PLAYER as usize] = player;
        let reader = s.owners[FIFO];
        s.owners[FIFO] = Owner::default();
        assert!(!s.playing(29));
        s.owners[FIFO] = reader;
        assert!(s.playing(29));
        assert!(!s.playing(28));
        let wrong = Owner::default();
        for slot in [PULSE, CSD, SSC, DEVLOCK] {
            let provider = s.owners[slot];
            s.owners[slot] = wrong;
            assert!(!s.playing(29));
            s.owners[slot] = provider;
        }
        let feed = s.owners[FEED];
        if cfg!(pr13_setup) {
            s.owners[FEED] = Owner::default();
        }
        let cell = s.owners[CELL];
        s.owners[CELL] = wrong;
        assert!(s.playing(29)); // Cell UI follows Home and DESKTOP_READY.
        assert!(!s.matches(CELL + 1, true));
        s.owners[CELL] = cell;
        assert!(s.matches(CELL + 1, true));
        assert!(!s.matches(PLAYER as usize, true));
        if !cfg!(pr13_fresh) {
            s.owners[FEED] = feed;
        }
        assert!(!s.ready(CELL + 1));
        s.owners[PLAYER as usize] = Owner::default();
        assert!(s.ready(CELL + 1));
    }

    #[test]
    fn ohm_waits_for_a_real_request_and_never_emits_twice() {
        for (request, pid, sent, delivered) in [
            (7, Some(67), true, true),
            (7, Some(67), false, false),
            (7, None, false, false),
            (7, Some(1), false, false),
            (-1, None, false, false),
        ] {
            let event = OhmEvent::default();
            assert!(!event.poll(|| 0, || panic!(), |_, _| panic!()));
            let mut closed = 0;
            assert_eq!(
                event.poll(
                    || request,
                    || {
                        assert!(request > 0);
                        pid
                    },
                    |fd, value| {
                        assert_eq!(fd, 7);
                        assert_eq!(value, if pid == Some(67) { 67 } else { 0 });
                        closed += 1;
                        sent
                    }
                ),
                delivered
            );
            assert_eq!(closed, i32::from(request > 0));
            assert_eq!(
                event.poll(|| panic!(), || panic!(), |_, _| panic!()),
                delivered
            );
        }
    }

    #[test]
    fn playback_wait_is_bounded_and_only_retries_absence() {
        assert!(playback_ready(|i| i32::from(i == 1), || panic!()));
        let mut polls = 0;
        assert!(playback_ready(|i| i32::from(i == 11), || polls += 1));
        assert_eq!(polls, 10);
        assert!(!playback_ready(|_| -1, || panic!()));
        assert!(!playback_ready(|_| 0, || polls += 1));
        assert_eq!(polls, 35);
    }

    #[test]
    fn delivery_requires_reader_before_press_and_after_release() {
        let mut samples = [false, false, true, true].into_iter();
        let mut writes = Vec::new();
        let mut waits = Vec::new();
        assert!(key_sample(
            || samples.next().unwrap(),
            |down| {
                writes.push(down);
                true
            },
            |ms| waits.push(ms)
        ));
        assert_eq!(writes, [true, false]);
        assert_eq!(waits, [25, 25, 100, 250]);
        assert!(!key_sample(|| false, |_| panic!(), |_| {}));
        assert!(!key_sample(|| true, |down| down, |_| {}));
        let mut samples = [true, false].into_iter();
        assert!(!key_sample(|| samples.next().unwrap(), |_| true, |_| {}));
    }

    #[test]
    fn descriptor_and_peer_contracts() {
        assert_eq!([OHM, TIMED, CONTEXT, KEYS].map(|s| up_channels(s)), [-1; 4]);
        assert_eq!(
            [XORG, COMPOSITOR, KEYBOARD, HOME].map(|s| up_channels(s)),
            [4, 3, 1, 2]
        );
        for slot in 0..SERVICES as i32 {
            let allowed = matches!(slot, 3 | 12 | 14..=16 | 18 | 19 | 31..=34);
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
    fn feed_follows_setup_and_cannot_appear_early() {
        let mut s = Snapshot::default();
        s.owners[INIT] = Owner { inner: 1, outer: 2 };
        let count = CELL + 1;
        for (i, entry) in s.owners[..count].iter_mut().enumerate() {
            *entry = Owner {
                inner: i as i32 + 2,
                outer: i as i32 + 4,
            };
        }
        let feed = s.owners[FEED];
        assert!(!s.matches_feed(count, true, true, false));
        assert_eq!(s.rebind_ready(count), !cfg!(pr13_fresh));
        assert!(s.matches_feed(count, true, false, false));
        s.owners[FEED] = Owner::default();
        assert!(s.matches_feed(count, true, true, true));
        assert!(s.matches_feed(count, true, true, false));
        assert!(!s.matches_feed(count, true, false, false));
        s.owners[NETWORKS] = Owner {
            inner: 66,
            outer: 70,
        };
        s.owners[NETWORKS + 1] = Owner {
            inner: 67,
            outer: 71,
        };
        #[cfg(daily)]
        {
            assert!(!s.matches_feed(count, false, true, true));
            s.owners[NETWORKS + 2] = Owner {
                inner: 68,
                outer: 72,
            };
        }
        assert_eq!(
            s.matches_feed(count, false, true, true),
            !cfg!(pr13_wireless)
        );
        assert!(!s.matches_feed(count, false, true, false));
        s.owners[FEED] = feed;
        assert!(!s.matches_feed(count, false, true, true));
        assert_eq!(
            s.matches_feed(count, false, true, false),
            !cfg!(pr13_wireless)
        );
        s.owners[CELL] = Owner::default();
        assert!(!s.matches_feed(count, false, true, false));
    }

    #[test]
    fn welcome_observation_runs_once_before_the_load_queue_is_ready() {
        let mut pending = true;
        let mut calls = Vec::new();
        for poll in 0..5 {
            check_welcome(&mut pending, poll >= 2, || calls.push(poll));
        }
        assert_eq!(calls, [2]);
        check_welcome(&mut false, true, || panic!("not a session"));
    }

    #[test]
    fn boot_counter_must_match_this_boot_and_the_first_boot_marker() {
        let id = b"0123456789abcdef0123456789abcdef";
        let row = b"1  1  1     0123456789abcdef0123456789abcdef";
        assert_eq!(boot_state(b"1  0  0      0", id, true), 0);
        assert_eq!(boot_state(row, id, false), 1);
        assert_eq!(boot_state(row, id, true), -1);
        assert_eq!(boot_state(row, &[b'a'; 32], false), -1);
        assert_eq!(boot_state(b"1 0 0 0", b"", true), -1);
        assert_eq!(boot_state(b"1 0 0 0", &[b'z'; 32], true), -1);
        assert_eq!(boot_state(b"1 0 0 0", id, false), -1);
        assert_eq!(boot_state(b"1 0 0 0 0", id, true), -1);
        assert_eq!(boot_state(b"2 0 0 0", id, true), -1);
    }

    #[test]
    fn only_setup_exposes_completion_jobs_and_only_the_exact_paths() {
        for name in [
            "xsession/tracker-stop",
            "fajita-startup-signals",
            "xsession/cherryui",
            "xsession/ui-startup/start-cherry",
            "xsession/swipe-tutorial",
            "xsession/ui-startup/start-desktop",
        ] {
            let script = launch_script(name.as_bytes());
            if cfg!(pr13_setup) {
                assert_eq!(
                    script.unwrap().to_str().unwrap(),
                    format!("/etc/init/{name}.sh")
                );
            } else {
                assert!(script.is_none());
            }
            assert!(launch_script(format!("{name}/extra").as_bytes()).is_none());
        }
    }

    #[test]
    fn only_the_first_invocation_gets_retail_boot_arguments() {
        assert_eq!(
            launch_arg(b"xsession/mstartup", b"-prestart", false),
            c"-prestart"
        );
        assert_eq!(launch_arg(b"xsession/mstartup", b"-prestart", true), c"");
        assert_eq!(
            launch_arg(b"xsession/cherryui", b"-prestart", false),
            c"-prestart"
        );
        assert_eq!(launch_arg(b"xsession/cherryui", b"-prestart", true), c"");
        assert_eq!(
            launch_arg(b"xsession/swipe-tutorial", b"-prestart", false),
            c""
        );
        assert_eq!(launch_arg(b"xsession/msyncd", b"-prestart", false), c"");
        assert_eq!(launch_arg(b"xsession/messageserver", b"0", false), c"0");
        assert_eq!(launch_arg(b"xsession/messageserver", b"0", true), c"1");
        assert_eq!(launch_arg(b"xsession/messageserver", b"", false), c"1");
    }

    #[test]
    fn network_owners_follow_the_selected_hardware_and_leave_on_shutdown() {
        let mut s = Snapshot::default();
        s.owners[INIT] = Owner {
            inner: 1,
            outer: 15,
        };
        let count = CELL + 1;
        for i in 0..count {
            s.owners[i] = Owner {
                inner: i as i32 + 2,
                outer: i as i32 + 20,
            };
        }
        let feed = s.owners[FEED];
        if cfg!(pr13_setup) {
            s.owners[FEED] = Owner::default();
        }
        assert!(s.matches(count, true));
        s.owners[NETWORKS] = Owner {
            inner: 92,
            outer: 205,
        };
        assert!(!s.matches(count, true) && !s.ready(count));
        s.owners[NETWORKS + 1] = Owner {
            inner: 93,
            outer: 206,
        };
        if !cfg!(pr13_fresh) {
            s.owners[FEED] = feed;
        }
        #[cfg(daily)]
        {
            assert!(!s.ready(count));
            s.owners[NETWORKS + 2] = Owner {
                inner: 94,
                outer: 207,
            };
        }
        assert_eq!(s.ready(count), !cfg!(pr13_wireless));
        s.owners[NETWORKS] = Owner::default();
        assert_eq!(s.ready(count), cfg!(pr13_wireless));
        assert!(!s.matches(count, true));
        assert!(!s.ready(SERVICES));
        s.owners[..count].fill(Owner::default());
        assert!(!s.ready(0));
        s.owners[NETWORKS..INIT].fill(Owner::default());
        assert!(s.ready(0));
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
