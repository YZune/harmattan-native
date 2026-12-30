// SPDX-License-Identifier: GPL-2.0-or-later
//! AArch64 Linux/musl ABI. Nonblocking AF_QIPCRTR datagram
//! sockets and the existing hardware event pipe are used here.
use crate::{Address, Channel, Io, Observer, Result};
use core::fmt::{self, Write};

const AF_QIPCRTR: i32 = 42;
const DGRAM_NONBLOCK_CLOEXEC: i32 = 2 | 0x800 | 0x80000;
const EAGAIN: i32 = 11;

#[repr(C)]
struct SockAddr {
    family: u16,
    pad: u16,
    node: u32,
    port: u32,
}
const ADDR_LEN: u32 = size_of::<SockAddr>() as u32;
const _: () = assert!(ADDR_LEN == 12);

impl From<Address> for SockAddr {
    fn from(a: Address) -> Self {
        Self {
            family: AF_QIPCRTR as u16,
            pad: 0,
            node: a.node,
            port: a.port,
        }
    }
}

unsafe extern "C" {
    fn socket(domain: i32, kind: i32, proto: i32) -> i32;
    fn sendto(
        fd: i32,
        buf: *const u8,
        len: usize,
        flags: i32,
        to: *const SockAddr,
        size: u32,
    ) -> isize;
    fn recvfrom(
        fd: i32,
        buf: *mut u8,
        len: usize,
        flags: i32,
        from: *mut SockAddr,
        size: *mut u32,
    ) -> isize;
    fn __errno_location() -> *mut i32;
    fn close(fd: i32) -> i32;
    fn write(fd: i32, buf: *const u8, len: usize) -> isize;
    fn abort() -> !;
}

pub(super) struct Line {
    pub(super) bytes: [u8; 256],
    pub(super) used: usize,
}

impl Write for Line {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        let end = self.used + s.len();
        self.bytes
            .get_mut(self.used..end)
            .ok_or(fmt::Error)?
            .copy_from_slice(s.as_bytes());
        self.used = end;
        Ok(())
    }
}

const CHANNELS: usize = 2
    + cfg!(pr13_upstart) as usize
    + 2 * cfg!(daily) as usize
    + cfg!(mobile) as usize
    + 3 * cfg!(ims) as usize;
struct Sockets([i32; CHANNELS]);

impl Io for Sockets {
    fn send(&mut self, channel: Channel, to: Address, data: &[u8]) -> Result<()> {
        let fd = &mut self.0[channel as usize];
        if *fd < 0 {
            // SAFETY: the file descriptor is owned by this channel until close.
            *fd = unsafe { socket(AF_QIPCRTR, DGRAM_NONBLOCK_CLOEXEC, 0) };
            if *fd < 0 {
                return Err("socket");
            }
        }
        let addr = SockAddr::from(to);
        // SAFETY: both borrowed buffers stay live throughout this call.
        let sent = unsafe { sendto(*fd, data.as_ptr(), data.len(), 0, &addr, ADDR_LEN) };
        if sent != data.len() as isize {
            return Err("send");
        }
        Ok(())
    }

    fn receive(&mut self, channel: Channel, data: &mut [u8]) -> Result<Option<(Address, usize)>> {
        let mut from = SockAddr::from(Address::default());
        let mut len = ADDR_LEN;
        // SAFETY: pointers and lengths refer to distinct writable objects.
        let size = unsafe {
            recvfrom(
                self.0[channel as usize],
                data.as_mut_ptr(),
                data.len(),
                0,
                &mut from,
                &mut len,
            )
        };
        if size < 0 {
            // SAFETY: musl exposes the calling thread's errno here.
            if unsafe { *__errno_location() } == EAGAIN {
                return Ok(None);
            }
            return Err("receive");
        }
        if size == 0 || from.family != AF_QIPCRTR as u16 || len != ADDR_LEN {
            return Err("address");
        }
        Ok(Some((
            Address {
                node: from.node,
                port: from.port,
            },
            size as usize,
        )))
    }

    fn close(&mut self, channel: Channel) {
        let fd = core::mem::replace(&mut self.0[channel as usize], -1);
        if fd >= 0 {
            // SAFETY: ownership was removed from the channel exactly once.
            unsafe { close(fd) };
        }
    }

    fn report(&mut self, text: fmt::Arguments<'_>) -> Result<()> {
        let mut line = Line {
            bytes: [0; 256],
            used: 0,
        };
        line.write_fmt(text).map_err(|_| "format")?;
        // SAFETY: send one bounded, complete hardware_events.h record.
        let n = unsafe { write(1, line.bytes.as_ptr(), line.used) };
        if n != line.used as isize {
            return Err("report");
        }
        Ok(())
    }
}

