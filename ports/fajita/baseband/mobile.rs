// SPDX-License-Identifier: GPL-2.0-or-later
//! Sole privileged end of the PR1.3 CSD bridge. No paths, APNs or QMI
//! parameters are accepted from the ARM process. One call per RAM session.
#[cfg(mobile)]
use crate::Io;
use crate::Result;
use core::{ffi::c_char, ptr::null};
unsafe extern "C" {
    fn socketpair(family: i32, kind: i32, protocol: i32, fds: *mut i32) -> i32;
    fn fork() -> i32;
    #[cfg(all(daily, pr13_overlay))]
    fn chroot(path: *const c_char) -> i32;
    #[cfg(all(daily, pr13_overlay))]
    fn chdir(path: *const c_char) -> i32;
    #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
    fn waitpid(pid: i32, status: *mut i32, options: i32) -> i32;
    #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
    fn sched_getaffinity(pid: i32, size: usize, mask: *mut u64) -> i32;
    #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
    fn sched_setaffinity(pid: i32, size: usize, mask: *const u64) -> i32;
    fn dup2(old: i32, new: i32) -> i32;
    fn close(fd: i32) -> i32;
    #[cfg(all(mobile, not(daily)))]
    fn unlink(path: *const c_char) -> i32;
    fn open(path: *const c_char, flags: i32, ...) -> i32;
    fn setgroups(n: usize, groups: *const u32) -> i32;
    fn setgid(id: u32) -> i32;
    fn setuid(id: u32) -> i32;
    fn execve(path: *const c_char, args: *const *const c_char, env: *const *const c_char) -> i32;
    fn _exit(status: i32) -> !;
    fn recv(fd: i32, buf: *mut u8, n: usize, flags: i32) -> isize;
    fn send(fd: i32, buf: *const u8, n: usize, flags: i32) -> isize;
    fn __errno_location() -> *mut i32;
}
pub struct Client {
    fd: i32,
    voice: bool,
    #[cfg(all(phone, not(all(daily, pr13_overlay))))]
    launched: bool,
    #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
    ui_pid: i32,
    #[cfg(mobile)]
    pub requested: bool,
    #[cfg(mobile)]
    pub release: bool,
}
impl Client {
    pub const fn new() -> Self {
        Self {
            fd: -1,
            voice: cfg!(phone) && !cfg!(daily),
            #[cfg(all(phone, not(all(daily, pr13_overlay))))]
            launched: false,
            #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
            ui_pid: 0,
            #[cfg(mobile)]
            requested: false,
            #[cfg(mobile)]
            release: false,
        }
    }
    #[cfg(daily)]
    pub const fn call_client() -> Self {
        Self {
            voice: true,
            ..Self::new()
        }
    }
    fn spawn_app(source: i32, _ui: bool, voice: bool) -> i32 {
        #[cfg(all(daily, pr13_overlay))]
        let ui = false;
        #[cfg(not(all(daily, pr13_overlay)))]
        let ui = _ui;
        // On non-overlay stages the stock UI is the sole member of the
        // isolated call group. On daily OverlayFS applauncherd owns CallUi.
        // No shell, caller-selected executable, environment, or arguments.
        unsafe {
            let pid = fork();
            if pid == 0 {
                // Hardware shares Upstart's PID namespace but keeps the board
                // mounts. Only its ARM client enters PID 1's mounted guest.
                #[cfg(all(daily, pr13_overlay))]
                if chroot(c"/proc/1/root".as_ptr()) != 0 || chdir(c"/".as_ptr()) != 0 {
                    _exit(93);
                }
                let sink = open(c"/dev/null".as_ptr(), 2);
                if dup2(if ui { sink } else { source }, 0) < 0
                    || dup2(sink, 1) < 0
                    || dup2(sink, 2) < 0
                    || setgroups(0, null()) != 0
                    || setgid(if ui { 6086 } else { 1000 }) != 0
                    || setuid(1000) != 0
                {
                    _exit(90)
                }
                // Match Phone's single-core ARM execution for the incoming
                // call widget. This happens before Qt starts any workers.
                #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
                if ui {
                    let mut allowed = 0u64;
                    if sched_getaffinity(0, 8, &mut allowed) != 0 || allowed == 0 {
                        _exit(92);
                    }
                    let one = 1u64 << allowed.trailing_zeros();
                    if sched_setaffinity(0, 8, &one) != 0 {
                        _exit(92);
                    }
                }
                #[cfg(not(all(daily, pr13_overlay)))]
                let exe = if ui {
                    c"/usr/bin/call-ui"
                } else if voice {
                    c"/bin/telephony"
                } else {
                    c"/bin/mobile"
                }
                .as_ptr();
                #[cfg(all(daily, pr13_overlay))]
                let exe = if voice {
                    c"/bin/telephony"
                } else {
                    c"/bin/mobile"
                }
                .as_ptr();
                let argv = [
                    exe,
                    if ui {
                        c"-prestart".as_ptr()
                    } else {
                        c"service".as_ptr()
                    },
                    if ui && cfg!(inbound) {
                        c"-local-theme".as_ptr()
                    } else {
                        null()
                    },
                    null(),
                ];
                let env = [
                    c"HOME=/home/user".as_ptr(),
                    c"USER=user".as_ptr(),
                    c"PATH=/usr/bin:/bin:/usr/sbin".as_ptr(),
                    c"DISPLAY=:0".as_ptr(),
                    c"LD_LIBRARY_PATH=/usr/lib/fajita-app-gl".as_ptr(),
                    c"LANG=en_US.UTF-8".as_ptr(),
                    c"QT_GRAPHICSSYSTEM=raster".as_ptr(),
                    c"XDG_CACHE_HOME=/home/user/.cache".as_ptr(),
                    c"XDG_DATA_HOME=/home/user/.local/share".as_ptr(),
                    c"XDG_CONFIG_HOME=/home/user/.config".as_ptr(),
                    c"XDG_DATA_DIRS=/usr/share".as_ptr(),
                    c"QT_PLUGIN_PATH=/usr/lib/qt4/plugins".as_ptr(),
                    c"DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus".as_ptr(),
                    c"DBUS_SYSTEM_BUS_ADDRESS=unix:path=/var/run/dbus/system_bus_socket".as_ptr(),
                    #[cfg(not(all(daily, pr13_overlay)))]
                    if ui && cfg!(inbound) {
                        c"PULSE_SERVER=unix:/run/pulse/native".as_ptr()
                    } else {
                        null()
                    },
                    #[cfg(not(all(daily, pr13_overlay)))]
                    c"M_USE_SOFTWARE_RENDERING=1".as_ptr(),
                    #[cfg(not(all(daily, pr13_overlay)))]
                    c"LD_PRELOAD=/usr/lib/libfajita-call-pixmap.so".as_ptr(),
                    null(),
                ];
                execve(exe, argv.as_ptr(), env.as_ptr());
                _exit(91)
            }
            pid
        }
    }
    #[cfg(all(phone, not(all(daily, pr13_overlay))))]
    pub fn start_ui(&mut self) -> Result<()> {
        if self.launched {
            return Err("duplicate-ui");
        }
        self.launched = true;
        let pid = Self::spawn_app(-1, true, true);
        if pid <= 1 {
            return Err("ui-launch");
        }
        #[cfg(inbound)]
        {
            self.ui_pid = pid;
        }
        self.notify(&pid.to_le_bytes())
    }

