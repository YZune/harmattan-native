// SPDX-License-Identifier: GPL-2.0-or-later
//! The outer PID 1 keeps its namespaces. Compare the kernel's two PID views
//! before publishing the original init's children to the desktop observers.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(any(test, pr13_data))]
mod storage;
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
pub extern "C" fn up_client(
    slot: i32,
    request: u8,
    pid: i32,
    uid: u32,
    gid: u32,
    again: i32,
) -> i32 {
    let expected = if cfg!(pr13_overlay) && slot == LAUNCHER && again == 1 {
        slot | 0x80
    } else {
        slot
    };
    (up_channels(slot) > 0 && i32::from(request) == expected && pid > 1 && uid == 0 && gid == 0)
        as i32
}

#[unsafe(no_mangle)]
pub extern "C" fn up_watched(slot: i32) -> i32 {
    i32::from(up_replaceable(slot) == 1 || (cfg!(pr13_overlay) && slot == LAUNCHER))
}

#[cfg(pr13_overlay)]
fn launcher_mode(param: &[u8], respawn: &[u8]) -> i32 {
    // The original shell clears the exported PAR1 only on respawn.
    match (param, respawn) {
        (b"--boot-mode", b"0") => 1,
        (b"", b"1") => 2,
        _ => 0,
    }
}

#[cfg(pr13_overlay)]
fn launcher_progress(
    dead: i32,
    pending: impl FnOnce() -> i32,
    resume: impl FnOnce() -> i32,
) -> bool {
    // Never change launcher_pid or the session owner snapshot. Even a
    // successful retail restart must fail the stable-owner acceptance.
    match dead {
        0 => true,
        1 => match pending() {
            0 => true,
            1 => resume() == 1,
            _ => false,
        },
        _ => false,
    }
}

// The graphics worker observes the waiting helper from the outer mount
// namespace. Reuse the same guest path rules as the process observer.
fn graphics_init(exe: &[u8]) -> bool {
    #[cfg(pr13_overlay)]
    let exe = guest_program(exe, false);
    #[cfg(not(pr13_overlay))]
    let exe = Some(exe);
    exe == Some(b"/init")
}

#[cfg(pr13_overlay)]
#[repr(C)]
#[derive(Debug, PartialEq, Eq)]
pub struct PlayerExit {
    code: i32,
    signal: i32,
}

// Linux wait status from PIDFD_INFO_EXIT. Preserve unknown separately from
// normal exit, a signal (possibly with the core bit set), and playback EOS.
#[cfg(pr13_overlay)]
#[unsafe(no_mangle)]
pub extern "C" fn up_mpi_exit(status: i32) -> PlayerExit {
    let signal = status & 127;
    if (0..=0xffff).contains(&status) && status & 255 == 0 {
        PlayerExit {
            code: status >> 8,
            signal: 0,
        }
    } else if (1..=255).contains(&status) && (1..=64).contains(&signal) {
        PlayerExit { code: -1, signal }
    } else {
        PlayerExit {
            code: -1,
            signal: 0,
        }
    }
}

#[cfg(pr13_overlay)]
fn player_number(value: &str) -> bool {
    value.as_bytes().iter().all(u8::is_ascii_digit) && value.parse::<u32>().is_ok_and(|n| n != 0)
}

#[cfg(pr13_overlay)]
fn movie_frame(log: &[u8]) -> bool {
    // The same XShm hook logs upload=0 for the wave. Only the original
    // movie sink can supply a complete, positive frame record.
    log.split_inclusive(|&b| b == b'\n').any(|raw| {
        let Some(line) = core::str::from_utf8(raw)
            .ok()
            .and_then(|s| s.strip_suffix('\n'))
        else {
            return false;
        };
        let Some((frame, rest)) = line
            .strip_prefix("MPI upload=")
            .and_then(|s| s.split_once(" time="))
        else {
            return false;
        };
        rest.split_once(" hash=")
            .is_some_and(|(t, h)| player_number(frame) && player_number(t) && player_number(h))
    })
}

// The retail job can stay up after EOS. The hardware service reads the
// same root-owned stderr as the session observer, in bounded pieces on its
// existing ticks. Never retire the gap monitor on an exit or a partial log.
#[cfg(pr13_overlay)]
#[repr(C)]
#[derive(Default)]
pub struct AudioProgress {
    device: u64,
    inode: u64,
    size: u64,
    offset: u64,
    movie: i32,
    eos: i32,
    returned: i32,
    failed: i32,
}

#[cfg(pr13_overlay)]
#[repr(C)]
#[derive(Debug, PartialEq, Eq)]
pub struct AudioUpdate {
    playing: i32,
    tested: i32,
    report_error: i32,
}

#[cfg(pr13_overlay)]
impl AudioProgress {
    fn observe(&mut self, device: u64, inode: u64, size: u64, data: &[u8]) -> Option<bool> {
        if inode == 0
            || (self.inode != 0 && (self.device, self.inode) != (device, inode))
            || size < self.size
            || self.offset.checked_add(data.len() as u64)? > size
            || data.is_empty() && size > self.offset
        {
            return None;
        }
        self.device = device;
        self.inode = inode;
        self.size = size;
        for line in data.split_inclusive(|&b| b == b'\n') {
            if !line.ends_with(b"\n") {
                // Re-read the unfinished record from its start on the next tick.
                return Some(false);
            }
            self.offset += line.len() as u64;
            match line {
                b"MPI eos=1\n" if self.movie == 1 && self.eos == 0 => self.eos = 1,
                b"MPI bus_return=1\n" if self.eos == 1 && self.returned == 0 => self.returned = 1,
                _ if line.starts_with(b"MPI error=")
                    || line.starts_with(b"MPI eos=")
                    || line.starts_with(b"MPI bus_return=") =>
                {
                    return None;
                }
                _ if self.movie == 0 && line.starts_with(b"MPI upload=") && movie_frame(line) => {
                    self.movie = 1;
                }
                _ => {}
            }
        }
        Some(self.returned == 1 && self.offset == size)
    }

    fn tick(
        &mut self,
        file: Option<(u64, u64, u64, &[u8])>,
        capacity: usize,
        exited: bool,
    ) -> AudioUpdate {
        let prior = self.offset;
        let status = file.and_then(|(dev, ino, size, bytes)| {
            let ended = self.observe(dev, ino, size, bytes)?;
            // A full buffer without a newline cannot make forward progress.
            (bytes.len() != capacity || self.offset > prior).then_some(ended)
        });
        let ended = status == Some(true) && self.failed == 0;
        let error = self.failed == 0 && (status.is_none() || exited && !ended);
        self.failed |= i32::from(error);
        AudioUpdate {
            playing: i32::from(!ended && !exited),
            tested: i32::from(ended || exited),
            report_error: i32::from(error),
        }
    }
}

#[cfg(pr13_overlay)]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn up_mpi_audio(
    progress: &mut AudioProgress,
    device: u64,
    inode: u64,
    size: u64,
    data: *const u8,
    len: usize,
    capacity: usize,
    exited: i32,
) -> AudioUpdate {
    let file = (!data.is_null() && len <= capacity).then(|| {
        // SAFETY: the hardware tick owns both the state and the pread buffer.
        let bytes = unsafe { core::slice::from_raw_parts(data, len) };
        (device, inode, size, bytes)
    });
    progress.tick(file, capacity, exited == 1)
}

#[cfg(pr13_overlay)]
#[repr(C)]
#[derive(Debug, Default, PartialEq, Eq)]
struct PlayerSnapshot {
    wave: i32,
    movie: i32,
    watch: i32,
    decoder: i32,
    sink: i32,
    audio: i32,
    state: i32,
    result: i32,
    eos: i32,
    error: i32,
    returned: i32,
    capped: i32,
}

// A live player's stderr can end mid-record. Report only observed flags,
// the last complete playbin2 state change and its result. Missing factory
// results remain distinct from explicit creation failures.
#[cfg(pr13_overlay)]
fn player_snapshot(log: &[u8], capped: bool) -> PlayerSnapshot {
    let mut lines = log.split_inclusive(|&b| b == b'\n');
    if capped {
        lines.next(); // A bounded tail may also start mid-record.
    }
    let mut s = PlayerSnapshot {
        decoder: -1,
        sink: -1,
        audio: -1,
        result: -1,
        capped: capped.into(),
        ..Default::default()
    };
    for line in lines {
        match line {
            b"MPI watch=1\n" => s.watch = 1,
            b"MPI decoder=0\n" => s.decoder = 0,
            b"MPI decoder=1\n" => s.decoder = 1,
            b"MPI sink=0\n" => s.sink = 0,
            b"MPI sink=1\n" => s.sink = 1,
            b"MPI audio=0\n" => s.audio = 0,
            b"MPI audio=1\n" => s.audio = 1,
            b"MPI eos=1\n" => s.eos = 1,
            b"MPI error=1\n" => s.error = 1,
            b"MPI bus_return=1\n" => s.returned = 1,
            b"MPI bus_return=2\n" => s.returned = 2,
            _ if line.starts_with(b"MPI upload=") => s.movie |= movie_frame(line) as i32,
            _ => {
                let Some(raw) = line.strip_suffix(b"\n") else {
                    continue;
                };
                if let Some(serial) = raw.strip_prefix(b"MPI wave_frame=") {
                    s.wave |= core::str::from_utf8(serial).is_ok_and(player_number) as i32;
                } else if let Some([state @ b'1'..=b'4', rest @ ..]) =
                    raw.strip_prefix(b"MPI state=")
                    && let Some([result @ b'0'..=b'3']) = rest.strip_prefix(b" result=")
                {
                    s.state = i32::from(state - b'0');
                    s.result = i32::from(result - b'0');
                }
            }
        }
    }
    s
}

#[cfg(pr13_overlay)]
fn graphics_error(data: &[u8]) -> &'static core::ffi::CStr {
    for (message, reason) in [
        ("Cannot open log file", c"log-open"),
        ("error while loading shared libraries", c"loader"),
        ("undefined symbol:", c"symbol"),
        ("symbol lookup error:", c"symbol"),
        ("DISPLAY environment variable not set", c"display"),
        ("Failed to load the launcher library", c"launcher"),
        ("Daemon: dlopening booster failed", c"booster"),
        ("Daemon: can't find booster plugins", c"booster"),
        ("Daemon: Invalid booster plugin", c"booster"),
        ("SocketManager: Failed to", c"socket"),
        ("Server is already active for display", c"display-busy"),
        ("Cannot establish any listening sockets", c"socket"),
        ("Failed to load module", c"module"),
        ("no screens found", c"no-screen"),
        ("Fatal server error:", c"fatal"),
    ] {
        if data.windows(message.len()).any(|s| s == message.as_bytes()) {
            return reason;
        }
    }
    if data.is_empty() {
        c"unavailable"
    } else {
        c"unknown"
    }
}

#[cfg(pr13_overlay)]
fn job_signal(name: &str) -> Option<i32> {
    match name {
        "HUP" => Some(1),
        "ILL" => Some(4),
        "ABRT" => Some(6),
        "BUS" => Some(7),
        "KILL" => Some(9),
        "USR1" => Some(10),
        "SEGV" => Some(11),
        "USR2" => Some(12),
        "PIPE" => Some(13),
        "ALRM" => Some(14),
        "TERM" => Some(15),
        _ => name.parse().ok().filter(|s| (1..=64).contains(s)),
    }
}

#[cfg(all(daily, pr13_overlay))]
fn csd_exit(record: &[u8]) -> Option<(i32, i32)> {
    if record == b"ok   \n" {
        return Some((0, 0));
    }
    let data = record.strip_prefix(b"failed main ")?.strip_suffix(b"\n")?;
    let (status, signal) = core::str::from_utf8(data).ok()?.split_once(' ')?;
    match (status, signal) {
        ("", name) => Some((-1, job_signal(name)?)),
        (code, "") => Some((code.parse::<u8>().ok()?.into(), 0)),
        _ => None,
    }
}

#[cfg(pr13_overlay)]
fn event_text(raw: &[u8]) -> Option<(Option<i64>, &str)> {
    let line = core::str::from_utf8(raw.strip_suffix(b"\n")?).ok()?;
    // The retail file logger uses CLOCK_MONOTONIC and "%lu.%.3lu %s".
    // The second field is nanoseconds padded to at least three digits.
    let (stamp, line) = if line.as_bytes().first()?.is_ascii_digit() {
        let (stamp, body) = line.split_once(' ')?;
        let (sec, ns) = stamp.split_once('.')?;
        if !(3..=9).contains(&ns.len())
            || !sec.bytes().chain(ns.bytes()).all(|b| b.is_ascii_digit())
        {
            return None;
        }
        let ms = i64::from(sec.parse::<u32>().ok()?) * 1000 + ns.parse::<i64>().ok()? / 1_000_000;
        (Some(ms), body)
    } else {
        (None, line)
    };
    // Retail logger_kmsg prefixes the init line with one priority character.
    let line = match line.as_bytes() {
        [b'<', b'2'..=b'7', b'>', ..] => line[3..].strip_prefix("init: ")?,
        _ => line.strip_prefix("init: ").unwrap_or(line),
    };
    Some((stamp, line))
}

#[cfg(pr13_overlay)]
fn job_exit(line: &str) -> Option<(&str, i32, i32, i32)> {
    let (job, rest) = line.split_once(" process (")?;
    let (number, result) = rest.split_once(") ")?;
    let pid = number.parse::<i32>().ok().filter(|&n| n > 1)?;
    if result == "exited normally" {
        return Some((job, pid, 0, 0));
    }
    if let Some(status) = result.strip_prefix("terminated with status ") {
        return Some((job, pid, status.parse::<u8>().ok()?.into(), 0));
    }
    let signal = result.strip_prefix("killed by ")?;
    let name = signal
        .strip_suffix(" signal")
        .or_else(|| signal.strip_prefix("signal "))?;
    Some((job, pid, -1, job_signal(name)?))
}

