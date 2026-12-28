// SPDX-License-Identifier: GPL-2.0-or-later
//! Sole privileged end of the PR1.3 CSD bridge. No paths, APNs or QMI
//! parameters are accepted from the ARM process. One call per RAM session.
use crate::{Io, Result};
use core::{ffi::c_char, ptr::null};
unsafe extern "C" {
    fn socketpair(family: i32, kind: i32, protocol: i32, fds: *mut i32) -> i32;
    fn fork() -> i32;
    fn dup2(old: i32, new: i32) -> i32;
    fn close(fd: i32) -> i32;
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
    pub requested: bool,
    pub release: bool,
}
impl Client {
    pub const fn new() -> Self {
        Self {
            fd: -1,
            requested: false,
            release: false,
        }
    }
    pub fn start(&mut self) -> Result<()> {
        let mut pair = [-1; 2];
        // SAFETY: two writable descriptors. Only stdin survives exec as
        // the private control channel. All strings are static and terminated.
        unsafe {
            if socketpair(1, 0x80005, 0, pair.as_mut_ptr()) != 0 {
                return Err("mobile-socket");
            }
            let permit = open(c"/run/mobile-online".as_ptr(), 0x800c1, 0o600u32);
            if permit < 0 {
                close(pair[0]);
                close(pair[1]);
                return Err("mobile-permit");
            }
            close(permit);
            let pid = fork();
            if pid == 0 {
                let sink = open(c"/dev/null".as_ptr(), 2);
                if dup2(pair[1], 0) < 0
                    || dup2(sink, 1) < 0
                    || dup2(sink, 2) < 0
                    || setgroups(0, null()) != 0
                    || setgid(1000) != 0
                    || setuid(1000) != 0
                {
                    _exit(90)
                }
                let exe = c"/bin/mobile".as_ptr();
                let argv = [exe, c"service".as_ptr(), null()];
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
                    null(),
                ];
                execve(exe, argv.as_ptr(), env.as_ptr());
                _exit(91)
            }
            close(pair[1]);
            if pid < 0 {
                close(pair[0]);
                unlink(c"/run/mobile-online".as_ptr());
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
                unlink(c"/run/mobile-online".as_ptr());
                close(self.fd);
            }
            self.fd = -1;
        }
    }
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