/// # Safety
/// Only the single foreground hardware loop calls this function. Never
/// call it concurrently or from a signal handler. The registry socket
/// remains open until fault or process exit to catch endpoint changes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn baseband_tick(now: i64, local: u32, permit: i32) -> i32 {
    static mut STATE: (Observer, Sockets) = (Observer::new(), Sockets([-1; CHANNELS]));
    // SAFETY: exclusive access follows from the hardware loop contract.
    let (observer, sockets) = unsafe { &mut *(&raw mut STATE) };
    // Let the common driver publish readiness even on WLAN alone. Start
    // the cellular clock and open QRTR channels only on the first local
    // request. A lost driver permit is always a fault, even while waiting.
    #[cfg(resident)]
    if permit == 1 && observer.origin.is_none() {
        unsafe extern "C" {
            fn access(path: *const core::ffi::c_char, mode: i32) -> i32;
        }
        // SAFETY: fixed marker created only by the board supervisor.
        if unsafe { access(c"/run/cellular-request".as_ptr(), 0) } != 0 {
            return 1;
        }
    }
    i32::from(observer.tick(sockets, now, local, permit))
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // SAFETY: abort this process. PID 1 treats any exit as a radio fault.
    unsafe { abort() }
}

// Atomically replace one read-only sample in the root-owned RAM directory.
#[cfg(pr13_upstart)]
pub struct Uim {
    published: bool,
}

#[cfg(pr13_upstart)]
impl Uim {
    const PATH: &'static core::ffi::CStr = c"/run/csd-uim";

    pub const fn new() -> Self {
        Self { published: false }
    }

    #[cfg(daily)]
    pub fn no_subscription(&self) -> Result<()> {
        unsafe extern "C" {
            fn open(path: *const core::ffi::c_char, flags: i32, ...) -> i32;
        }
        // SAFETY: O_CLOEXEC | O_EXCL | O_CREAT | O_WRONLY. A boot decision,
        // never a live SIM status. The root-owned RAM directory dies on reboot.
        let fd = unsafe { open(c"/run/icd-wlan-only".as_ptr(), 0x800c1, 0o444u32) };
        if fd < 0 || unsafe { close(fd) } != 0 {
            return Err("icd-wlan");
        }
        Ok(())
    }

    #[cfg(not(daily))]
    pub fn requested(&self) -> bool {
        unsafe extern "C" {
            fn access(path: *const core::ffi::c_char, mode: i32) -> i32;
        }
        // SAFETY: fixed path in the private RAM root, created only by PID 1.
        unsafe { access(c"/run/registration-check".as_ptr(), 0) == 0 }
    }

    pub fn publish(&mut self, time: i64, state: [u8; 5]) -> Result<()> {
        unsafe extern "C" {
            fn open(path: *const core::ffi::c_char, flags: i32, ...) -> i32;
            fn rename(src: *const core::ffi::c_char, dest: *const core::ffi::c_char) -> i32;
            fn fchmod(fd: i32, mode: u32) -> i32;
        }
        // SAFETY: fixed O_CLOEXEC | O_EXCL | O_CREAT | O_WRONLY file.
        // Keep it private until the complete timestamp has been written.
        let temp = c"/run/.csd-uim";
        let fd = unsafe { open(temp.as_ptr(), 0x800c1, 0o600u32) };
        if fd < 0 {
            return Err("uim-open");
        }
        let mut data = [0; 13];
        data[..8].copy_from_slice(&time.to_le_bytes());
        data[8..].copy_from_slice(&state);
        let sent = unsafe {
            write(fd, data.as_ptr(), data.len()) == data.len() as isize && fchmod(fd, 0o444) == 0
        };
        if unsafe { close(fd) } != 0
            || !sent
            || unsafe { rename(temp.as_ptr(), Self::PATH.as_ptr()) } != 0
        {
            return Err("uim-publish");
        }
        self.published = true;
        Ok(())
    }

    pub fn withdraw(&mut self) -> Result<()> {
        unsafe extern "C" {
            fn unlink(path: *const core::ffi::c_char) -> i32;
        }
        // SAFETY: only the fixed file created above, never a caller path.
        if self.published && unsafe { unlink(Self::PATH.as_ptr()) } != 0 {
            return Err("uim-withdraw");
        }
        self.published = false;
        Ok(())
    }
}

#[cfg(any(ims, data))]
pub use ipa::*;
#[cfg(any(ims, data))]
mod ipa {
    use crate::Result;
    use core::ffi::{CStr, c_char};
    unsafe extern "C" {
        fn open(path: *const c_char, flags: i32, ...) -> i32;
        fn read(fd: i32, buf: *mut u8, n: usize) -> isize;
        fn close(fd: i32) -> i32;
    }
    pub fn sys_number(path: &CStr) -> Option<u64> {
        let mut buf = [0; 24];
        // SAFETY: static sysfs name, bounded local read.
        let n = unsafe {
            let fd = open(path.as_ptr(), 0x80000);
            if fd < 0 {
                return None;
            }
            let size = read(fd, buf.as_mut_ptr(), buf.len());
            close(fd);
            size
        };
        buf.get(..n as usize)
            .and_then(|b| core::str::from_utf8(b).ok())
            .and_then(|s| s.trim().parse().ok())
    }

    fn endpoint(path: &CStr) -> Result<u32> {
        sys_number(path)
            .filter(|id| (1..32).contains(id))
            .map(|id| id as u32)
            .ok_or("ipa-endpoint")
    }

    pub fn pipes() -> Result<[u32; 2]> {
        Ok([
            endpoint(c"/sys/class/net/rmnet_ipa0/device/modem/tx_endpoint_id")?,
            endpoint(c"/sys/class/net/rmnet_ipa0/device/modem/rx_endpoint_id")?,
        ])
    }
}
