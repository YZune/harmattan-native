// SPDX-License-Identifier: GPL-2.0-or-later
//! AArch64 Linux/musl bindings for dedicated cellular RAM images. No shell or DHCP.
use crate::{Result, linux::sys_number};
#[cfg(data)]
use crate::{data::Lease, linux::Line};
#[cfg(data)]
use core::fmt::Write;
#[cfg(all(data, not(daily)))]
use core::ptr;
use core::{
    ffi::{CStr, c_char},
    sync::atomic::{AtomicU8, Ordering},
};

// Bit per mux. The single hardware loop owns both children and the parent.
static UP: AtomicU8 = AtomicU8::new(0);
#[unsafe(no_mangle)]
pub extern "C" fn baseband_link_up() -> i32 {
    i32::from(UP.load(Ordering::Relaxed) != 0)
}

const CLOEXEC: i32 = 0x80000;
#[cfg(data)]
const DNS: &CStr = if cfg!(pr13_overlay) {
    c"/run/resolv.conf.rmnet0"
} else if cfg!(daily) {
    c"/var/run/resolv.conf.rmnet0"
} else {
    c"/etc/resolv.conf"
};
const CHILD: &CStr = c"rmnet0";
const EXCLUSIVE: u16 = 0x600; // NLM_F_CREATE | NLM_F_EXCL

unsafe extern "C" {
    fn socket(domain: i32, kind: i32, proto: i32) -> i32;
    fn connect(fd: i32, addr: *const u32, len: u32) -> i32;
    fn send(fd: i32, buf: *const u8, n: usize, flags: i32) -> isize;
    fn recv(fd: i32, buf: *mut u8, n: usize, flags: i32) -> isize;
    fn poll(pfd: *mut i32, count: usize, ms: i32) -> i32;
    fn if_nametoindex(name: *const c_char) -> u32;
    fn close(fd: i32) -> i32;
}
#[cfg(data)]
unsafe extern "C" {
    fn open(path: *const c_char, flags: i32, ...) -> i32;
    fn write(fd: i32, buf: *const u8, n: usize) -> isize;
    fn fchmod(fd: i32, mode: u32) -> i32;
    fn unlink(path: *const c_char) -> i32;
}
#[cfg(all(data, not(daily)))]
unsafe extern "C" {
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
    #[cfg(daily)]
    wlan_dns: Option<bool>,
    #[cfg(daily)]
    next_dns: i64,
    #[cfg(daily)]
    carrier: bool,
    ims: bool,
    parent: u32,
    child: u32,
    #[cfg(data)]
    resolver: bool,
    #[cfg(all(data, not(daily)))]
    pid: i32,
    #[cfg(data)]
    pub since: i64,
}
impl Link {
    #[cfg(data)]
    pub const fn data() -> Self {
        // The local desktop publishes the WLAN resolver before a possible
        // cellular request. Only this data link can replace it, never IMS.
        #[cfg(daily)]
        {
            Self {
                wlan_dns: Some(true),
                ..Self::new()
            }
        }
        #[cfg(not(daily))]
        Self::new()
    }