#[cfg(pr13_overlay)]
fn main_exit(data: &[u8], expected: &str, pid: i32) -> (i32, i32) {
    data.split_inclusive(|&c| c == b'\n')
        .rev()
        .filter_map(|line| job_exit(event_text(line)?.1))
        .find_map(|(job, id, status, signal)| {
            (job == expected && id == pid).then_some((status, signal))
        })
        .unwrap_or((-1, 0))
}

#[cfg(pr13_overlay)]
fn service_name(name: &str) -> Option<&'static core::ffi::CStr> {
    // Return only compile-time labels, never log text, process IDs or arguments.
    let jobs = [
        c"csd",
        c"sscd",
        c"sensord",
        c"pulseaudio",
        c"gconfd",
        c"dbus",
        c"mce",
        c"ohmd",
        c"rich-core-dumps",
        c"pvrsrv-watch",
        c"aegis",
        c"aegis-session",
        c"timeconfig",
        c"sysconfig-middle",
        c"sysconfig-late",
        c"group-console",
        c"group-dbus",
        c"group-hal",
        c"group-mce",
        c"group-system",
        c"group-x",
        c"xomap",
        c"xsession",
        c"xsession/dbus",
        c"xsession/timed",
        c"xsession/immvibed",
        c"xsession/mfeedbackd",
        c"xsession/ngfd",
        c"xsession/mthemedaemon",
        c"xsession/applauncherd",
        c"xsession/qmkeyd",
        c"xsession/calendar-icon-update",
        c"xsession/tracker-stop",
        c"xsession/applifed",
        c"xsession/icd2",
        c"xsession/nped",
        c"xsession/sysuid",
        c"xsession/bluetoothd",
        c"xsession/wlancond",
    ];
    jobs.into_iter().find(|s| s.to_bytes() == name.as_bytes())
}

#[cfg(pr13_overlay)]
type ServiceExit = (&'static core::ffi::CStr, &'static core::ffi::CStr, i32, i32);

#[cfg(pr13_overlay)]
fn service_exit(raw: &[u8], stage: &core::ffi::CStr) -> Option<ServiceExit> {
    let (_, line) = event_text(raw)?;
    if let Some(name) = line
        .strip_suffix(" respawning too fast, stopped")
        .or_else(|| line.strip_suffix(" respawning too fast and is marked unrecoverable"))
    {
        return Some((service_name(name)?, c"respawn", -1, 0));
    }
    if let Some(rest) = line.strip_prefix("Failed to spawn ") {
        let (job, _) = rest.split_once(" process: ")?;
        let (name, phase) = job.split_once(' ')?;
        let phase = match phase {
            "main" => c"spawn-main",
            "pre-start" => c"spawn-pre-start",
            "post-start" => c"spawn-post-start",
            "pre-stop" => c"spawn-pre-stop",
            "post-stop" => c"spawn-post-stop",
            _ => return None,
        };
        return Some((service_name(name)?, phase, -1, 0));
    }
    let (job, _, status, signal) = job_exit(line)?;
    let (name, phase) = job.split_once(' ')?;
    let name = service_name(name)?;
    let live = stage == c"session" || stage == c"final";
    let phase = match phase {
        "main" if live || signal != 15 => c"main",
        "pre-start" if live || name == c"csd" || name == c"xsession/timed" => c"pre-start",
        "post-start" if live => c"post-start",
        "pre-stop" => c"pre-stop",
        "post-stop" => c"post-stop",
        _ => return None,
    };
    // A clean exit still loses a required owner before the stop request.
    let required = (live && name == c"csd")
        || (stage == c"final"
            && (name == c"xsession/applauncherd" || name == c"xsession/applifed"));
    (status != 0 || (required && phase == c"main")).then_some((name, phase, status, signal))
}

#[cfg(pr13_overlay)]
fn shutdown_window(log: &[u8], start: i64) -> (&[u8], bool, i32) {
    let mut offset = log.len();
    let mut remaining = offset;
    let mut marker = false;
    let mut matched = 0;
    for row in log.split_inclusive(|&c| c == b'\n').rev() {
        remaining -= row.len();
        let Some((Some(stamp), line)) = event_text(row) else {
            continue;
        };
        if stamp < start {
            break;
        }
        offset = remaining;
        marker |= line == "Handling core_shutdown event";
        if let Some((job, ..)) = job_exit(line)
            && let Some((name, _)) = job.split_once(' ')
            && service_name(name).is_some()
        {
            matched += 1;
        }
    }
    (&log[offset..], marker, matched)
}

// INFO messages from the retail file logger, in append order. Even a job
// with no post-stop script goes through post-stop on the way to waiting.
#[cfg(pr13_overlay)]
fn shutdown_order(
    log: &[u8],
    extent: i64,
    start: i64,
) -> (&'static core::ffi::CStr, &'static core::ffi::CStr) {
    const STEPS: [&str; 6] = [
        "xsession goal changed from start to stop",
        "xsession state changed from post-stop to waiting",
        "Handling core_shutdown event",
        "group-x goal changed from start to stop",
        "xomap goal changed from start to stop",
        "xomap state changed from post-stop to waiting",
    ];
    if extent < 0 || extent > log.len() as i64 || (!log.is_empty() && !log.ends_with(b"\n")) {
        return (c"truncated", c"unknown");
    }
    let mut step = 0;
    let mut bus = c"pending";
    let mut previous = start;
    for row in log.split_inclusive(|&c| c == b'\n') {
        let Some((Some(stamp), line)) = event_text(row) else {
            return (c"format", c"unknown");
        };
        if stamp < previous {
            return (c"clock", c"unknown");
        }
        previous = stamp;
        // stopped xsession and core_shutdown can both request the bus
        // stop. Record progress at core_shutdown, never wait for it here.
        if step < 3 {
            bus = match line {
                "xsession/dbus goal changed from start to stop" => c"stopping",
                "xsession/dbus state changed from killed to post-stop" => c"post-stop",
                "xsession/dbus state changed from post-stop to waiting" => c"waiting",
                _ => bus,
            };
        }
        if let Some(index) = STEPS.iter().position(|&s| line == s) {
            if step != index {
                return (if step == 0 { c"missing" } else { c"invalid" }, bus);
            }
            step += 1;
        }
    }
    let order = [
        c"missing",
        c"session",
        c"waiting",
        c"core",
        c"group-x",
        c"xomap",
        c"complete",
    ];
    (order[step], if step < 3 { c"unknown" } else { bus })
}

#[cfg(pr13_overlay)]
fn complete_tail(log: &[u8], capacity: usize) -> &[u8] {
    // A full read may have started inside a line. Reserve one lookbehind
    // byte so a complete first priority tag in the retained tail survives.
    if log.len() == capacity {
        return log.splitn(2, |&ch| ch == b'\n').nth(1).unwrap_or_default();
    }
    log
}

#[cfg(pr13_overlay)]
fn service_tail<'a>(
    log: &'a [u8],
    stage: &'a core::ffi::CStr,
) -> impl Iterator<Item = ServiceExit> + 'a {
    let events = log
        .split_inclusive(|&c| c == b'\n')
        .rev()
        .filter_map(move |line| service_exit(line, stage));
    // Keep a failing stop script or failed spawn visible even after many
    // daemon exits. Each observation appears once, newest first per group.
    let urgent = move |e: &ServiceExit| {
        stage == c"shutdown"
            && (e.1 == c"post-stop"
                || e.1 == c"pre-start"
                || e.1 == c"respawn"
                || e.1.to_bytes().starts_with(b"spawn-"))
    };
    events
        .clone()
        .filter(urgent)
        .chain(events.filter(move |e| !urgent(e)))
        .take(6)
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
    match (cfg!(pr13_overlay), command) {
        (false, b"/bin/dbus-daemon\0--system\0--nofork\0")
        | (true, b"/usr/bin/dbus-daemon\0--system\0--nofork\0") => 0,
        // xsession/dbus uses aegis-exec -l "exec dbus-daemon ...".
        (false, b"/bin/dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0")
        | (true, b"dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0") => 2,
        _ => -1,
    }
}

// launcher-compat's memnotify adapter publishes /proc/meminfo samples
// through these private files. Never mount or change a board cgroup.
#[cfg(pr13_overlay)]
fn standby_nodes(mut create: impl FnMut(&core::ffi::CStr, i32) -> bool) -> bool {
    let directory = 0;
    let file = 1;
    let fifo = 2;
    [
        (c"/syspart", directory),
        (c"/syspart/system", directory),
        (c"/syspart/system/applications", directory),
        (c"/syspart/system/applications/standby", directory),
        (c"/syspart/memory.memsw.limit_in_bytes", file),
        (c"/syspart/memory.memsw.usage_in_bytes", file),
        (c"/syspart/registered", file),
        (c"/syspart/cgroup.event_control", fifo),
        (
            c"/syspart/system/applications/standby/memory.limit_in_bytes",
            file,
        ),
        (
            c"/syspart/system/applications/standby/memory.memsw.usage_in_bytes",
            file,
        ),
        (c"/syspart/system/applications/standby/registered", file),
        (
            c"/syspart/system/applications/standby/cgroup.event_control",
            fifo,
        ),
        (c"/var/run/applifed.lock", file),
    ]
    .into_iter()
    .all(|(path, kind)| create(path, kind))
}

#[cfg(pr13_overlay)]
fn guest_program(exe: &[u8], report: bool) -> Option<&[u8]> {
    // The observer joins only the PID namespace. procfs renders the
    // executable relative to the outer filesystem, including the mount.
    let path = exe.strip_prefix(b"/run/pr13/merged")?;
    if path
        .strip_prefix(b"/")?
        .split(|&byte| byte == b'/')
        .any(|s| matches!(s, b"" | b"." | b".."))
        || path.ends_with(b" (deleted)")
    {
        return None;
    }
    // Keep the raw path for the early boot witnesses. Later service
    // reports use the same guest paths as their original declarations.
    Some(
        if report
            && matches!(
                path,
                b"/sbin/init" | b"/usr/bin/dbus-daemon" | b"/usr/lib/gconf2/gconfd-2"
            )
        {
            exe
        } else {
            path
        },
    )
}

#[cfg(pr13_overlay)]
fn guest_mapping(line: &[u8], library: &[u8]) -> bool {
    // procfs may show the path from the guest or the observing worker.
    // Only an executable file mapping with the complete path qualifies.
    let Some(line) = line.strip_suffix(b"\n") else {
        return false;
    };
    let mut fields = line
        .split(u8::is_ascii_whitespace)
        .filter(|s| !s.is_empty());
    if fields.nth(1) != Some(b"r-xp") {
        return false;
    }
    let (Some(inode), Some(path), None) = (fields.nth(2), fields.next(), fields.next()) else {
        return false;
    };
    inode != b"0"
        && inode.iter().all(u8::is_ascii_digit)
        && guest_program(path, false).unwrap_or(path) == library
}

#[cfg(pr13_overlay)]
const SESSION_LISTENER: &[u8] = b"/tmp/bus";

#[cfg(pr13_overlay)]
fn session_listener_path(path: &[u8]) -> bool {
    path.strip_suffix(b"\0") == Some(SESSION_LISTENER)
}

#[cfg(pr13_overlay)]
fn bus_socket(
    path: &[u8],
    mode: u32,
    owner: (u32, u32),
    expected: i32,
    peer: (i32, u32, u32),
) -> bool {
    // The system daemon binds and listens as root, chmods its socket 0777,
    // then drops to messagebus. SO_PEERCRED snapshots the listening IDs.
    // The session daemon already runs as user when it binds.
    let id = match path {
        b"/var/run/dbus/system_bus_socket" => 0,
        SESSION_LISTENER => 1000,
        _ => return false,
    };
    mode == 0o140777 && owner == (id, id) && expected > 1 && peer == (expected, id, id)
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

// dbus-daemon appends LF to both --print-* records. The retail export
// is also exactly one line. Convert only a complete line to a C string.
#[cfg(pr13_overlay)]
fn publication_line(record: &mut [u8]) -> bool {
    let Some((end, text)) = record.split_last_mut() else {
        return false;
    };
    if *end != b'\n' || text.is_empty() || text.iter().any(|b| b.is_ascii_control()) {
        return false;
    }
    *end = 0;
    true
}

fn publication(pid: i32, number: &[u8], address: &[u8], export: &[u8]) -> bool {
    if cfg!(pr13_overlay)
        && (number.first() == Some(&b'0') || !number.iter().all(u8::is_ascii_digit))
    {
        return false;
    }
    export.strip_prefix(b"export DBUS_SESSION_BUS_ADDRESS=") == Some(address)
        && session_info(pid, number, address)
}

mod session_address;
use session_address::session_address;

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

fn status_field<'a>(data: &'a [u8], key: &[u8]) -> Option<core::str::SplitAsciiWhitespace<'a>> {
    let mut rows = data
        .split(|b| *b == b'\n')
        .filter_map(|r| r.strip_prefix(key));
    let row = rows.next()?;
    if rows.next().is_some() {
        return None;
    }
    Some(core::str::from_utf8(row).ok()?.split_ascii_whitespace())
}

#[cfg(pr13_overlay)]
fn startup_identity(slot: usize, data: &[u8]) -> bool {
    let (uid, gid) = match slot {
        INIT => ("0", "0"),
        0 => ("30007", "30015"), // messagebus in the locked passwd and group
        1 | 2 => ("1000", "1000"), // gconfd and the session bus
        _ => return true,
    };
    status_field(data, b"Uid:").is_some_and(|ids| ids.eq([uid; 4]))
        && status_field(data, b"Gid:").is_some_and(|ids| ids.eq([gid; 4]))
}

