// SPDX-License-Identifier: GPL-2.0-or-later
//! AArch64 Linux/musl bindings for the data-only RAM image. No shell or DHCP.
use crate::{
    Result,
    data::{Lease, MUX},
    linux::Line,
};
use core::{
    ffi::{CStr, c_char},
    fmt::Write,
    ptr,
    sync::atomic::{AtomicBool, Ordering},
};

static UP: AtomicBool = AtomicBool::new(false);
#[unsafe(no_mangle)]
pub extern "C" fn baseband_link_up() -> i32 {
    i32::from(UP.load(Ordering::Relaxed))
}

const CLOEXEC: i32 = 0x80000;
const DNS: &CStr = c"/etc/resolv.conf";
const CHILD: &CStr = c"rmnet0";
const EXCLUSIVE: u16 = 0x600; // NLM_F_CREATE | NLM_F_EXCL

unsafe extern "C" {
    fn open(path: *const c_char, flags: i32, ...) -> i32;
    fn read(fd: i32, buf: *mut u8, n: usize) -> isize;
    fn write(fd: i32, buf: *const u8, n: usize) -> isize;
    fn close(fd: i32) -> i32;
    fn fchmod(fd: i32, mode: u32) -> i32;
    fn socket(domain: i32, kind: i32, proto: i32) -> i32;
    fn connect(fd: i32, addr: *const u32, len: u32) -> i32;
    fn send(fd: i32, buf: *const u8, n: usize, flags: i32) -> isize;
    fn recv(fd: i32, buf: *mut u8, n: usize, flags: i32) -> isize;
    fn poll(pfd: *mut i32, count: usize, ms: i32) -> i32;
    fn if_nametoindex(name: *const c_char) -> u32;
    fn unlink(path: *const c_char) -> i32;
    fn fork() -> i32;
    fn setgroups(n: usize, groups: *const u32) -> i32;
    fn setgid(id: u32) -> i32;
    fn setuid(id: u32) -> i32;
    fn execve(path: *const c_char, args: *const *const c_char, env: *const *const c_char) -> i32;
    fn _exit(code: i32) -> !;
    fn waitpid(pid: i32, status: *mut i32, options: i32) -> i32;
    fn kill(pid: i32, sig: i32) -> i32;
}
struct Fd(i32);
impl Drop for Fd {
    fn drop(&mut self) {
        // SAFETY: uniquely owned short-lived descriptor.
        unsafe {
            close(self.0);
        }
    }
}