    pub const fn new() -> Self {
        Self {
            #[cfg(daily)]
            wlan_dns: None,
            #[cfg(daily)]
            next_dns: 0,
            #[cfg(daily)]
            carrier: false,
            ims: false,
            parent: 0,
            child: 0,
            #[cfg(data)]
            resolver: false,
            #[cfg(all(data, not(daily)))]
            pid: 0,
            #[cfg(data)]
            since: 0,
        }
    }
    // Read only the counters of our newly created link. Do not expose peer
    // addresses or traffic volumes to the host.
    fn child_name(&self) -> &'static CStr {
        if self.ims { c"rmnet_ims" } else { CHILD }
    }
    fn mask(&self) -> u8 {
        if self.ims { 2 } else { 1 }
    }
    pub fn traffic(&self) -> Result<(u8, u8)> {
        let nonzero = |file| sys_number(file).map(|n| u8::from(n > 0)).ok_or("counters");
        Ok((
            nonzero(if self.ims {
                c"/sys/class/net/rmnet_ims/statistics/tx_packets"
            } else {
                c"/sys/class/net/rmnet0/statistics/tx_packets"
            })?,
            nonzero(if self.ims {
                c"/sys/class/net/rmnet_ims/statistics/rx_packets"
            } else {
                c"/sys/class/net/rmnet0/statistics/rx_packets"
            })?,
        ))
    }
    pub fn create(&mut self, ims: bool) -> Result<()> {
        self.ims = cfg!(daily) && ims;
        // SAFETY: fixed nul-terminated names. Never replace another user's link.
        self.parent = unsafe { if_nametoindex(c"rmnet_ipa0".as_ptr()) };
        if self.parent == 0 {
            return Err("ipa-index");
        }
        let mut m = Message::new(16, EXCLUSIVE, 16);
        m.attr(5, &self.parent.to_le_bytes());
        m.attr(3, self.child_name().to_bytes_with_nul());
        let info = m.attr(0x8012, &[]);
        m.attr(1, b"rmnet\0");
        let data = m.attr(0x8002, &[]);
        m.attr(1, &u16::from(crate::data::mux(self.ims)).to_le_bytes());
        // Enable ingress and egress MAPv4 checksum offload. Keep deaggregation.
        m.attr(2, &[12, 0, 0, 0, 12, 0, 0, 0]);
        m.nest(data);
        m.nest(info);
        m.ack("rmnet-create")?;
        // SAFETY: static child name created above.
        self.child = unsafe { if_nametoindex(self.child_name().as_ptr()) };
        if self.child == 0 {
            return Err("rmnet-index");
        }
        #[cfg(all(daily, pr13_overlay))]
        if !self.ims && !crate::net_attrs::counters(true) {
            return Err("counters");
        }
        Ok(())
    }

    pub fn up(&mut self, mtu: u32) -> Result<()> {
        Message::state(self.parent, true).ack("ipa-up")?;
        UP.fetch_or(self.mask(), Ordering::Relaxed);
        let mut link = Message::state(self.child, false);
        link.attr(4, &mtu.to_le_bytes());
        link.ack("rmnet-mtu")?;
        Message::state(self.child, true).ack("rmnet-up")
    }
    #[cfg(data)]
    pub fn configure(&mut self, lease: Lease, now: i64) -> Result<()> {
        self.up(lease.mtu)?;
        self.since = now;
        #[cfg(daily)]
        {
            self.next_dns = 0;
        }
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
        if cfg!(daily) {
            // Prefer a WLAN default route as soon as PR1.3 acquires a lease.
            route.attr(6, &600u32.to_le_bytes());
        }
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

    #[cfg(daily)]
    pub fn update_dns(&mut self, now: i64, io: &mut impl crate::Io) -> Result<Option<bool>> {
        if self.next_dns > now {
            return Ok(None);
        }
        self.next_dns = now + 500;
        unsafe extern "C" {
            fn read(fd: i32, b: *mut u8, n: usize) -> isize;
        }
        let wifi = c"/var/run/resolv.conf.wlan0";
        let mut prefix = [0u8; 11];
        // SAFETY: fixed private RAM paths, bounded read, no user-selected filenames.
        let carrier = sys_number(c"/sys/class/net/wlan0/carrier") == Some(1);
        if self.carrier != carrier {
            self.carrier = carrier;
            io.report(format_args!("MOBILE wlan-carrier={}\n", u8::from(carrier)))?;
        }
        let connected = unsafe {
            let fd = Fd(open(wifi.as_ptr(), CLOEXEC | 0x20000, 0u32));
            fd.0 >= 0
                && read(fd.0, prefix.as_mut_ptr(), prefix.len()) == 11
                && &prefix == b"nameserver "
                && carrier
        };
        // /etc/resolv.conf starts as a root-owned link to the DHCP file.
        // Never unlink it on a handoff or originate a connection on DNS loss.
        let use_wifi = connected || !self.resolver;
        if self.wlan_dns == Some(use_wifi) {
            return Ok(None);
        }
        self.publish_dns(use_wifi)?;
        Ok(Some(use_wifi))
    }

    #[cfg(daily)]
    fn publish_dns(&mut self, wifi: bool) -> Result<()> {
        unsafe extern "C" {
            fn symlink(target: *const c_char, path: *const c_char) -> i32;
            fn rename(a: *const c_char, b: *const c_char) -> i32;
        }
        let target = if wifi {
            c"/var/run/resolv.conf.wlan0"
        } else {
            DNS
        };
        // Only /run is shared between the board worker and the retail chroot.
        // Swap one root-owned link so clients in both roots see the same bearer.
        let (tmp, published) = if cfg!(pr13_overlay) {
            (c"/run/.fajita-resolv", c"/run/fajita-resolv")
        } else {
            (c"/etc/.fajita-resolv", c"/etc/resolv.conf")
        };
        // SAFETY: root-owned directory and fixed private links.
        unsafe {
            if symlink(target.as_ptr(), tmp.as_ptr()) != 0 {
                return Err("resolver-link");
            }
            if rename(tmp.as_ptr(), published.as_ptr()) != 0 {
                unlink(tmp.as_ptr());
                return Err("resolver-swap");
            }
        }
        self.wlan_dns = Some(wifi);
        Ok(())
    }

    #[cfg(all(data, not(daily)))]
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
    #[cfg(all(data, not(daily)))]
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
        #[cfg(data)]
        let mut clean = true;
        #[cfg(data)]
        // SAFETY: positive unreaped child PID and exclusively created file.
        unsafe {
            #[cfg(not(daily))]
            if self.pid > 0 {
                kill(self.pid, 9);
                waitpid(self.pid, ptr::null_mut(), 0);
                self.pid = 0;
            }
            #[cfg(daily)]
            if self.wlan_dns == Some(false) {
                clean = self.publish_dns(true).is_ok();
            }
            if self.resolver {
                self.resolver = unlink(DNS.as_ptr()) != 0;
                clean &= !self.resolver;
            }
        }
        if UP.fetch_and(!self.mask(), Ordering::Relaxed) == self.mask() {
            Message::state(self.parent, false).ack("ipa-down")?;
        }
        if self.child != 0 {
            #[cfg(all(daily, pr13_overlay))]
            if !self.ims && !crate::net_attrs::counters(false) {
                return Err("counters");
            }
            // Removing this child also removes its address and default route.
            let mut del = Message::new(17, 0, 16);
            del.set(20, self.child);
            del.ack("rmnet-delete")?;
            self.child = 0;
        }
        #[cfg(data)]
        if !clean {
            return Err("dns-remove");
        }
        Ok(())
    }
}
