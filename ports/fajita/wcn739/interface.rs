// SPDX-License-Identifier: GPL-2.0-or-later
//! One read-only NL80211_CMD_GET_INTERFACE on the local wlan0.
//! Values are from the pinned 7.3.9 include/uapi/linux/nl80211.h.
//! No dump, BSS enumeration or wireless configuration is requested.

const NEW_INTERFACE: u8 = 7;
const IFINDEX: u16 = 3;
const IFTYPE: u16 = 5;
const WIPHY_FREQ: u16 = 38;
const SSID: u16 = 52;
const STATION: u32 = 2;

fn word(bytes: &[u8]) -> Option<u32> {
    Some(u32::from_ne_bytes(bytes.try_into().ok()?))
}

fn band(reply: &[u8], family: u16, index: u32, expected: &[u8]) -> Option<u8> {
    if reply.len() < 20
        || word(&reply[..4])? as usize != reply.len()
        || reply[4..6] != family.to_ne_bytes()
        || reply[16] != NEW_INTERFACE
        || expected.is_empty()
        || expected.len() > 32
        || index == 0
    {
        return None;
    }
    let mut attrs = &reply[20..];
    let (mut device, mut kind, mut frequency, mut name) = (None, None, None, None);
    while !attrs.is_empty() {
        let [lo, hi, a, b, ..] = *attrs else {
            return None;
        };
        let size = usize::from(u16::from_ne_bytes([lo, hi]));
        let value = attrs.get(4..size)?;
        match u16::from_ne_bytes([a, b]) {
            IFINDEX if device.is_none() => device = Some(word(value)?),
            IFTYPE if kind.is_none() => kind = Some(word(value)?),
            WIPHY_FREQ if frequency.is_none() => frequency = Some(word(value)?),
            SSID if name.is_none() => name = Some(value),
            IFINDEX | IFTYPE | WIPHY_FREQ | SSID => return None,
            _ => (),
        }
        attrs = attrs.get((size + 3) & !3..)?;
    }
    if device? != index || kind? != STATION || name? != expected {
        return None;
    }
    match frequency? {
        2412..=2484 => Some(b'2'),
        4910..=5895 => Some(b'5'),
        _ => None,
    }
}

#[cfg(not(test))]
mod device {
    use super::{IFINDEX, band};
    use core::ffi::{c_char, c_void};

    const GET_INTERFACE: u8 = 5;
    type Handle = *mut c_void;

    #[repr(C)]
    #[derive(Default)]
    struct Sender {
        family: u16,
        padding: u16,
        port: u32,
        groups: u32,
    }

    unsafe extern "C" {
        fn if_nametoindex(name: *const c_char) -> u32;
        fn nl_handle_alloc() -> Handle;
        fn nl_handle_destroy(sk: Handle);
        fn genl_connect(sk: Handle) -> i32;
        fn nl_socket_get_fd(sk: Handle) -> i32;
        fn genl_ctrl_resolve(sk: Handle, name: *const c_char) -> i32;
        fn nl_send_simple(sk: Handle, family: i32, flags: i32, data: *const u8, len: usize) -> i32;
        fn setsockopt(fd: i32, level: i32, opt: i32, data: *const i32, size: u32) -> i32;
        fn recvfrom(
            fd: i32,
            buf: *mut u8,
            len: usize,
            flags: i32,
            from: *mut Sender,
            n: *mut u32,
        ) -> isize;
    }

    struct Socket(Handle);
    impl Drop for Socket {
        fn drop(&mut self) {
            unsafe { nl_handle_destroy(self.0) };
        }
    }

    pub(super) fn current(expected: &[u8]) -> Option<u8> {
        // A private PR1.3 libnl socket, no multicast groups. Only the
        // privileged kernel endpoint may supply the interface reply.
        unsafe {
            let index = if_nametoindex(c"wlan0".as_ptr());
            if index == 0 {
                return None;
            }
            let raw = nl_handle_alloc();
            if raw.is_null() {
                return None;
            }
            let sk = Socket(raw);
            if genl_connect(sk.0) != 0 {
                return None;
            }
            let fd = nl_socket_get_fd(sk.0);
            let timeout = [1i32, 0]; // PR1.3 ARM32 timeval, SO_RCVTIMEO
            if fd < 0 || setsockopt(fd, 1, 20, timeout.as_ptr(), 8) != 0 {
                return None;
            }
            let family = genl_ctrl_resolve(sk.0, c"nl80211".as_ptr());
            if !(16..=65535).contains(&family) {
                return None;
            }
            let mut request = [GET_INTERFACE, 1, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0];
            request[6..8].copy_from_slice(&IFINDEX.to_ne_bytes());
            request[8..].copy_from_slice(&index.to_ne_bytes());
            if nl_send_simple(sk.0, family, 0, request.as_ptr(), request.len()) <= 0 {
                return None;
            }
            let mut buf = [0u8; 4096];
            let mut sender = Sender::default();
            let mut n = size_of::<Sender>() as u32;
            let count = recvfrom(fd, buf.as_mut_ptr(), buf.len(), 0, &mut sender, &mut n);
            if count < 20
                || n != size_of::<Sender>() as u32
                || sender.family != 16
                || sender.port != 0
                || sender.groups != 0
            {
                return None;
            }
            band(&buf[..count as usize], family as u16, index, expected)
        }
    }
}

#[cfg(not(test))]
pub fn current(expected: &[u8]) -> Option<u8> {
    device::current(expected)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reply(freq: u32) -> Vec<u8> {
        let mut v = vec![0; 20];
        v[4] = 37;
        v[16] = NEW_INTERFACE;
        for (attr, value) in [(IFINDEX, 13), (IFTYPE, STATION), (WIPHY_FREQ, freq)] {
            v.extend([8, 0, attr as u8, 0]);
            v.extend(value.to_ne_bytes());
        }
        v.extend([7, 0, SSID as u8, 0, b'a', b'b', b'c', 0]);
        let n = v.len() as u32;
        v[..4].copy_from_slice(&n.to_ne_bytes());
        v
    }

    #[test]
    fn only_the_requested_station() {
        for (freq, expected) in [(5180, Some(b'5')), (2412, Some(b'2')), (0, None)] {
            assert_eq!(band(&reply(freq), 37, 13, b"abc"), expected);
        }
        let mut v = reply(5180);
        assert_eq!(band(&v, 36, 13, b"abc"), None);
        assert_eq!(band(&v, 37, 14, b"abc"), None);
        assert_eq!(band(&v, 37, 13, b"abd"), None);
        for n in 0..v.len() {
            assert_eq!(band(&v[..n], 37, 13, b"abc"), None);
        }
        v[20] = 0;
        assert_eq!(band(&v, 37, 13, b"abc"), None);
    }
}