fn owner(data: &[u8], pid: i32, parent: i32) -> Option<Owner> {
    let mut pp = status_field(data, b"PPid:")?;
    let mut ns = status_field(data, b"NSpid:")?;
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

// Keep only a fixed check name and a slot from the compiled job table.
// Never copy /proc fields, executable names or arguments into the report.
#[cfg(pr13_overlay)]
#[repr(C)]
#[derive(Clone, Copy)]
struct DeviceIssue {
    slot: usize,
    reason: *const core::ffi::c_char,
}

#[cfg(pr13_overlay)]
impl DeviceIssue {
    fn new(slot: usize, reason: &'static core::ffi::CStr) -> Self {
        Self {
            slot,
            reason: reason.as_ptr(),
        }
    }
}

#[repr(C)]
pub struct Snapshot {
    owners: [Owner; SERVICES + 1],
    #[cfg(pr13_overlay)]
    issue: DeviceIssue,
    #[cfg(pr13_overlay)]
    watcher_parent: Owner,
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            owners: [Owner::default(); SERVICES + 1],
            #[cfg(pr13_overlay)]
            issue: DeviceIssue::new(INIT + 1, c"scan"),
            #[cfg(pr13_overlay)]
            watcher_parent: Owner::default(),
        }
    }
}

impl Snapshot {
    // The locked session daemon forks a single-threaded activation monitor.
    // It retains the daemon's executable, argv and listener, installs SIGCHLD
    // and polls its self-pipe. It must never occupy the supervised job slot.
    #[cfg(pr13_overlay)]
    fn record_session(
        &mut self,
        pid: i32,
        init: i32,
        data: &[u8],
        previous: Owner,
        inherited: impl FnOnce(i32, i32) -> i32,
    ) -> bool {
        let field = |key: &[u8]| {
            let mut words = status_field(data, key)?;
            let first = words.next()?;
            words.next().is_none().then_some(first)
        };
        let parent = field(b"PPid:").and_then(|s| s.parse::<i32>().ok());
        let reason = if !startup_identity(2, data) {
            c"identity"
        } else if parent == Some(init) {
            return self.insert(2, pid, init, data);
        } else if previous.outer <= 1 || previous.inner <= 1 {
            c"bus-unverified"
        } else if previous.outer == pid {
            c"bus-owner-parent"
        } else if parent != Some(previous.outer) {
            c"bus-child-parent"
        } else if field(b"Threads:") != Some("1") {
            c"bus-child-threads"
        } else if !field(b"SigCgt:")
            .and_then(|s| u64::from_str_radix(s, 16).ok())
            .is_some_and(|mask| mask & (1 << (17 - 1)) != 0)
        {
            c"bus-child-sigchld"
        } else if let Some(child) =
            owner(data, pid, previous.outer).filter(|p| p.inner != previous.inner)
        {
            match inherited(previous.inner, child.inner) {
                1 => {
                    self.watcher_parent = previous;
                    return true;
                }
                0 => c"bus-listener-missing",
                -2 => c"bus-listener-extra",
                _ => c"bus-listener-unreadable",
            }
        } else {
            c"bus-child-pid"
        };
        self.issue = DeviceIssue::new(2, reason);
        false
    }

    fn insert(&mut self, slot: usize, pid: i32, init: i32, data: &[u8]) -> bool {
        let parent = if slot == INIT && pid == init {
            1
        } else if slot < SERVICES {
            init
        } else {
            #[cfg(pr13_overlay)]
            {
                self.issue = DeviceIssue::new(slot, c"pid");
            }
            return false;
        };
        let Some(row) = owner(data, pid, parent) else {
            #[cfg(pr13_overlay)]
            {
                let ppid = status_field(data, b"PPid:").and_then(|mut p| p.next()?.parse().ok());
                self.issue = DeviceIssue::new(
                    slot,
                    if ppid != Some(parent) {
                        c"parent"
                    } else {
                        c"pid"
                    },
                );
            }
            return false;
        };
        if init <= 1
            || self.owners[slot].outer != 0
            || self
                .owners
                .iter()
                .any(|p| p.outer == pid || p.inner == row.inner)
        {
            #[cfg(pr13_overlay)]
            {
                self.issue = DeviceIssue::new(slot, if init <= 1 { c"pid" } else { c"duplicate" });
            }
            return false;
        }
        self.owners[slot] = row;
        true
    }

    #[cfg(pr13_overlay)]
    fn missing_issue(&self, slot: usize) -> DeviceIssue {
        if self.issue.slot == slot {
            self.issue
        } else {
            DeviceIssue::new(slot, c"no-exe-match")
        }
    }

    #[cfg(pr13_overlay)]
    fn device_issue(&self, scanned: bool, mix: i32) -> DeviceIssue {
        if !scanned {
            // A rejected scan stops early. Unvisited slots are not evidence.
            return self.issue;
        }
        if let Some(slot) = core::iter::once(INIT)
            .chain(0..=SSC)
            .find(|&i| self.owners[i].outer == 0)
        {
            return self.missing_issue(slot);
        }
        if mix != self.owners[PULSE].inner {
            return DeviceIssue::new(PULSE, c"audio-owner");
        }
        if let Some(slot) = (SSC + 1..INIT).find(|&i| self.owners[i].outer != 0) {
            return DeviceIssue::new(slot, c"unexpected");
        }
        DeviceIssue::new(INIT + 1, c"group-state")
    }

    fn missing_home_owner(&self) -> Option<usize> {
        if self.owners[INIT].inner != 1 {
            return Some(INIT);
        }
        (0..=HOME as usize)
            .chain([FIFO, DEVLOCK, PLAYER as usize])
            .find(|&slot| self.owners[slot].inner <= 1)
    }

    fn playing(&self, home: i32) -> bool {
        self.missing_home_owner().is_none() && self.owners[HOME as usize].inner == home
    }

    #[cfg(pr13_overlay)]
    fn home_issue(&self, scanned: bool, home: i32) -> DeviceIssue {
        if !scanned {
            return self.issue;
        }
        if let Some(slot) = self.missing_home_owner() {
            return self.missing_issue(slot);
        }
        let slot = HOME as usize;
        DeviceIssue::new(
            slot,
            if self.owners[slot].inner != home {
                c"peer-pid"
            } else {
                c"group-state"
            },
        )
    }

    fn ready(&self, services: usize) -> bool {
        self.matches(services, false)
    }

    fn rebind_ready(&self, services: usize) -> bool {
        // A rebind can straddle either late group. replacement() also
        // requires that no existing owner is lost.
        #[cfg(pr13_overlay)]
        {
            self.owners[PLAYER as usize] == Owner::default() && self.matches(services, true)
        }
        #[cfg(not(pr13_overlay))]
        {
            self.ready(services)
                || (cfg!(pr13_setup) && self.matches_feed(services, false, true, true))
        }
    }

    fn matches(&self, services: usize, allow_player: bool) -> bool {
        #[cfg(pr13_overlay)]
        if allow_player {
            return self.session_blocker(services).is_none();
        }
        self.matches_feed(services, allow_player, cfg!(pr13_setup), cfg!(pr13_fresh))
    }

    fn pending_owner(&self, services: usize, feed_absent: bool) -> Option<usize> {
        (0..services).find(|&i| {
            if feed_absent && i == FEED {
                self.owners[i] != Owner::default()
            } else {
                self.owners[i].inner <= 1
            }
        })
    }

    #[cfg(pr13_overlay)]
    fn session_issue(&self, scanned: bool, services: usize) -> DeviceIssue {
        if !scanned {
            return self.issue;
        }
        self.session_blocker(services)
            .unwrap_or_else(|| DeviceIssue::new(INIT + 1, c"session-state"))
    }

    #[cfg(pr13_overlay)]
    fn session_blocker(&self, services: usize) -> Option<DeviceIssue> {
        if services <= CELL || services > PLAYER as usize {
            return Some(DeviceIssue::new(INIT + 1, c"session-state"));
        }
        if self.owners[INIT].inner != 1 {
            return Some(self.missing_issue(INIT));
        }
        if let Some(slot) = self.pending_owner(services, self.owners[FEED] == Owner::default()) {
            return Some(self.missing_issue(slot));
        }
        if let Some(slot) =
            (services..PLAYER as usize).find(|&slot| self.owners[slot] != Owner::default())
        {
            return Some(DeviceIssue::new(slot, c"unexpected"));
        }
        // group-networks starts BlueZ then ICD synchronously. Only its
        // completion releases group-nw-apps and hence FeedEngine. Their
        // progress is independent of the last load-queue handoff.
        let mut gap = false;
        for slot in [NETWORKS, NETWORKS + 1, FEED] {
            let row = self.owners[slot];
            if row == Owner::default() {
                gap = true;
            } else if gap || row.outer <= 1 || row.inner <= 1 {
                return Some(DeviceIssue::new(slot, c"unexpected"));
            }
        }
        None
    }

    #[cfg(pr13_overlay)]
    fn stop_target(&self) -> &'static core::ffi::CStr {
        // up_live is populated only after the first full session sample.
        if self.owners[HOME as usize].inner > 1 {
            c"xsession"
        } else {
            c"xomap"
        }
    }

    #[cfg(pr13_overlay)]
    fn keeps_session(&self, live: &Snapshot) -> bool {
        live.owners
            .iter()
            .zip(&self.owners)
            .all(|(old, current)| *old == Owner::default() || old == current)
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
            && self
                .pending_owner(services, setup && (allow_player || fresh))
                .is_none()
            && self.owners[services..end].iter().all(|r| r.outer == 0)
    }
}

// Procfs can enumerate the child first. Require the same verified daemon
// in this scan even when the requested snapshot expects no running jobs.
#[cfg(pr13_overlay)]
#[unsafe(no_mangle)]
extern "C" fn up_session_complete(s: &mut Snapshot) -> i32 {
    if s.watcher_parent != Owner::default() && s.watcher_parent != s.owners[2] {
        s.issue = DeviceIssue::new(2, c"bus-parent-missing");
        return 0;
    }
    1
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

#[cfg(pr13_overlay)]
impl PlayerSnapshot {
    fn movie_ended(&self) -> bool {
        self.movie == 1 && self.eos == 1 && self.error == 0 && self.returned == 1
    }
}

// The retail launcher has one trigger (VIDEO_END) and no main process.
// Only its completed post-start in this session's original list can
// identify the no-modem wait. The player stays up until DESKTOP_VISIBLE.
#[cfg(pr13_overlay)]
fn cell_wait(
    rows: &Snapshot,
    list: &[u8],
    playback: PlayerSnapshot,
) -> Result<(), &'static core::ffi::CStr> {
    if !list.ends_with(b"\n") || list.contains(&0) {
        return Err(c"list");
    }
    let single = |job: &[u8]| {
        let mut rows = list
            .split_inclusive(|&b| b == b'\n')
            .filter(|line| line.split(|b| b.is_ascii_whitespace()).next() == Some(job));
        let line = rows.next()?;
        rows.next().is_none().then_some(line)
    };
    let confirmed =
        |job: &[u8], expected| single(job).is_some_and(|line| running(job, line, Some(expected)));
    let reader = rows.owners[FIFO].inner;
    let player = rows.owners[PLAYER as usize].inner;
    let cell = rows.owners[CELL].inner;
    if reader == player || reader == cell || player == cell {
        return Err(c"owners");
    }
    if !confirmed(b"xsession/fifo-to-initctl", reader) {
        return Err(c"reader");
    }
    if !confirmed(b"xsession/mprogressindicator", player) {
        return Err(c"player");
    }
    if !confirmed(b"xsession/celluid", cell) {
        return Err(c"celluid");
    }
    if !playback.movie_ended() {
        return Err(c"playback");
    }
    let job = b"xsession/ui-startup/start-celluid";
    let line = single(job).ok_or(c"launcher")?;
    if running(job, line, None) {
        return Ok(());
    }
    let script = line
        .strip_prefix(job)
        .and_then(|s| s.strip_prefix(b" start/post-start, (post-start) process "))
        .and_then(|s| s.strip_suffix(b"\n"))
        .filter(|s| s.first() != Some(&b'0') && s.iter().all(u8::is_ascii_digit))
        .and_then(|s| core::str::from_utf8(s).ok()?.parse::<i32>().ok());
    if script.is_some_and(|pid| pid > 1 && ![reader, player, cell].contains(&pid)) {
        Err(c"post-start")
    } else {
        Err(c"launcher")
    }
}

// A healthy player may finish before unrelated session jobs. Observe a
// successful process scan once at EOS. Only the original launcher's exact
// post-start status permits a second look on an existing session poll.
#[cfg(pr13_overlay)]
#[derive(Default)]
struct CellProbe {
    retry: Option<([Owner; 3], u8)>,
    done: bool,
}

#[cfg(pr13_overlay)]
impl CellProbe {
    fn sample(
        &mut self,
        rows: &Snapshot,
        early: bool,
        playback: impl FnOnce() -> PlayerSnapshot,
        check: impl FnOnce(PlayerSnapshot) -> Result<(), &'static core::ffi::CStr>,
    ) -> Option<Result<(), &'static core::ffi::CStr>> {
        if self.done {
            return None;
        }
        let owners = [FIFO, PLAYER as usize, CELL].map(|slot| rows.owners[slot]);
        if early && (rows.missing_home_owner().is_some() || owners[2].inner <= 1) {
            return None;
        }
        if let Some((previous, skip)) = &mut self.retry {
            if previous != &owners {
                self.done = true;
                return Some(Err(c"changed"));
            }
            if early && *skip > 0 {
                *skip -= 1;
                return None;
            }
        }
        let frame = playback();
        if early && !frame.movie_ended() {
            return None;
        }
        let result = check(frame);
        if early && self.retry.is_none() && result == Err(c"post-start") {
            self.retry = Some((owners, 3));
            return None;
        }
        self.done = true;
        Some(result)
    }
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