    #[cfg(all(inbound, not(all(daily, pr13_overlay))))]
    pub fn ui_exit(&mut self) -> Option<&'static str> {
        let mut status = 0;
        if self.ui_pid < 2 || unsafe { waitpid(self.ui_pid, &mut status, 1) } != self.ui_pid {
            return None;
        }
        self.ui_pid = 0;
        Some(match status & 127 {
            0 => match status >> 8 {
                0 => "normal",
                1 => "error",
                2 => "theme",
                127 => "loader",
                _ => "other",
            },
            4 => "illegal",
            6 => "abort",
            7 => "bus",
            9 => "killed",
            11 => "segv",
            15 => "term",
            _ => "signal",
        })
    }
    pub fn start(&mut self) -> Result<()> {
        let mut pair = [-1; 2];
        // SAFETY: two writable descriptors. Only stdin survives exec as
        // the private control channel. All strings are static and terminated.
        unsafe {
            if socketpair(1, 0x80005, 0, pair.as_mut_ptr()) != 0 {
                return Err("mobile-socket");
            }
            #[cfg(all(mobile, not(daily)))]
            if !self.voice {
                let permit = open(c"/run/mobile-online".as_ptr(), 0x800c1, 0o600u32);
                if permit < 0 {
                    close(pair[0]);
                    close(pair[1]);
                    return Err("mobile-permit");
                }
                close(permit);
            }
            let pid = Self::spawn_app(pair[1], false, self.voice);
            close(pair[1]);
            if pid < 0 {
                close(pair[0]);
                #[cfg(all(mobile, not(daily)))]
                if !self.voice {
                    unlink(c"/run/mobile-online".as_ptr());
                }
                return Err("mobile-fork");
            }
            self.fd = pair[0];
        }
        Ok(())
    }
    pub fn notify(&self, bytes: &[u8]) -> Result<()> {
        if unsafe { send(self.fd, bytes.as_ptr(), bytes.len(), 0x4040) } != bytes.len() as isize {
            return Err("mobile-notify");
        }
        Ok(())
    }
    pub fn close(&mut self) {
        if self.fd >= 0 {
            unsafe {
                #[cfg(all(mobile, not(daily)))]
                if !self.voice {
                    unlink(c"/run/mobile-online".as_ptr());
                }
                close(self.fd);
            }
            self.fd = -1;
        }
    }
    #[cfg(daily)]
    pub fn packet(&self, buf: &mut [u8]) -> Result<usize> {
        // MSG_TRUNC returns the true length of an oversize SEQPACKET.
        match unsafe { recv(self.fd, buf.as_mut_ptr(), buf.len(), 0x60) } {
            n if n > 0 && n as usize <= buf.len() => Ok(n as usize),
            -1 if unsafe { *__errno_location() } == 11 => Ok(0),
            _ => Err("phone-peer"),
        }
    }
    #[cfg(all(phone, not(daily)))]
    pub fn command(&self) -> Result<Option<u8>> {
        let mut buf = [0u8; 2];
        match unsafe { recv(self.fd, buf.as_mut_ptr(), 2, 0x40) } {
            1 => Ok(Some(buf[0])),
            -1 if unsafe { *__errno_location() } == 11 => Ok(None),
            _ => Err("phone-peer"),
        }
    }
    #[cfg(mobile)]
    pub fn read(&mut self, io: &mut impl Io) -> Result<()> {
        for _ in 0..16 {
            let mut b = [0; 2];
            let n = unsafe { recv(self.fd, b.as_mut_ptr(), 2, 0x40) };
            if n < 0 && unsafe { *__errno_location() } == 11 {
                break;
            }
            if n != 1 {
                return Err("mobile-peer");
            }
            if let 200..=205 = b[0] {
                io.report(format_args!("MOBILE bars={}\n", b[0] - 200))?;
                continue;
            }
            let event = match b[0] {
                b'B' => "bus",
                b'P' => "profile",
                b'I' => "icd2",
                b'i' => "dialogs",
                b'E' => "dialog-response",
                b'S' => "sim",
                b'M' => "mce",
                b'Y' => "scan",
                b'Z' => "iap",
                b'O' => "icd-status",
                b'J' => "sim-status",
                b'W' => "registration",
                b'G' => "attached",
                b'R' => "request",
                b'u' if cfg!(daily) => "unavailable",
                b'a' if cfg!(daily) => "available",
                b'N' => "create",
                b'A' => "apn",
                b'V' => "parameter",
                b'K' if !self.requested => {
                    self.requested = true;
                    "dial"
                }
                b'L' => "connected",
                b'C' => "libconic",
                b'U' => "updated",
                b'g' => "properties",
                b'q' => "stop-request",
                b'd' => "libconic-down",
                b'Q' => "browser-open",
                b'H' => "browser-sample",
                b'T' => "settings",
                b'D' if cfg!(daily) && self.release => continue, // loss already requested teardown
                b'D' if self.requested && !self.release => {
                    self.release = true;
                    "disconnect"
                }
                b'F' => "disconnected",
                b'X' => "deleted",
                code => {
                    io.report(format_args!("MOBILE fault={code}\n"))?;
                    continue;
                }
            };
            io.report(format_args!("MOBILE {event}\n"))?;
        }
        Ok(())
    }
}
