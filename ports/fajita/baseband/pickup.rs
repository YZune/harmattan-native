// SPDX-License-Identifier: GPL-2.0-or-later
//! One reply for one currently ringing call, on the paired USB stream.
//! Ask the stock UI first. A separate acoustic test request permits a direct
//! modem answer only after the handler exits and the same offer is reconfirmed.
use crate::{Io, Result};
use core::ffi::c_char;

unsafe extern "C" {
    fn getrandom(buf: *mut u8, len: usize, flags: u32) -> isize;
    fn open(path: *const c_char, flags: i32, ...) -> i32;
    fn read(fd: i32, buf: *mut u8, n: usize) -> isize;
    fn __errno_location() -> *mut i32;
    fn close(fd: i32) -> i32;
}
pub struct Pickup {
    token: [u8; 8],
    reply: [u8; 9],
    filled: usize,
    fd: i32,
    pub acoustic: bool,
    pub repeat: bool,
    pub fallback: bool,
    pub invoked: bool,
    pub exited: bool,
    pub direct: bool,
    pub deferred: bool,
}
impl Pickup {
    pub const fn new() -> Self {
        Self {
            token: [0; 8],
            reply: [0; 9],
            filled: 0,
            fd: -1,
            acoustic: false,
            repeat: false,
            fallback: false,
            invoked: false,
            exited: false,
            direct: false,
            deferred: false,
        }
    }
    pub fn offer(&mut self, io: &mut impl Io) -> Result<()> {
        // USB is already raw. The pack transfer has completed, with no other
        // reader in this image. Never reuse a prompt issued before this call.
        if unsafe { getrandom(self.token.as_mut_ptr(), 8, 0) } != 8 {
            return Err("offer-token");
        }
        self.fd = unsafe { open(c"/dev/ttyGS0".as_ptr(), 0x80000 | 0x800 | 0x100) };
        if self.fd < 0 {
            return Err("offer-usb");
        }
        // A remote-only operator may defer presentation while waiting for
        // confirmation. This byte cannot answer a call, even on replay.
        let mut mode = 0;
        self.deferred = unsafe { read(self.fd, &mut mode, 1) } == 1 && mode == b'W';
        if self.deferred {
            io.report(format_args!("PHONE stage=deferred\n"))?;
        }
        io.report(format_args!(
            "PHONE offer={:016x}\n",
            u64::from_be_bytes(self.token)
        ))
    }
    pub fn requested(&mut self) -> Result<bool> {
        if self.fd < 0 {
            return Ok(false);
        }
        let tail = &mut self.reply[self.filled..];
        let n = unsafe { read(self.fd, tail.as_mut_ptr(), tail.len()) };
        if n < 0 && unsafe { *__errno_location() } == 11 {
            return Ok(false);
        }
        if n <= 0 {
            return Err("offer-read");
        }
        self.filled += n as usize;
        if self.filled < self.reply.len() {
            return Ok(false);
        }
        self.close();
        if self.reply[1..] != self.token {
            return Ok(false);
        }
        self.fallback = self.deferred && self.reply[0] == b'F';
        self.repeat = self.reply[0] == b'R';
        self.acoustic = self.fallback || self.repeat || self.reply[0] == b'P';
        Ok(self.acoustic || self.reply[0] == b'A')
    }
    pub fn close(&mut self) {
        if self.fd >= 0 {
            unsafe {
                close(self.fd);
            }
            self.fd = -1;
        }
    }
}