fn sys_number(path: &CStr) -> Option<u64> {
    let mut buf = [0; 24];
    // SAFETY: static sysfs name, bounded local read.
    let n = unsafe {
        let fd = Fd(open(path.as_ptr(), CLOEXEC));
        read(fd.0, buf.as_mut_ptr(), buf.len())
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

// RTNETLINK with one synchronous, bounded kernel ACK per mutation. Each
// operation has its own socket and no multicast subscriptions.
struct Message {
    bytes: [u8; 160],
    used: usize,
}
impl Message {
    fn new(kind: u16, flags: u16, size: usize) -> Self {
        let mut m = Self {
            bytes: [0; 160],
            used: 16 + size,
        };
        m.bytes[4..6].copy_from_slice(&kind.to_le_bytes());
        m.bytes[6..8].copy_from_slice(&(5 | flags).to_le_bytes());
        m.bytes[8] = 1;
        m
    }
    fn set(&mut self, offset: usize, value: u32) {
        self.bytes[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }
    fn attr(&mut self, tag: u16, data: &[u8]) -> usize {
        let pos = self.used;
        let len = 4 + data.len();
        self.bytes[pos..pos + 2].copy_from_slice(&(len as u16).to_le_bytes());
        self.bytes[pos + 2..pos + 4].copy_from_slice(&tag.to_le_bytes());
        self.bytes[pos + 4..pos + len].copy_from_slice(data);
        self.used += len.next_multiple_of(4);
        pos
    }
    fn nest(&mut self, pos: usize) {
        self.bytes[pos..pos + 2].copy_from_slice(&((self.used - pos) as u16).to_le_bytes());
    }
    fn ack(mut self, why: &'static str) -> Result<()> {
        self.set(0, self.used as u32);
        let mut ack = [0; 256];
        // SAFETY: sockaddr_nl (kernel port zero), pollfd and the initialized
        // request/response buffers all remain live for the respective calls.
        unsafe {
            let fd = Fd(socket(16, 3 | CLOEXEC, 0));
            let mut pfd = [fd.0, 1];
            if fd.0 < 0
                || connect(fd.0, [16, 0, 0].as_ptr(), 12) != 0
                || send(fd.0, self.bytes.as_ptr(), self.used, 0) != self.used as isize
                || poll(pfd.as_mut_ptr(), 1, 200) != 1
                || recv(fd.0, ack.as_mut_ptr(), ack.len(), 0) < 36
                || ack[4..6] != [2, 0]
                || ack[8..12] != 1u32.to_le_bytes()
                || ack[16..20] != [0; 4]
            {
                return Err(why);
            }
        }
        Ok(())
    }
    fn state(index: u32, up: bool) -> Self {
        let mut m = Self::new(16, 0, 16);
        m.set(20, index);
        m.set(24, u32::from(up));
        m.set(28, 1);
        m
    }
}

pub struct Link {
    parent: u32,
    child: u32,
    resolver: bool,
    pid: i32,
    pub since: i64,
}
impl Link {
    pub const fn new() -> Self {
        Self {
            parent: 0,
            child: 0,
            resolver: false,
            pid: 0,
            since: 0,
        }
    }
    pub fn pipes() -> Result<[u32; 2]> {
        Ok([
            endpoint(c"/sys/class/net/rmnet_ipa0/device/modem/tx_endpoint_id")?,
            endpoint(c"/sys/class/net/rmnet_ipa0/device/modem/rx_endpoint_id")?,
        ])
    }
    // Read only the counters of our newly created link. Do not expose peer
    // addresses or traffic volumes to the host.
    pub fn traffic(&self) -> Result<(u8, u8)> {
        let nonzero = |file| sys_number(file).map(|n| u8::from(n > 0)).ok_or("counters");
        Ok((
            nonzero(c"/sys/class/net/rmnet0/statistics/tx_packets")?,
            nonzero(c"/sys/class/net/rmnet0/statistics/rx_packets")?,
        ))
    }
    pub fn create(&mut self) -> Result<()> {
        // SAFETY: fixed nul-terminated names. Never replace another user's link.
        self.parent = unsafe { if_nametoindex(c"rmnet_ipa0".as_ptr()) };
        if self.parent == 0 {
            return Err("ipa-index");
        }
        let mut m = Message::new(16, EXCLUSIVE, 16);
        m.attr(5, &self.parent.to_le_bytes());
        m.attr(3, CHILD.to_bytes_with_nul());
        let info = m.attr(0x8012, &[]);
        m.attr(1, b"rmnet\0");
        let data = m.attr(0x8002, &[]);
        m.attr(1, &u16::from(MUX).to_le_bytes());
        // Enable ingress and egress MAPv4 checksum offload. Keep deaggregation.
        m.attr(2, &[12, 0, 0, 0, 12, 0, 0, 0]);
        m.nest(data);
        m.nest(info);
        m.ack("rmnet-create")?;
        // SAFETY: static child name created above.
        self.child = unsafe { if_nametoindex(CHILD.as_ptr()) };
        if self.child == 0 {
            return Err("rmnet-index");
        }
        Ok(())
    }

    pub fn configure(&mut self, lease: Lease, now: i64) -> Result<()> {
        Message::state(self.parent, true).ack("ipa-up")?;
        UP.store(true, Ordering::Relaxed);
        self.since = now;
        let mut link = Message::state(self.child, false);
        link.attr(4, &lease.mtu.to_le_bytes());
        link.ack("rmnet-mtu")?;
        Message::state(self.child, true).ack("rmnet-up")?;
        let mut addr = Message::new(20, EXCLUSIVE, 8);
        addr.bytes[16..18].copy_from_slice(&[2, 32]);
        addr.set(20, self.child);
        addr.attr(2, &lease.ip);
        addr.attr(1, &lease.ip);
        addr.ack("rmnet-address")?;
        // A raw-IP point-to-point interface needs no ARP or gateway.
        let mut route = Message::new(24, EXCLUSIVE, 12);
        route.bytes[16..24].copy_from_slice(&[2, 0, 0, 0, 254, 3, 253, 1]);
        route.attr(4, &self.child.to_le_bytes());
        route.ack("rmnet-route")?;
        let [a, b, c, d] = lease.dns;
        let mut line = Line {
            bytes: [0; 256],
            used: 0,
        };
        writeln!(line, "nameserver {a}.{b}.{c}.{d}").map_err(|_| "dns")?;
        // SAFETY: exclusive creation on RAM root. Never overwrite an existing resolver.
        unsafe {
            let fd = Fd(open(DNS.as_ptr(), CLOEXEC | 0xc1, 0o644u32));
            if fd.0 < 0 {
                return Err("dns-create");
            }
            self.resolver = true;
            // hardware uses umask 0077. Publish the completed resolver to
            // unprivileged readers without changing the process umask.
            if write(fd.0, line.bytes.as_ptr(), line.used) != line.used as isize
                || fchmod(fd.0, 0o644) != 0
            {
                return Err("dns-write");
            }
        }
        Ok(())
    }

    pub fn probe(&mut self, site: u8) -> Result<()> {
        let path = c"/bin/cmnet-web".as_ptr();
        let args = [
            path,
            if site == 1 { c"1" } else { c"2" }.as_ptr(),
            ptr::null(),
        ];
        let env = [c"LD_LIBRARY_PATH=/xl/lib:/lib".as_ptr(), ptr::null()];
        // SAFETY: no allocation after fork. The child drops groups and uid,
        // executes only the fixed helper, or exits without returning to Rust.
        unsafe {
            self.pid = fork();
            if self.pid < 0 {
                return Err("fork");
            }
            if self.pid == 0 {
                if setgroups(0, ptr::null()) == 0 && setgid(1000) == 0 && setuid(1000) == 0 {
                    execve(path, args.as_ptr(), env.as_ptr());
                }
                _exit(126);
            }
        }
        Ok(())
    }
    pub fn wait(&mut self) -> Result<Option<u8>> {
        if self.pid <= 0 {
            return Ok(None);
        }
        let mut status = 0;
        // SAFETY: wait only for the live probe with writable status storage.
        let rc = unsafe { waitpid(self.pid, &mut status, 1) };
        if rc == 0 {
            return Ok(None);
        }
        self.pid = 0;
        if rc < 0 || status & 0x7f != 0 {
            return Err("probe-exit");
        }
        Ok(Some((status >> 8) as u8))
    }
    pub fn clear(&mut self) -> Result<()> {
        let mut clean = true;
        // SAFETY: positive unreaped child PID and exclusively created file.
        unsafe {
            if self.pid > 0 {
                kill(self.pid, 9);
                waitpid(self.pid, ptr::null_mut(), 0);
                self.pid = 0;
            }
            if self.resolver {
                self.resolver = unlink(DNS.as_ptr()) != 0;
                clean = !self.resolver;
            }
        }
        if UP.load(Ordering::Relaxed) {
            Message::state(self.parent, false).ack("ipa-down")?;
            UP.store(false, Ordering::Relaxed);
        }
        if self.child != 0 {
            // Removing this child also removes its address and default route.
            let mut del = Message::new(17, 0, 16);
            del.set(20, self.child);
            del.ack("rmnet-delete")?;
            self.child = 0;
        }
        if !clean {
            return Err("dns-remove");
        }
        Ok(())
    }
}