const OBSERVE_MS: u32 = 50;

fn session_polls(first_boot_ms: u32) -> u32 {
    // Keep sampling while the retail group-desktop delays GROUP_DESKTOP_DONE.
    320 + first_boot_ms / OBSERVE_MS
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
fn running(group: &[u8], status: &[u8], expected: Option<i32>) -> bool {
    if let Some(pid) = expected {
        return main_pid(group, status) == Some(pid);
    }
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

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_launcher_mode(param: *const c_char, respawn: *const c_char) -> i32 {
        if param.is_null() || respawn.is_null() {
            return 0;
        }
        // SAFETY: the two getenv values remain live until base_environment.
        unsafe {
            launcher_mode(
                CStr::from_ptr(param).to_bytes(),
                CStr::from_ptr(respawn).to_bytes(),
            )
        }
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
        #[cfg(pr13_overlay)]
        fn jobs_launcher_exit(pid: i32, result: &mut PlayerExit) -> i32;
        #[cfg(pr13_overlay)]
        fn up_launcher_pending() -> i32;
        #[cfg(pr13_overlay)]
        fn up_launcher_resume() -> i32;
        #[cfg(pr13_overlay)]
        fn up_job_tail(path: *const c_char, uid: u32, data: *mut u8, size: usize) -> usize;
        #[cfg(pr13_overlay)]
        static up_file_log: i32;
        #[cfg(pr13_overlay)]
        fn up_event_open(path: *const c_char, offset: *mut i64) -> i32;
        #[cfg(pr13_overlay)]
        fn up_event_read(fd: i32, offset: i64, data: *mut u8, size: usize, end: *mut i64) -> isize;
        #[cfg(pr13_overlay)]
        fn up_shutdown_events(marker: i32, matched: i32, order: *const c_char, bus: *const c_char);
        #[cfg(pr13_overlay)]
        fn up_mpi_session_clock() -> i64;
        #[cfg(pr13_overlay)]
        fn up_mpi_cell_wait(
            reader: i32,
            player: i32,
            failure: *const c_char,
            phase: *const c_char,
            entered: i64,
        );
        #[cfg(pr13_overlay)]
        fn up_graphics_report(
            job: *const c_char,
            errors: *const c_char,
            log: *const c_char,
            status: i32,
            signal: i32,
        );
        #[cfg(pr13_overlay)]
        fn up_job_report(
            stage: *const c_char,
            job: *const c_char,
            phase: *const c_char,
            status: i32,
            signal: i32,
        );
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
        #[cfg(pr13_overlay)]
        fn up_bus_previous() -> Owner;
        #[cfg(pr13_overlay)]
        fn up_bus_inherited(parent: i32, child: i32) -> i32;
        #[cfg(pr13_overlay)]
        fn up_owner_issue(phase: *const c_char, issue: DeviceIssue);
        fn up_report(label: *const c_char, rows: &Snapshot, count: usize);
        #[cfg(pr13_overlay)]
        fn up_session_previous() -> Snapshot;
        fn up_wait(ms: u32);
        #[cfg(pr13_overlay)]
        fn up_first_boot_ms() -> u32;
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

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_checked_bus_listener(path: *const u8, len: usize) -> i32 {
        // SAFETY: the caller passes the bounded sun_path including its terminator.
        session_listener_path(unsafe { core::slice::from_raw_parts(path, len) }) as i32
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_graphics_init(exe: *const c_char) -> i32 {
        // SAFETY: jobs_attach passes a terminated, untruncated readlink result.
        graphics_init(unsafe { CStr::from_ptr(exe) }.to_bytes()) as i32
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    extern "C" fn up_standby_nodes(create: extern "C" fn(*const c_char, i32) -> i32) -> i32 {
        standby_nodes(|path, kind| create(path.as_ptr(), kind) == 1) as i32
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_guest_program(exe: *const c_char, report: i32) -> *const c_char {
        // SAFETY: the caller terminates the procfs readlink buffer and
        // consumes the returned suffix before reusing it.
        let exe = unsafe { CStr::from_ptr(exe) }.to_bytes();
        guest_program(exe, report != 0).map_or(ptr::null(), |path| path.as_ptr().cast())
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_guest_mapping(line: *const c_char, library: *const c_char) -> i32 {
        // SAFETY: both observers pass a terminated fgets buffer and literal.
        let line = unsafe { CStr::from_ptr(line) }.to_bytes();
        let library = unsafe { CStr::from_ptr(library) }.to_bytes();
        guest_mapping(line, library) as i32
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_bus_socket(
        path: *const c_char,
        mode: u32,
        uid: u32,
        gid: u32,
        expected: i32,
        pid: i32,
        peer_uid: u32,
        peer_gid: u32,
    ) -> i32 {
        // SAFETY: bus_ready passes its NUL-terminated Unix socket path.
        let path = unsafe { CStr::from_ptr(path) }.to_bytes();
        bus_socket(path, mode, (uid, gid), expected, (pid, peer_uid, peer_gid)) as i32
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

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_publication_line(data: *mut u8, len: usize) -> i32 {
        // SAFETY: the synchronous reader passes exactly the initialized
        // bytes of one writable buffer, borrowed only for this call.
        publication_line(unsafe { core::slice::from_raw_parts_mut(data, len) }) as i32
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
        #[cfg(pr13_overlay)]
        if slot == 2 {
            // SAFETY: same worker as the published bus owner. Both arguments
            // to the read-only descriptor check are validated inner PIDs.
            return s.record_session(
                pid,
                init,
                data,
                unsafe { up_bus_previous() },
                |parent, child| unsafe { up_bus_inherited(parent, child) },
            ) as i32;
        }
        #[cfg(pr13_overlay)]
        if !startup_identity(slot, data) {
            s.issue = DeviceIssue::new(slot, c"identity");
            return 0;
        }
        if slot == LAUNCHER as usize {
            match launcher_main(data, launcher) {
                Some(false) => return 1,
                None => {
                    #[cfg(pr13_overlay)]
                    {
                        s.issue = DeviceIssue::new(slot, c"pid");
                    }
                    return 0;
                }
                Some(true) => {}
            }
        }
        s.insert(slot, pid, init, data) as i32
    }

    const REPLY_SIZE: usize = if cfg!(pr13_overlay) {
        8192
    } else if cfg!(pr13_setup) {
        4096
    } else {
        3072
    };

    fn command_output<'a>(
        label: Option<&CStr>,
        args: &[&CStr],
        child: &mut i32,
        out: &'a mut [u8; REPLY_SIZE],
    ) -> Option<&'a [u8]> {
        if args.len() > 5 {
            return None;
        }
        let mut argv = [ptr::null(); 7];
        argv[0] = c"/sbin/initctl".as_ptr();
        for (slot, arg) in argv[1..].iter_mut().zip(args) {
            *slot = arg.as_ptr();
        }
        // SAFETY: fixed NUL-terminated arguments and a live output buffer until waitpid.
        let n = unsafe {
            up_ctl(
                label.map_or(ptr::null(), CStr::as_ptr),
                argv.as_ptr(),
                out.as_mut_ptr(),
                out.len(),
                child,
            )
        };
        out.get(..usize::try_from(n).ok()?)
    }

    fn command(label: Option<&CStr>, args: &[&CStr], child: &mut i32) -> bool {
        command_output(label, args, child, &mut [0; REPLY_SIZE]).is_some()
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

    fn group_ready(count: usize, rows: &Snapshot) -> bool {
        // The original jobs publish their sockets and address in post-start.
        // Require initctl to confirm the same live main PID within observe's
        // existing poll budget before the worker consumes these files.
        if cfg!(pr13_overlay) {
            if count == 3 {
                return started(c"xsession/dbus", Some(rows.owners[2].inner));
            }
            if count == 2 && !started(c"dbus", Some(rows.owners[0].inner)) {
                return false;
            }
        }
        let group = match count {
            2 => c"group-dbus",
            3 => c"xsession/dbus",
            4 => c"group-x",
            5 => c"group-dsme",
            n if n == SSC + 1 => {
                return started(c"group-mce", None) && started(c"group-hal", None);
            }
            n if n == HOME as usize + 1 => c"xsession/mthome",
            _ => return true,
        };
        started(group, None)
    }

    fn started(group: &CStr, expected: Option<i32>) -> bool {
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
        len > 0 && running(group.to_bytes(), &response[..len as usize], expected)
    }

    use core::sync::atomic::{AtomicI32, Ordering::Relaxed};
    static MIX: AtomicI32 = AtomicI32::new(0);

    #[cfg(all(daily, pr13_overlay))]
    fn observe_csd(label: &CStr, pid: i32) {
        static DEVICE_CSD: AtomicI32 = AtomicI32::new(0);
        if label == c"devices" {
            DEVICE_CSD.store(pid, Relaxed);
            return;
        }
        // A respawn can satisfy the live process count before session sampling.
        // Look up only the original guest PID before later exits obscure it.
        let first = DEVICE_CSD.load(Relaxed);
        if first <= 1 || first == pid || (pid <= 1 && label != c"stalled") {
            return;
        }
        DEVICE_CSD.store(0, Relaxed);
        let result = csd_exit(tail(c"/run/csd-exit", 0, &mut [0; 64]));
        let (status, signal) = if let Some(exit) = result {
            exit
        } else if pid > 1 {
            let mut buf = [0; 32768];
            let log = event_tail(&mut buf);
            main_exit(log, "csd main", first)
        } else {
            return;
        };
        // SAFETY: only fixed labels and the original owner's exit codes reach the report.
        unsafe {
            up_job_report(
                c"session".as_ptr(),
                c"csd".as_ptr(),
                c"main".as_ptr(),
                status,
                signal,
            )
        }
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn up_audio_event(line: *const c_char) {
        // SAFETY: event_byte supplies one complete NUL-terminated line
        // on the same worker thread as observe().
        let data = unsafe { CStr::from_ptr(line) }.to_bytes();
        MIX.store(mix_event(MIX.load(Relaxed), data), Relaxed);
    }

    #[cfg(pr13_overlay)]
    fn cell_report(
        rows: &Snapshot,
        probe: &CellProbe,
        early: bool,
        entered: i64,
        result: Result<(), &'static CStr>,
    ) {
        let phase = match (early, probe.retry.is_some()) {
            (true, false) => c"early",
            (true, true) => c"early-after-post-start",
            (false, false) => c"session",
            (false, true) => c"session-after-post-start",
        };
        // SAFETY: the worker receives only checked PIDs and static labels.
        unsafe {
            up_mpi_cell_wait(
                rows.owners[FIFO].inner,
                rows.owners[PLAYER as usize].inner,
                result.err().map_or(ptr::null(), CStr::as_ptr),
                phase.as_ptr(),
                entered,
            )
        }
    }

    fn observe(label: &CStr, count: usize, polls: u32) -> bool {
        let mut pending = label == c"session";
        #[cfg(pr13_overlay)]
        let mut issue = None;
        #[cfg(pr13_overlay)]
        let mut cell = CellProbe::default();
        #[cfg(pr13_overlay)]
        let entered = if pending {
            unsafe { up_mpi_session_clock() }
        } else {
            0
        };
        if let Some(rows) = sample(
            polls,
            // SAFETY: synchronous calls on the desktop worker. up_scan
            // holds no pointer after return.
            |rows| unsafe {
                check_welcome(&mut pending, up_welcomed() == 1, || up_session_checks());
                if label == c"devices" {
                    up_audio_poll();
                }
                let scanned = up_scan(rows) == 1;
                #[cfg(all(daily, pr13_overlay))]
                if scanned && (label == c"session" || label == c"final") {
                    observe_csd(label, rows.owners[CSD].inner);
                }
                #[cfg(pr13_overlay)]
                if label == c"devices" {
                    issue = Some((c"device", rows.device_issue(scanned, MIX.load(Relaxed))));
                } else if label == c"session" {
                    issue = Some((c"session", rows.session_issue(scanned, count)));
                    if scanned
                        && !pending
                        && !rows.matches(count, true)
                        && let Some(result) = cell.sample(
                            rows,
                            true,
                            || up_mpi_snapshot(),
                            |frame| {
                                let mut out = [0; REPLY_SIZE];
                                let list = command_output(None, &[c"list"], &mut 0, &mut out)
                                    .ok_or(c"list")?;
                                cell_wait(rows, list, frame)
                            },
                        )
                    {
                        cell_report(rows, &cell, true, entered, result);
                    }
                }
                scanned
            },
            |rows| {
                #[cfg(pr13_overlay)]
                if label == c"final" {
                    // SAFETY: a by-value copy from this worker, including
                    // any supervised rebinds and excluding the one-shot player.
                    let live = unsafe { up_session_previous() };
                    if !rows.keeps_session(&live) {
                        return false;
                    }
                }
                // The load queue can finish before the introductory movie does.
                (label != c"devices" || MIX.load(Relaxed) == rows.owners[PULSE].inner)
                    && rows.matches(count, label == c"session")
                    && (label != c"final"
                        || if cfg!(pr13_wireless) {
                            rows.owners[NETWORKS + 1].inner > 1
                        } else {
                            (rows.owners[NETWORKS].inner > 1) == cfg!(pr13_networks)
                        })
                    && group_ready(count, rows)
            },
            || unsafe { up_wait(OBSERVE_MS) },
        ) {
            #[cfg(all(daily, pr13_overlay))]
            if label == c"devices" {
                observe_csd(label, rows.owners[CSD].inner);
            }
            // SAFETY: up_report only reads the counted prefix and init record.
            unsafe { up_report(label.as_ptr(), &rows, count) };
            #[cfg(pr13_overlay)]
            if label == c"session" && !cell.done {
                let mut out = [0; REPLY_SIZE];
                let list = command_output(Some(label), &[c"list"], &mut 0, &mut out);
                if let Some(result) = cell.sample(
                    &rows,
                    false,
                    || up_mpi_snapshot(),
                    |frame| cell_wait(&rows, list.ok_or(c"list")?, frame),
                ) {
                    cell_report(&rows, &cell, false, entered, result);
                }
                return list.is_some();
            }
            return control(label, &[c"list"]);
        }
        control(c"missing", &[c"list"]);
        #[cfg(pr13_overlay)]
        if let Some((phase, issue)) = issue {
            // SAFETY: the phase and reason are static strings.
            unsafe { up_owner_issue(phase.as_ptr(), issue) };
        }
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

    #[cfg(pr13_overlay)]
    const EVENTS: &CStr = c"/proc/1/root/var/lib/upstart/events.log";

    #[cfg(pr13_overlay)]
    fn event_tail(buf: &mut [u8]) -> &[u8] {
        // SAFETY: immutable board flag for the Desktop replay.
        let path = if unsafe { up_file_log } == 1 {
            EVENTS
        } else {
            c"/proc/1/root/dev/upstart-log"
        };
        let capacity = buf.len();
        complete_tail(tail(path, 0, buf), capacity)
    }

    #[cfg(pr13_overlay)]
    fn tail<'a>(path: &CStr, uid: u32, buf: &'a mut [u8]) -> &'a [u8] {
        // SAFETY: synchronous bounded pread into this buffer.
        let n = unsafe { up_job_tail(path.as_ptr(), uid, buf.as_mut_ptr(), buf.len()) };
        &buf[..n]
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    extern "C" fn up_mpi_playing() -> i32 {
        movie_frame(tail(c"/tmp/mpi.log", 0, &mut [0; 4096])) as i32
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    extern "C" fn up_mpi_snapshot() -> PlayerSnapshot {
        const LIMIT: usize = 32768;
        let mut buf = [0; LIMIT];
        let data = tail(c"/tmp/mpi.log", 0, &mut buf);
        player_snapshot(data, data.len() == LIMIT)
    }

    #[cfg(pr13_overlay)]
    #[unsafe(no_mangle)]
    extern "C" fn up_graphics_failure(slot: i32, pid: i32) {
        let mut buf = [0; 4096];
        let (job, main, stderr, log) = match slot {
            XORG => (
                c"xorg",
                "xomap main",
                c"/tmp/xserver.log",
                graphics_error(tail(c"/tmp/Xorg.0.log", 1000, &mut buf)),
            ),
            LAUNCHER => (
                c"launcher",
                "xsession/applauncherd main",
                c"/tmp/launcher.log",
                c"none",
            ),
            _ => return,
        };
        let errors = graphics_error(tail(stderr, 0, &mut buf));
        let mut exit = up_mpi_exit(-1);
        // SAFETY: only the pidfd held from this handoff can supply a status.
        let (status, signal) =
            if slot == LAUNCHER && unsafe { jobs_launcher_exit(pid, &mut exit) } == 1 {
                (exit.code, exit.signal)
            } else {
                main_exit(event_tail(&mut buf), main, pid)
            };
        // SAFETY: only static labels and parsed exit numbers reach the paired report.
        unsafe { up_graphics_report(job.as_ptr(), errors.as_ptr(), log.as_ptr(), status, signal) }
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
            #[cfg(pr13_overlay)]
            if slot == LAUNCHER {
                report_job_tail(c"session");
            }
            return 0;
        }
        if slot == XORG && !observe(c"x", 4, 80) {
            #[cfg(pr13_overlay)]
            up_graphics_failure(XORG, pid);
            return 0;
        }
        if slot == HOME {
            // Both Xorg and Home use the PR1.3 expect-stop protocol. Wait
            // for Upstart to continue Home before calling its launch method.
            #[cfg(pr13_overlay)]
            let mut issue = None;
            let rows = sample(
                100,
                |s| {
                    // SAFETY: up_scan fills only this synchronous snapshot.
                    let scanned = unsafe { up_scan(s) == 1 };
                    #[cfg(pr13_overlay)]
                    {
                        issue = Some(s.home_issue(scanned, pid));
                    }
                    scanned
                },
                |s| s.playing(pid) && group_ready(HOME as usize + 1, s),
                || unsafe { up_wait(50) },
            );
            let Some(rows) = rows else {
                control(c"missing", &[c"list"]);
                #[cfg(pr13_overlay)]
                if let Some(issue) = issue {
                    // SAFETY: the reason is static. Report only the last poll.
                    unsafe { up_owner_issue(c"home".as_ptr(), issue) };
                }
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
        // Sample the guest marker once, before init-done can clear it.
        #[cfg(pr13_overlay)]
        let extra = unsafe { up_first_boot_ms() };
        #[cfg(not(pr13_overlay))]
        let extra = 0;
        let ok = observe(c"session", persistent(), session_polls(extra));
        if !ok {
            control(c"stalled", &[c"list"]);
            #[cfg(all(daily, pr13_overlay))]
            observe_csd(c"stalled", 0);
            #[cfg(pr13_overlay)]
            report_job_tail(c"session");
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
        #[cfg(pr13_overlay)]
        // SAFETY: synchronous calls on the same worker's verified job slots.
        if !launcher_progress(
            unsafe { up_exited(LAUNCHER, 0) },
            || unsafe { up_launcher_pending() },
            || unsafe { up_launcher_resume() },
        ) {
            return 0;
        }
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

    #[cfg(pr13_overlay)]
    fn report_job_tail(stage: &'static CStr) {
        let mut buf = [0; 32769];
        report_issues(stage, event_tail(&mut buf));
    }

    #[cfg(pr13_overlay)]
    #[inline(never)]
    fn report_shutdown(fd: i32, offset: i64, start: i64, success: bool) {
        // Desktop only. Keep the complete stop window for the full retail
        // job inventory, including the first request before the core event.
        let mut buf = [0; 128 * 1024];
        let mut end = offset;
        let n = if fd >= 0 {
            // SAFETY: consumes this worker's open fd and fills at most buf.len().
            unsafe { up_event_read(fd, offset, buf.as_mut_ptr(), buf.len(), &mut end) }
        } else {
            -1
        };
        let log = &buf[..n.max(0) as usize];
        let (window, marker, matched) = shutdown_window(log, start);
        let (order, bus) = if n < 0 {
            (c"unavailable", c"unknown")
        } else {
            shutdown_order(log, end - offset, start)
        };
        // SAFETY: only counts and static labels leave the private guest.
        unsafe { up_shutdown_events(marker as i32, matched, order.as_ptr(), bus.as_ptr()) };
        if !success {
            report_issues(c"shutdown", window);
        }
    }

    #[cfg(pr13_overlay)]
    fn report_issues(stage: &'static CStr, log: &[u8]) {
        let mut issues = service_tail(log, stage).peekable();
        let report = |job: &CStr, phase: &CStr, status, signal| {
            // SAFETY: only static labels and bounded codes reach the synchronous writer.
            unsafe { up_job_report(stage.as_ptr(), job.as_ptr(), phase.as_ptr(), status, signal) };
        };
        if issues.peek().is_none() {
            let reason = if log.is_empty() {
                c"unavailable"
            } else {
                c"unknown"
            };
            report(reason, c"none", -1, 0);
        }
        for (name, phase, status, signal) in issues {
            report(name, phase, status, signal);
        }
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_shutdown(replay: i32) -> i32 {
        let stable = observe(c"final", persistent(), 1);
        #[cfg(pr13_overlay)]
        if !stable {
            report_job_tail(c"final");
        }
        let tested = stable
            && match replay {
                0 => true,
                1 => recovery(),
                2 => policy_recovery(),
                _ => false,
            };
        #[cfg(pr13_overlay)]
        let log = (unsafe { up_file_log } == 1).then(|| {
            let mut offset = 0;
            // SAFETY: same clock as the retail logger. Pin its current
            // file and offset before sending the first stop request.
            let start = unsafe { up_mpi_session_clock() };
            let fd = unsafe { up_event_open(EVENTS.as_ptr(), &mut offset) };
            (fd, offset, start)
        });
        #[cfg(pr13_overlay)]
        let stopped = {
            // Like retail shutdown.conf and reboot.conf, wait for xsession.
            // Only a failed boot without a session still needs direct X cleanup.
            // SAFETY: by-value snapshot from this worker's session report.
            let target = unsafe { up_session_previous() }.stop_target();
            let mut buf = [0; REPLY_SIZE];
            let response = command_output(Some(c"stop"), &[c"stop", target], &mut 0, &mut buf);
            target == c"xsession" && response == Some(&b"xsession stop/waiting\n"[..])
        };
        #[cfg(not(pr13_overlay))]
        let stopped = control(c"stop", &[c"stop", c"xomap"]);
        let down = control(c"shutdown", &[c"emit", c"core_shutdown"]);
        #[cfg(pr13_overlay)]
        if let Some((fd, offset, start)) = log {
            report_shutdown(fd, offset, start, stopped && down);
        } else if !stopped || !down {
            report_job_tail(c"shutdown");
        }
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

    #[cfg(pr13_overlay)]
    #[test]
    fn launcher_cannot_rejoin_a_live_owner_or_repeat_boot_mode() {
        let token = LAUNCHER as u8;
        assert_eq!(up_watched(LAUNCHER), 1);
        assert_eq!(up_replaceable(LAUNCHER), 0);
        assert_eq!(launcher_mode(b"--boot-mode", b"0"), 1);
        assert_eq!(launcher_mode(b"", b"1"), 2);
        for (arg, again) in [(b"".as_slice(), b"0"), (b"--boot-mode", b"1"), (b"", b"2")] {
            assert_eq!(launcher_mode(arg, again), 0);
        }
        assert_eq!(up_client(LAUNCHER, token, 56, 0, 0, 1), 0);
        assert_eq!(up_client(LAUNCHER, token | 128, 56, 0, 0, 0), 0);
        assert_eq!(up_client(LAUNCHER, token | 128, 56, 0, 0, 1), 1);
        assert_eq!(up_client(LAUNCHER, token | 128, 56, 1000, 0, 1), 0);
        assert_eq!(up_client(KEYBOARD, KEYBOARD as u8 | 128, 56, 0, 0, 1), 0);
        assert!(launcher_progress(0, || panic!(), || panic!()));
        assert!(!launcher_progress(-1, || panic!(), || panic!()));
        assert!(launcher_progress(1, || 0, || panic!()));
        assert!(!launcher_progress(1, || -1, || panic!()));
        assert!(!launcher_progress(1, || 1, || 0));
        assert!(launcher_progress(1, || 1, || 1));
    }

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

    #[cfg(pr13_overlay)]
    #[test]
    fn retail_publication_requires_one_complete_line_and_a_canonical_pid() {
        let address = b"unix:path=/tmp/bus,guid=abcdef0123456789abcdef0123456789";
        let export = [b"export DBUS_SESSION_BUS_ADDRESS=".as_slice(), address].concat();
        for line in [b"34".as_slice(), address, &export] {
            let raw = [line, b"\n"].concat();
            for end in 0..raw.len() {
                assert!(!publication_line(&mut raw[..end].to_vec()));
            }
            for tail in [b"\n".as_slice(), b"\r\n", b"\0\n", b"more\n"] {
                assert!(!publication_line(&mut [raw.as_slice(), tail].concat()));
            }
            let mut complete = raw;
            assert!(publication_line(&mut complete));
            assert_eq!(complete, [line, b"\0"].concat());
        }
        for bad in [b"\n".as_slice(), b"\r\n", b"3\04\n", b"34\r\n"] {
            assert!(!publication_line(&mut bad.to_vec()));
        }
        assert!(publication(34, b"34", address, &export));
        for bad in [b"+34".as_slice(), b"034", b"33", b"", b"2147483648"] {
            assert!(!publication(34, bad, address, &export));
        }
    }

    #[test]
    fn distinguish_the_same_binary_and_authenticate_the_address() {
        let published = b"export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus";
        assert!(publication(5, b"5", b"unix:path=/tmp/bus", published));
        assert!(!publication(5, b"5", b"unix:path=/tmp/bus", b"stale"));
        for (slot, projected, original) in [
            (
                0,
                &b"/bin/dbus-daemon\0--system\0--nofork\0"[..],
                &b"/usr/bin/dbus-daemon\0--system\0--nofork\0"[..],
            ),
            (
                2,
                &b"/bin/dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0"[..],
                &b"dbus-daemon\0--session\0--nofork\0--print-address=5\0--print-pid=6\0"[..],
            ),
        ] {
            let (wanted, wrong) = if cfg!(pr13_overlay) {
                (original, projected)
            } else {
                (projected, original)
            };
            assert_eq!(bus_slot(wanted), slot);
            assert_eq!(bus_slot(wrong), -1);
            assert_eq!(bus_slot(&wanted[1..]), -1);
            assert_eq!(bus_slot(&wanted[..wanted.len() - 1]), -1);
            assert_eq!(bus_slot(&[wanted, b"--fork\0"].concat()), -1);
        }
        assert_eq!(bus_slot(b"dbus-daemon\0--system\0--nofork\0"), -1);
        assert_eq!(
            bus_slot(b"dbus-daemon\0--session\0--nofork\0--print-address=6\0--print-pid=5\0"),
            -1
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

    #[cfg(pr13_overlay)]
    #[test]
    fn standby_nodes_are_private_and_stop_at_first_failure() {
        let mut rows = Vec::new();
        assert!(standby_nodes(|path, kind| {
            rows.push((path.to_str().unwrap().to_owned(), kind));
            true
        }));
        assert_eq!(rows.len(), 13);
        assert!(rows[..4].iter().all(|(_, kind)| *kind == 0));
        for prefix in ["/syspart", "/syspart/system/applications/standby"] {
            for (name, kind) in [
                ("memory.memsw.usage_in_bytes", 1),
                ("registered", 1),
                ("cgroup.event_control", 2),
            ] {
                assert!(rows.contains(&(format!("{prefix}/{name}"), kind)));
            }
        }
        for i in 0..rows.len() {
            let mut attempts = 0;
            assert!(!standby_nodes(|_, _| {
                attempts += 1;
                attempts <= i
            }));
            assert_eq!(attempts, i + 1);
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn guest_observers_require_the_resolved_executable_mapping() {
        let path = "/lib/libc-2.10.1.so";
        let maps = |row: &str| guest_mapping(row.as_bytes(), path.as_bytes());
        let fields = "400000-480000 r-xp 00000000 07:00 135978  ";
        for prefix in ["", "/run/pr13/merged"] {
            for app in [
                "/usr/bin/conndlgs",
                "/usr/bin/applifed.x",
                "/usr/lib/applauncherd/libmbooster.so",
                "/usr/lib/libfajita-call-peer.so",
                "/usr/bin/duicontrolpanel.launch",
            ] {
                let row = format!("{fields}{prefix}{app}\n");
                assert!(guest_mapping(row.as_bytes(), app.as_bytes()));
                assert!(!guest_mapping(
                    row.replace(app, &format!("{app}.old")).as_bytes(),
                    app.as_bytes()
                ));
            }
            let row = format!("{fields}{prefix}{path}\n");
            assert!(maps(&row));
            assert!(!maps(row.trim_end()));
            assert!(!maps(&row.replace("r-xp", "r--p")));
            assert!(!maps(&row.replace("135978", "0")));
            for other in [
                "/lib/libc.so.6",
                "/tmp/lib/libc-2.10.1.so",
                "/lib/libc-2.10.1.so.old",
                "/lib/libc-2.10.1.so (deleted)",
            ] {
                assert!(!maps(&row.replace(path, other)));
            }
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn guest_root_and_startup_ids_are_distinct_from_the_board() {
        for path in [
            "/sbin/init",
            "/usr/bin/dbus-daemon",
            "/usr/lib/gconf2/gconfd-2",
            "/sbin/mce",
        ] {
            let full = format!("/run/pr13/merged{path}");
            assert_eq!(guest_program(full.as_bytes(), false), Some(path.as_bytes()));
            assert_eq!(
                guest_program(full.as_bytes(), true),
                Some(if path == "/sbin/mce" {
                    path.as_bytes()
                } else {
                    full.as_bytes()
                })
            );
            assert_eq!(guest_program(path.as_bytes(), false), None);
            for bad in [
                "/run/pr13/merged2",
                "/run/pr13/merged/..",
                "/run/pr13/merged/",
                "/run/pr13/merged/.",
                "/run/pr13/lower",
                "/run/pr13/board",
            ] {
                assert_eq!(
                    guest_program(format!("{bad}{path}").as_bytes(), false),
                    None
                );
            }
            assert_eq!(
                guest_program(format!("{full} (deleted)").as_bytes(), true),
                None
            );
        }
        let init = b"Uid: 0 0 0 0\nGid: 0 0 0 0\n";
        let system = b"Uid: 30007 30007 30007 30007\nGid: 30015 30015 30015 30015\n";
        let user = b"Uid:\t1000\t1000\t1000\t1000\nGid:\t1000\t1000\t1000\t1000\n";
        for slot in [INIT, 0, 1, 2] {
            assert_eq!(startup_identity(slot, init), slot == INIT);
            assert_eq!(startup_identity(slot, system), slot == 0);
            assert_eq!(startup_identity(slot, user), slot == 1 || slot == 2);
            assert!(!startup_identity(slot, b""));
        }
        for wrong in [
            "Uid: 30007 30007 0 30007\nGid: 30015 30015 30015 30015\n",
            "Uid: 30007 30007 30007 30007\nGid: 30015 30015 30015 0\n",
            "Uid: 30007 30007 30007 30007\nGid: 30015 30015 30015\n",
            "Uid: 30007 30007 30007 30007\nGid: 30007 30007 30007 30007\n",
        ] {
            assert!(!startup_identity(0, wrong.as_bytes()));
        }
        assert!(!startup_identity(0, &[&system[..], &system[..]].concat()));
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn session_activation_monitor_never_substitutes_for_the_daemon() {
        let daemon = Owner {
            outer: 53,
            inner: 8,
        };
        let identity = "Uid: 1000 1000 1000 1000\nGid: 1000 1000 1000 1000\n";
        let main = format!("{identity}PPid: 34\nNSpid: 53 8\n");
        let child =
            format!("{identity}PPid: 53\nNSpid: 66 16\nThreads: 1\nSigCgt: 0000000000010001\n");
        let parent =
            |s: &mut Snapshot| s.record_session(53, 34, main.as_bytes(), daemon, |_, _| panic!());
        let monitor = |s: &mut Snapshot| {
            s.record_session(66, 34, child.as_bytes(), daemon, |p, c| {
                assert_eq!((p, c), (8, 16));
                1
            })
        };
        for first in [false, true] {
            let mut s = Snapshot::default();
            if first {
                assert!(monitor(&mut s));
                assert_eq!(s.owners[2], Owner::default());
                assert!(parent(&mut s));
            } else {
                assert!(parent(&mut s));
                assert!(monitor(&mut s));
            }
            assert_eq!(up_session_complete(&mut s), 1);
            assert_eq!(s.owners[2], daemon);
            // A second Upstart child is still a duplicate, regardless of argv.
            let sibling = child.replace("PPid: 53", "PPid: 34");
            assert!(!s.record_session(66, 34, sibling.as_bytes(), daemon, |_, _| panic!()));
        }
        let mut s = Snapshot::default();
        assert!(monitor(&mut s));
        assert_eq!(up_session_complete(&mut s), 0);
        s.owners[2] = Owner {
            outer: 54,
            inner: 8,
        };
        assert_eq!(up_session_complete(&mut s), 0);
        for wrong in [
            child.replace("PPid: 53", "PPid: 52"),
            child.replace("53\n", "53\nPPid: 53\n"),
            child.replace("Uid: 1000", "Uid: 0"),
            child.replace("Gid: 1000", "Gid: 0"),
            child.replace("66 16", "66 8"),
            child.replace("66 16", "66 16 2"),
            child.replace("Threads: 1", "Threads: 2"),
            child.replace("10001", "00001"),
        ] {
            assert!(!s.record_session(66, 34, wrong.as_bytes(), daemon, |_, _| panic!()));
        }
        assert!(!s.record_session(66, 34, child.as_bytes(), Owner::default(), |_, _| panic!()));
        for failure in [0, -1, -2] {
            assert!(!s.record_session(66, 34, child.as_bytes(), daemon, |_, _| failure));
        }
        assert!(session_listener_path(b"/tmp/bus\0"));
        for wrong in [
            b"/tmp/bus".as_slice(),
            b"/tmp/bus\0x\0",
            b"\0/tmp/bus\0",
            b"/tmp/bus2\0",
        ] {
            assert!(!session_listener_path(wrong));
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn bus_listener_matches_the_supervised_pid_and_binding_user() {
        for (path, id) in [("/var/run/dbus/system_bus_socket", 0), ("/tmp/bus", 1000)] {
            let check = |mode, owner, peer| bus_socket(path.as_bytes(), mode, owner, 23, peer);
            let owner = (id, id);
            let peer = (23, id, id);
            assert!(check(0o140777, owner, peer));
            for mode in [0o100777, 0o120777, 0o140755, 0o141777] {
                assert!(!check(mode, owner, peer));
            }
            assert!(!check(0o140777, (30007, 30015), peer));
            assert!(!check(0o140777, (id, 30015), peer));
            assert!(!check(0o140777, owner, (24, id, id)));
            assert!(!check(0o140777, owner, (23, 30007, id)));
            assert!(!check(0o140777, owner, (23, id, 30015)));
            assert!(!bus_socket(b"/tmp/bus2", 0o140777, owner, 23, peer));
            assert!(!bus_socket(
                path.as_bytes(),
                0o140777,
                owner,
                1,
                (1, id, id)
            ));
        }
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
    fn graphics_helper_uses_only_the_expected_mount_view() {
        assert_eq!(graphics_init(b"/init"), !cfg!(pr13_overlay));
        assert_eq!(graphics_init(b"/run/pr13/merged/init"), cfg!(pr13_overlay));
        for path in [
            "/sbin/init",
            "/run/pr13/merged/sbin/init",
            "/run/pr13/merged2/init",
            "/run/pr13/merged/../init",
            "/run/pr13/merged//init",
            "/run/pr13/merged/init (deleted)",
            "/run/pr13/lower/init",
        ] {
            assert!(!graphics_init(path.as_bytes()));
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn player_exit_is_independent_from_movie_delivery() {
        for (status, code, signal) in [
            (0, 0, 0),
            (1 << 8, 1, 0),
            (255 << 8, 255, 0),
            (15, -1, 15),
            (11 | 128, -1, 11),
            (-1, -1, 0),
            (0x7f, -1, 0),
            (0xffff, -1, 0),
            (0x10000, -1, 0),
        ] {
            assert_eq!(up_mpi_exit(status), PlayerExit { code, signal });
        }
        let upload = b"MPI upload=1 time=200 hash=300\n";
        for end in 0..upload.len() {
            assert!(!movie_frame(&upload[..end]));
        }
        assert!(movie_frame(upload));
        assert!(movie_frame(
            b"garbage\nMPI upload=12 time=200 hash=300\nnext"
        ));
        for bad in [
            b"MPI wave_frame=42\n".as_slice(),
            b"MPI upload=0 time=200 hash=300\n",
            b"MPI upload=1 time=200 hash=0\n",
            b"MPI upload=1 time=200 hash=300 extra\n",
            b"MPI upload=1 time=200 hash=4294967296\n",
        ] {
            assert!(!movie_frame(bad));
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn audio_meter_retires_only_after_the_original_movie_callback() {
        let upload = "MPI upload=1 time=42 hash=123\n";
        let eos = "MPI eos=1\n";
        let returned = "MPI bus_return=1\n";
        let log = format!("{upload}{eos}{returned}");
        let sample = |s: &mut AudioProgress, data: &str, exited| {
            let pending = &data.as_bytes()[s.offset as usize..];
            s.tick(Some((1, 2, data.len() as u64, pending)), 8192, exited)
        };
        let playing = AudioUpdate {
            playing: 1,
            tested: 0,
            report_error: 0,
        };
        let ended = AudioUpdate {
            playing: 0,
            tested: 1,
            report_error: 0,
        };
        let failed = AudioUpdate {
            playing: 1,
            tested: 0,
            report_error: 1,
        };
        for split in 0..log.len() {
            let mut progress = AudioProgress::default();
            assert_eq!(sample(&mut progress, &log[..split], false), playing);
            assert_eq!(sample(&mut progress, &log, false), ended);
        }
        for bad in [
            format!("{eos}{returned}"),
            format!("{upload}{returned}{eos}"),
            format!("{upload}{eos}{eos}{returned}"),
            format!("{log}{returned}"),
            format!("{log}MPI error=1\n"),
            format!("{upload}MPI error=1\n{eos}{returned}"),
            format!("{upload}{eos}MPI bus_return=2\n"),
            format!("MPI upload=0 time=42 hash=123\n{eos}{returned}"),
        ] {
            let mut progress = AudioProgress::default();
            assert_eq!(sample(&mut progress, &bad, false), failed);
            assert_eq!(progress.tick(None, 8192, false), playing);
            assert_eq!(progress.tick(None, 8192, true), ended);
        }
        let mut progress = AudioProgress::default();
        let premature = sample(&mut progress, &format!("{upload}{eos}"), true);
        assert_eq!(
            premature,
            AudioUpdate {
                report_error: 1,
                ..ended
            }
        );
        let mut progress = AudioProgress::default();
        assert_eq!(
            sample(&mut progress, &format!("{log}MPI error="), false),
            playing
        );
        assert_eq!(
            sample(&mut progress, &format!("{log}MPI error=1\n"), false),
            failed
        );
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn audio_meter_rejects_swapped_or_truncated_logs_and_does_not_skip_long_lines() {
        let mut progress = AudioProgress::default();
        let start = b"MPI upload=1 time=42 hash=123\n";
        let end = b"MPI eos=1\nMPI bus_return=1\n";
        let size = (start.len() + end.len()) as u64;
        for next in [
            None,
            Some((1, 2, size - 1, &end[..end.len() - 1])),
            Some((1, 3, size, &end[..])),
            Some((2, 2, size, &end[..])),
        ] {
            let mut progress = AudioProgress::default();
            assert_eq!(
                progress
                    .tick(Some((1, 2, size, start)), 8192, false)
                    .playing,
                1
            );
            assert_eq!(progress.tick(next, 8192, false).report_error, 1);
            assert_eq!(
                progress.tick(Some((1, 2, size, end)), 8192, false).playing,
                1
            );
        }
        assert_eq!(
            progress
                .tick(Some((1, 2, 9, b"12345678")), 8, false)
                .report_error,
            1
        );
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn live_player_reports_only_complete_records_and_no_synthetic_exit() {
        let unknown = player_snapshot(b"", false);
        assert_eq!((unknown.decoder, unknown.audio, unknown.sink), (-1, -1, -1));
        let partial = b"MPI wave_frame=0\nMPI wave_frame=+2\nMPI audio=2\nMPI watch=1 extra\n\
            MPI upload=1 time=2 hash=3 private\nMPI state=5 result=1\nMPI state=3 result=4\n\
            MPI state=3 result=1\r\nMPI error=1";
        assert_eq!(player_snapshot(partial, false), unknown);
        let wave = player_snapshot(
            b"MPI watch=1\nMPI wave_frame=25\nMPI decoder=1\nMPI audio=0\nMPI sink=1\n\
                MPI upload=0 time=42 hash=123\n",
            false,
        );
        assert_eq!((wave.watch, wave.wave, wave.movie), (1, 1, 0));
        assert_eq!((wave.decoder, wave.audio, wave.sink), (1, 0, 1));
        let movie = player_snapshot(
            b"MPI eos=1\nMPI state=3 result=2\nMPI upload=1 time=42 hash=123\n\
                MPI state=4 result=0\nMPI error=1\nMPI bus_return=2\nMPI state=1 result=1",
            true,
        );
        assert_eq!((movie.capped, movie.eos, movie.movie), (1, 0, 1));
        assert_eq!((movie.state, movie.result), (4, 0));
        assert_eq!((movie.error, movie.returned), (1, 2));
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn only_retail_video_end_and_the_same_session_owners_allow_cell_wait() {
        let list = "unrelated stop/waiting\n\
                    xsession/mprogressindicator start/running, process 31\n\
                    xsession/ui-startup/start-celluid start/running\n\
                    xsession/celluid start/running, process 33\n\
                    xsession/fifo-to-initctl start/running, process 32\n";
        let log =
            "MPI upload=101 time=98 hash=64\nMPI eos=1\nMPI state=1 result=1\nMPI bus_return=1\n";
        let mut rows = Snapshot::default();
        for (slot, inner) in [(PLAYER as usize, 31), (FIFO, 32), (CELL, 33)] {
            rows.owners[slot] = Owner {
                inner,
                outer: inner + 10,
            };
        }
        let check = |list: &str, log: &str| {
            cell_wait(
                &rows,
                list.as_bytes(),
                player_snapshot(log.as_bytes(), false),
            )
        };
        assert_eq!(check(list, log), Ok(()));
        let launch = |state: &str| {
            list.replace(
                "start-celluid start/running",
                &format!("start-celluid {state}"),
            )
        };
        let post = launch("start/post-start, (post-start) process 39");
        assert_eq!(check(&post, log), Err(c"post-start"));
        assert_eq!(check(&post.replace("31", "41"), log), Err(c"player"));
        for state in [
            "stop/waiting",
            "start/post-start",
            "start/post-start, (post-start) process 1",
            "start/post-start, (post-start) process 31",
            "start/post-start, (post-start) process 039",
            "start/post-start, (post-start) process 39 extra",
        ] {
            assert_eq!(check(&launch(state), log), Err(c"launcher"));
        }
        for end in 0..list.len() {
            assert!(check(&list[..end], log).is_err());
        }
        for (needle, replacement) in [
            ("31", "41"),
            ("32", "42"),
            ("33", "43"),
            ("start-celluid ", "start-celluid2 "),
            (
                "start-celluid start/running",
                "start-celluid start/post-start",
            ),
            ("start-celluid start/running", "start-celluid stop/waiting"),
            (
                "start-celluid start/running",
                "start-celluid start/running, process 33",
            ),
            ("unrelated", "xsession/ui-startup/start-celluid"),
            ("unrelated", "xsession/mprogressindicator"),
            ("unrelated", "xsession/celluid"),
            ("unrelated", "xsession/fifo-to-initctl"),
            ("unrelated", "bad\0"),
        ] {
            assert!(check(&list.replace(needle, replacement), log).is_err());
        }
        for bad in [
            log.replace("eos=1", "error=1"),
            log.replace("upload=101", "upload=0"),
            log.replace("return=1", "return=2"),
            format!("{log}MPI error=1\n"),
        ] {
            assert_eq!(check(list, &bad), Err(c"playback"));
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn early_cell_probe_rechecks_only_one_confirmed_post_start() {
        let mut rows = Snapshot::default();
        let played = || PlayerSnapshot {
            movie: 1,
            eos: 1,
            returned: 1,
            ..Default::default()
        };
        let mut probe = CellProbe::default();
        assert_eq!(
            probe.sample(&rows, true, || unreachable!(), |_| unreachable!()),
            None
        );
        rows.owners[INIT] = Owner {
            inner: 1,
            outer: 71,
        };
        for i in (0..=HOME as usize).chain([FIFO, DEVLOCK, PLAYER as usize, CELL]) {
            rows.owners[i] = Owner {
                inner: 10 + i as i32,
                outer: 100 + i as i32,
            };
        }
        assert_eq!(
            probe.sample(&rows, true, PlayerSnapshot::default, |_| unreachable!()),
            None
        );
        assert_eq!(
            probe.sample(&rows, true, played, |_| Err(c"post-start")),
            None
        );
        for _ in 0..3 {
            assert_eq!(
                probe.sample(&rows, true, || unreachable!(), |_| unreachable!()),
                None
            );
        }
        assert_eq!(probe.sample(&rows, true, played, |_| Ok(())), Some(Ok(())));
        assert_eq!(
            probe.sample(&rows, false, || unreachable!(), |_| unreachable!()),
            None
        );
        for result in [Ok(()), Err(c"launcher"), Err(c"list"), Err(c"player")] {
            let mut probe = CellProbe::default();
            assert_eq!(probe.sample(&rows, true, played, |_| result), Some(result));
            assert_eq!(
                probe.sample(&rows, true, || unreachable!(), |_| unreachable!()),
                None
            );
        }
        let mut repeated = CellProbe::default();
        assert_eq!(
            repeated.sample(&rows, true, played, |_| Err(c"post-start")),
            None
        );
        assert_eq!(
            repeated.sample(&rows, false, played, |_| Err(c"post-start")),
            Some(Err(c"post-start"))
        );
        assert!(repeated.done);
        let mut replaced = CellProbe::default();
        assert_eq!(
            replaced.sample(&rows, true, played, |_| Err(c"post-start")),
            None
        );
        rows.owners[CELL].outer += 1;
        assert_eq!(
            replaced.sample(&rows, true, || unreachable!(), |_| unreachable!()),
            Some(Err(c"changed"))
        );
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn xorg_diagnostics_never_copy_log_content_or_another_exit() {
        assert_eq!(graphics_error(b""), c"unavailable");
        assert_eq!(graphics_error(b"private details"), c"unknown");
        assert_eq!(graphics_error(b"symbol lookup error: /private"), c"symbol");
        assert_eq!(
            graphics_error(b"Daemon: dlopening booster failed: /private"),
            c"booster"
        );
        assert_eq!(
            graphics_error(b"SocketManager: Failed to bind /private"),
            c"socket"
        );
        assert_eq!(
            graphics_error(b"Fatal server error:\nCannot open log file /private"),
            c"log-open"
        );
        assert_eq!(
            graphics_error(b"Failed to load module private\nno screens found"),
            c"module"
        );
        let exits = b"init: xomap main process (72) terminated with status 127\n\
                      init: xomap main process (73) killed by SEGV signal\n\
                      xomap post-stop process (72) terminated with status 2\n\
                      other main process (72) terminated with status 3\n\
                      xomap main process (72) killed by signal 4";
        let xorg_exit = |data: &[u8], pid| main_exit(data, "xomap main", pid);
        assert_eq!(xorg_exit(exits, 72), (127, 0));
        assert_eq!(xorg_exit(exits, 73), (-1, 11));
        assert_eq!(xorg_exit(exits, 7), (-1, 0));
        let errors = b"init: xsession/applauncherd main process (72) killed by BUS signal\n";
        let launcher = "xsession/applauncherd main";
        assert_eq!(main_exit(errors, launcher, 72), (-1, 7));
        assert_eq!(main_exit(errors, launcher, 7), (-1, 0));
        assert_eq!(main_exit(exits, launcher, 72), (-1, 0));
        assert_eq!(
            xorg_exit(b"xomap main process (12) killed by signal 4\n", 12),
            (-1, 4)
        );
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
            assert_eq!(up_client(slot, slot as u8, 15, 0, 0, 0), i32::from(allowed));
            assert_eq!(up_client(slot, slot as u8 + 1, 15, 0, 0, 0), 0);
            assert_eq!(up_client(slot, slot as u8, 1, 0, 0, 0), 0);
            assert_eq!(up_client(slot, slot as u8, 15, 1000, 1000, 0), 0);
        }
        assert!(running(
            b"xsession/mthome",
            b"xsession/mthome start/running, process 7\n",
            None
        ));
        assert!(!running(
            b"xsession/mthome",
            b"xsession/mthome start/spawned, process 7\n",
            None
        ));
    }

    #[test]
    fn require_completed_post_start() {
        let group = b"xsession/group-desktop";
        assert!(running(
            group,
            b"xsession/group-desktop start/running\n",
            None
        ));
        assert!(!running(
            group,
            b"xsession/group-desktop start/post-start, (post-start) process 14\n",
            None
        ));
        assert!(!running(group, b"xsession/dbus start/running\n", None));
        assert!(!running(
            group,
            b"xsession/group-desktop stop/waiting\n",
            None
        ));
        for bus in ["dbus", "xsession/dbus"] {
            let check = |state| {
                running(
                    bus.as_bytes(),
                    format!("{bus} {state}\n").as_bytes(),
                    Some(9),
                )
            };
            assert!(check("start/running, process 9"));
            assert!(!check("start/running, process 8"));
            assert!(!check("start/running"));
            assert!(!check("start/post-start, process 9"));
            assert!(!check("start/spawned, process 9"));
        }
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

    #[cfg(pr13_overlay)]
    #[test]
    fn session_reports_the_first_missing_owner_independently_of_feedback() {
        let count = PLAYER as usize;
        let mut s = Snapshot::default();
        assert!(s.insert(INIT, 34, 34, INIT_STATUS));
        for i in 0..=count {
            if !(cfg!(pr13_setup) && i == FEED) {
                s.owners[i] = Owner {
                    outer: 100 + i as i32,
                    inner: 10 + i as i32,
                };
            }
        }
        assert!(s.matches(count, true));
        let imm = core::mem::take(&mut s.owners[*FEEDBACK.start() as usize]);
        let clipboard = core::mem::take(&mut s.owners[CLIPBOARD]);
        assert!(!s.matches(count, true));
        assert_eq!(s.session_issue(true, count).slot, CLIPBOARD);
        s.owners[CLIPBOARD] = clipboard;
        assert!(!s.matches(count, true));
        assert_eq!(
            s.session_issue(true, count).slot,
            *FEEDBACK.start() as usize
        );
        s.owners[*FEEDBACK.start() as usize] = imm;
        s.owners[count] = Owner::default();
        assert!(s.matches(count, true));
        s.owners[NETWORKS + 1] = Owner {
            outer: 200,
            inner: 78,
        };
        assert!(!s.matches(count, true));
        assert_eq!(s.session_issue(true, count).slot, NETWORKS + 1);
        s.issue = DeviceIssue::new(2, c"bus-child-parent");
        assert_eq!(s.session_issue(false, count).slot, 2);
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn parallel_groups_allow_only_ordered_owners_that_survive_until_final() {
        let count = PLAYER as usize;
        let mut end = Snapshot::default();
        assert!(end.insert(INIT, 34, 34, INIT_STATUS));
        for i in (0..count).chain(NETWORKS..INIT) {
            end.owners[i] = Owner {
                outer: 100 + i as i32,
                inner: 10 + i as i32,
            };
        }
        assert!(end.ready(count));
        #[cfg(daily)]
        {
            // WLAN is gated by its driver, independently of group-networks.
            let mut live = Snapshot {
                owners: end.owners,
                ..Snapshot::default()
            };
            live.owners[NETWORKS + 2] = Owner::default();
            assert!(live.matches(count, true) && end.keeps_session(&live));
            assert!(!live.ready(count));
            live.owners[NETWORKS + 2] = end.owners[NETWORKS + 2];
            live.owners[NETWORKS + 2].outer += 1;
            assert!(!end.keeps_session(&live));
        }
        for mask in 0..8 {
            let mut live = Snapshot {
                owners: end.owners,
                ..Snapshot::default()
            };
            for (bit, slot) in [NETWORKS, NETWORKS + 1, FEED].into_iter().enumerate() {
                if mask & (1 << bit) == 0 {
                    live.owners[slot] = Owner::default();
                }
            }
            let legal = matches!(mask, 0 | 1 | 3 | 7);
            assert_eq!(live.matches(count, true), legal, "{mask}");
            assert_eq!(live.rebind_ready(count), legal, "{mask}");
            assert_eq!(
                live.ready(count) && live.owners[NETWORKS].inner > 1,
                mask == 7
            );
            if !legal {
                continue;
            }
            assert!(end.keeps_session(&live));
            for slot in [INIT, CELL, count - 1, NETWORKS, NETWORKS + 1, FEED] {
                let old = live.owners[slot];
                if old != Owner::default() {
                    live.owners[slot].outer += 1;
                    assert!(!end.keeps_session(&live));
                    live.owners[slot] = old;
                    live.owners[slot].inner += 1;
                    assert!(!end.keeps_session(&live));
                    live.owners[slot] = old;
                }
            }
            live.owners[count] = Owner {
                outer: 300,
                inner: 200,
            };
            assert!(live.matches(count, true));
            assert!(!live.rebind_ready(count));
            live.owners[count - 1] = Owner::default();
            assert!(!live.matches(count, true));
            assert_eq!(live.session_issue(true, count).slot, count - 1);
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn home_diagnosis_preserves_peer_and_all_required_process_checks() {
        let check = |issue: DeviceIssue, slot, reason: &core::ffi::CStr| {
            assert_eq!(issue.slot, slot);
            // SAFETY: the synthetic snapshots use only static check labels.
            assert_eq!(unsafe { core::ffi::CStr::from_ptr(issue.reason) }, reason);
        };
        let home = HOME as usize;
        let mut s = Snapshot::default();
        assert!(s.insert(INIT, 34, 34, INIT_STATUS));
        for i in 0..SERVICES {
            s.owners[i] = Owner {
                outer: 100 + i as i32,
                inner: 10 + i as i32,
            };
        }
        // Later services may already be active at this handoff.
        assert!(s.playing(29));
        check(s.home_issue(true, 29), home, c"group-state");
        assert!(!s.playing(28));
        check(s.home_issue(true, 28), home, c"peer-pid");
        for i in (0..=home).chain([INIT, FIFO, DEVLOCK, PLAYER as usize]) {
            let saved = core::mem::take(&mut s.owners[i]);
            assert!(!s.playing(29));
            check(s.home_issue(true, 29), i, c"no-exe-match");
            s.owners[i] = saved;
        }
        // A scan may reject an unrelated client before ever reaching Home.
        s.owners[home] = Owner::default();
        assert!(!s.insert(CLIPBOARD, 88, 99, GCONF));
        check(s.home_issue(false, 29), CLIPBOARD, c"parent");
        assert!(!s.insert(CLIPBOARD, 88, 34, GCONF));
        check(s.home_issue(false, 29), CLIPBOARD, c"duplicate");
        s.issue = DeviceIssue::new(FIFO, c"guest-root");
        check(s.home_issue(false, 29), FIFO, c"guest-root");
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn devices_diagnosis_never_treats_an_aborted_scan_as_missing_jobs() {
        let check = |s: &Snapshot, ok, mix, slot, reason: &core::ffi::CStr| {
            let issue = s.device_issue(ok, mix);
            assert_eq!(issue.slot, slot);
            // SAFETY: these tests exercise only the static labels in DeviceIssue::new.
            assert_eq!(unsafe { core::ffi::CStr::from_ptr(issue.reason) }, reason);
        };
        let mut s = Snapshot::default();
        assert!(!s.insert(CSD, 88, 99, GCONF));
        check(&s, false, 0, CSD, c"parent");
        assert!(!s.insert(CSD, 89, 34, GCONF));
        check(&s, false, 0, CSD, c"pid");
        let mut s = Snapshot::default();
        assert!(s.insert(INIT, 34, 34, INIT_STATUS));
        for i in 0..=SSC {
            s.owners[i] = Owner {
                outer: 100 + i as i32,
                inner: 10 + i as i32,
            };
        }
        let mix = s.owners[PULSE].inner;
        let csd = core::mem::take(&mut s.owners[CSD]);
        assert!(!s.ready(SSC + 1));
        check(&s, true, mix, CSD, c"no-exe-match");
        s.owners[CSD] = csd;
        assert!(s.ready(SSC + 1));
        check(&s, true, 0, PULSE, c"audio-owner");
        assert!(!s.insert(SSC, 88, 34, GCONF));
        check(&s, false, mix, SSC, c"duplicate");
        s.owners[SSC + 1] = Owner {
            outer: 90,
            inner: 8,
        };
        assert!(!s.ready(SSC + 1));
        check(&s, true, mix, SSC + 1, c"unexpected");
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
        assert_eq!(s.rebind_ready(count), !cfg!(any(pr13_fresh, pr13_overlay)));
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
    fn session_observes_the_original_queue_without_restarting_or_skipping_polls() {
        assert_eq!(session_polls(0), 320);
        assert_eq!(session_polls(49), 320);
        assert_eq!(session_polls(50), 321);
        assert_eq!(session_polls(3999), 399);
        assert_eq!(session_polls(4000), 400);
        for (extra, ready_at, expected) in [
            (0, 320, true),
            (0, 321, false),
            (4000, 1, true),
            (4000, 400, true),
            (4000, 401, false),
        ] {
            let mut scans = 0;
            let mut waits = 0;
            let ready = sample(
                session_polls(extra),
                |_| {
                    scans += 1;
                    scans == ready_at
                },
                |_| true,
                || waits += 1,
            );
            assert_eq!(ready.is_some(), expected);
            assert_eq!(scans, ready_at.min(session_polls(extra)));
            assert_eq!(waits, scans - u32::from(expected));
        }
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

    #[cfg(all(daily, pr13_overlay))]
    #[test]
    fn csd_post_stop_reports_only_fixed_exit_fields() {
        assert_eq!(csd_exit(b"ok   \n"), Some((0, 0)));
        assert_eq!(csd_exit(b"failed main 125 \n"), Some((125, 0)));
        assert_eq!(csd_exit(b"failed main  SEGV\n"), Some((-1, 11)));
        assert_eq!(csd_exit(b"failed main  6\n"), Some((-1, 6)));
        for invalid in [
            "failed main 256 \n",
            "failed main  BUS",
            "failed main 1 TERM\n",
            "failed main  other\n",
            "failed post-start 1 \n",
            "ok   \nfailed main  KILL\n",
        ] {
            assert_eq!(csd_exit(invalid.as_bytes()), None);
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn session_exit_targets_the_first_csd_owner() {
        let data = b"init: csd main process (73) terminated with status 0\n\
                     csd post-start process (73) terminated with status 1\n\
                     csd main process (74) killed by SEGV signal\n";
        assert_eq!(main_exit(data, "csd main", 73), (0, 0));
        assert_eq!(main_exit(data, "csd main", 75), (-1, 0));
        assert_eq!(main_exit(data, "csd main", 74), (-1, 11));
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn desktop_stop_keeps_x_until_the_retail_group_requests_it() {
        let mut live = Snapshot::default();
        assert_eq!(live.stop_target(), c"xomap");
        live.owners[HOME as usize].inner = 123;
        assert_eq!(live.stop_target(), c"xsession");
        let rows = [
            "xsession goal changed from start to stop",
            "xsession state changed from post-stop to waiting",
            "Handling core_shutdown event",
            "group-x goal changed from start to stop",
            "xomap goal changed from start to stop",
            "xomap state changed from post-stop to waiting",
        ];
        let check = |events: &[&str]| {
            let raw = events
                .iter()
                .map(|s| format!("73.123 {s}\n"))
                .collect::<String>();
            shutdown_order(raw.as_bytes(), raw.len() as i64, 73000)
        };
        let bus = [
            "xsession/dbus goal changed from start to stop",
            "xsession/dbus state changed from killed to post-stop",
            "xsession/dbus state changed from post-stop to waiting",
        ];
        for (i, state) in [c"pending", c"stopping", c"post-stop", c"waiting"]
            .into_iter()
            .enumerate()
        {
            let events = [&rows[..2], &bus[..i], &rows[2..4], &bus[i..], &rows[4..]].concat();
            assert_eq!(check(&events), (c"complete", state));
        }
        for i in 0..rows.len() {
            let mut events = rows.to_vec();
            events.remove(i);
            assert_ne!(check(&events).0, c"complete");
            let mut events = rows.to_vec();
            events.insert(i, rows[i]);
            assert_ne!(check(&events).0, c"complete");
            let mut events = rows;
            events.swap(i, (i + 1) % rows.len());
            assert_ne!(check(&events).0, c"complete");
        }
        assert_eq!(check(&rows[1..]).0, c"missing");
        assert_eq!(check(&rows[..4]).0, c"group-x");
        assert_eq!(shutdown_order(b"1.000 item\n", 11, 1001).0, c"clock");
        assert_eq!(shutdown_order(b"1.000 item\n", 12, 1000).0, c"truncated");
        assert_eq!(shutdown_order(b"", -1, 1000).0, c"truncated");
        assert_eq!(shutdown_order(b"item\n", 5, 1000).0, c"format");
        assert_eq!(shutdown_order(b"1.000 item", 10, 1000).0, c"truncated");
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn desktop_shutdown_reads_only_complete_retail_records_in_the_stop_window() {
        let log = b"72.999999999 xsession/dbus post-stop process (9) terminated with status 1\n\
                    73.003 xsession/dbus post-stop process (10) terminated with status 126\n\
                    73.1000000 Handling core_shutdown event\n\
                    73.12000000 csd pre-stop process (11) exited normally\n\
                    73.12345678 csd main process (12) killed by TERM signal\n\
                    73.12345679 csd post-stop process (13) terminated with status 2\n\
                    73.12345680 csd post-stop process (14) terminated with status 25";
        let (window, marker, matched) = shutdown_window(log, 73000);
        assert!(marker);
        assert_eq!(matched, 4);
        assert_eq!(
            service_tail(window, c"shutdown").collect::<Vec<_>>(),
            [
                (c"csd", c"post-stop", 2, 0),
                (c"xsession/dbus", c"post-stop", 126, 0)
            ]
        );
        assert_eq!(shutdown_window(log, 73002).1, false);
        assert_eq!(shutdown_window(log, 73013), (&b""[..], false, 0));
        let partial = b"csd main process (9) killed by KILL signal\n<2>init: csd post-stop process (9) terminated with status 1\n";
        assert_eq!(
            service_tail(complete_tail(partial, partial.len()), c"shutdown").collect::<Vec<_>>(),
            [(c"csd", c"post-stop", 1, 0)]
        );
        for stamp in ["2", "222.11", "1.0000000000", "1.123other", "2.+123"] {
            let row = format!("{stamp} Handling core_shutdown event\n");
            assert!(event_text(row.as_bytes()).is_none());
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn desktop_shutdown_preserves_stop_and_spawn_failures_before_noisy_exits() {
        let mut log = String::from(
            "2.003 xsession/dbus post-stop process (42) killed by PIPE signal\n\
                                   2.004 Failed to spawn csd pre-stop process: private details\n\
                                   2.005 group-dbus respawning too fast, stopped\n\
                                   2.006 csd pre-start process (23) killed by signal 11\n",
        );
        log.push_str(&"2.006 csd main process (9) terminated with status 1\n".repeat(8));
        let issues = service_tail(log.as_bytes(), c"shutdown").collect::<Vec<_>>();
        assert_eq!(issues.len(), 6);
        assert_eq!(
            &issues[..4],
            &[
                (c"csd", c"pre-start", -1, 11),
                (c"group-dbus", c"respawn", -1, 0),
                (c"csd", c"spawn-pre-stop", -1, 0),
                (c"xsession/dbus", c"post-stop", -1, 13)
            ]
        );
        for row in [
            "5.123 private respawning too fast, stopped\n",
            "5.123 csd respawning too fast, stopped extra\n",
            "5.123 Failed to spawn csd private process: private\n",
            "5.123 Failed to spawn other main process: private\n",
        ] {
            assert!(service_exit(row.as_bytes(), c"shutdown").is_none());
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn service_tail_reports_only_known_jobs_and_phases() {
        let shutdown_exit = |line: &[u8]| service_exit(line, c"shutdown");
        assert_eq!(
            shutdown_exit(
                b"init: xsession/dbus post-stop process (86) terminated with status 126\n"
            ),
            Some((c"xsession/dbus", c"post-stop", 126, 0))
        );
        assert_eq!(
            shutdown_exit(b"csd main process (73) killed by SEGV signal\n"),
            Some((c"csd", c"main", -1, 11))
        );
        for row in [
            "csd main process (73) killed by TERM signal\n",
            "csd main process (3) terminated with status 0\n",
            "csd main process (3) terminated with status 1",
            "csd main process (3) terminated with status 2 other\n",
            "unknown main process (23) killed by signal 11\n",
            "xsession/applifed pre-start process (23) killed by signal 11\n",
        ] {
            assert!(shutdown_exit(row.as_bytes()).is_none());
        }
        for (row, phase, status, signal) in [
            (
                "csd main process (73) killed by TERM signal\n",
                c"main",
                -1,
                15,
            ),
            (
                "csd main process (3) terminated with status 0\n",
                c"main",
                0,
                0,
            ),
            (
                "csd pre-start process (23) killed by signal 11\n",
                c"pre-start",
                -1,
                11,
            ),
            (
                "csd post-start process (23) terminated with status 3\n",
                c"post-start",
                3,
                0,
            ),
        ] {
            assert_eq!(
                service_exit(row.as_bytes(), c"session"),
                Some((c"csd", phase, status, signal))
            );
        }
        for row in [
            "unknown main process (23) killed by signal 11\n",
            "csd other process (23) killed by signal 11\n",
            "csd main process (3) terminated with status 1",
            "csd main process (3) terminated with status 2 other\n",
            "csd main process (3) terminated with status 256\n",
        ] {
            assert!(service_exit(row.as_bytes(), c"session").is_none());
        }
    }

    #[cfg(pr13_overlay)]
    #[test]
    fn final_tail_distinguishes_exits_before_the_stop_request() {
        for job in [c"xsession/applauncherd", c"xsession/applifed"] {
            for (outcome, status, signal) in [
                ("exited normally", 0, 0),
                ("terminated with status 125", 125, 0),
                ("killed by USR1 signal", -1, 10),
                ("killed by TERM signal", -1, 15),
            ] {
                let row = format!(
                    "<4>init: {} main process (9) {outcome}\n",
                    job.to_str().unwrap()
                );
                assert_eq!(
                    service_exit(row.as_bytes(), c"final"),
                    Some((job, c"main", status, signal))
                );
                if status == 0 || signal == 15 {
                    assert!(service_exit(row.as_bytes(), c"shutdown").is_none());
                }
            }
        }
        for row in [
            "<8>init: xsession/applauncherd main process (9) killed by USR1 signal\n",
            "<2>unknown: xsession/applifed main process (10) terminated with status 125\n",
            "<2>init: xsession/private main process (10) terminated with status 125\n",
            "xsession/applifed post-start process (10) exited normally\n",
            "xsession/applauncherd main process (9) killed by PRIVATE signal\n",
            "xsession/applifed main process (10) terminated with status 125",
        ] {
            assert!(service_exit(row.as_bytes(), c"final").is_none());
        }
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
        assert_eq!(s.matches(count, true), cfg!(pr13_overlay));
        assert!(!s.ready(count));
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
