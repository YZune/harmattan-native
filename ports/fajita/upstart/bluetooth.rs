// SPDX-License-Identifier: GPL-2.0-or-later
//! Complete Linux's controller setup only when the QCA firmware supplied
//! its placeholder address and the board supplied no replacement. Never
//! read calibration partitions or write pairing data.
const SET_POWERED: u8 = 5;
const READ_CONFIG: u8 = 0x37;
const SET_ADDRESS: u8 = 0x39;
const PUBLIC_ADDRESS: u32 = 2;
const COMPLETE: u8 = 1;
const INDEX_ADDED: u8 = 4;
const UNCONFIGURED_REMOVED: u8 = 0x1e;

trait Control {
    fn send(&self, data: &[u8]) -> bool;
    fn receive(&self, buffer: &mut [u8]) -> Option<usize>;
    fn random(&self) -> Option<[u8; 6]>;
}

// The only transport in the pinned DTB is hci0. Refuse events from any
// other index, malformed lengths, negative status and unrelated replies.
fn event(data: &[u8]) -> Option<(u8, &[u8])> {
    let [kind, 0, 0, 0, lo, hi, body @ ..] = data else {
        return None;
    };
    (body.len() == u16::from_le_bytes([*lo, *hi]) as usize).then_some((*kind, body))
}

// hci0 appears in sysfs before firmware setup finishes. Read both the
// unconfigured and configured index lists on a separate management socket.
// Never send an address or power command to an index still in setup.
#[cfg(any(daily, test))]
fn enumerated(control: &impl Control) -> Option<bool> {
    for command in [0x36, 0x03] {
        if !control.send(&[command, 0, 0xff, 0xff, 0, 0]) {
            return None;
        }
        let mut buffer = [0; 32];
        let n = control.receive(&mut buffer)?;
        match buffer.get(..n)? {
            [COMPLETE, 0, 255, 255, 5, 0, op, 0, 0, 0, 0] if *op == command => (),
            [COMPLETE, 0, 255, 255, 7, 0, op, 0, 0, 1, 0, 0, 0] if *op == command => {
                return Some(true);
            }
            [INDEX_ADDED | 0x1d, 0, 0, 0, 0, 0] => return Some(true),
            _ => return None,
        }
    }
    Some(false)
}

// After the kernel registers a newly configured controller, HCI_AUTO_OFF
// can hide HCI_UP from HCIGETDEVLIST. Finish powering it before BlueZ 4
// enumerates it so its hciops backend takes the already-up path.
fn power_on(control: &impl Control) -> Option<bool> {
    let mut buffer = [0u8; 64];
    if !control.send(&[SET_POWERED, 0, 0, 0, 1, 0, 1]) {
        return None;
    }
    let n = control.receive(&mut buffer)?;
    let (COMPLETE, [SET_POWERED, 0, 0, settings, _, _, _]) = event(buffer.get(..n)?)? else {
        return None;
    };
    (settings & 1 == 1).then_some(true)
}

fn configure(control: &impl Control) -> Option<bool> {
    let mut buffer = [0u8; 64];
    if !control.send(&[READ_CONFIG, 0, 0, 0, 0, 0]) {
        return None;
    }
    let n = control.receive(&mut buffer)?;
    let (COMPLETE, [READ_CONFIG, 0, 0, _, _, options @ ..]) = event(buffer.get(..n)?)? else {
        return None;
    };
    let (supported, missing) = options.split_at_checked(4)?;
    let supported = u32::from_le_bytes(supported.try_into().ok()?);
    let missing = u32::from_le_bytes(missing.try_into().ok()?);
    if missing == 0 {
        return Some(false);
    }
    if missing != PUBLIC_ADDRESS || supported & PUBLIC_ADDRESS == 0 {
        return None;
    }
    let mut request = [SET_ADDRESS, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 0];
    request[6..].copy_from_slice(&control.random()?);
    // Management addresses are little endian. Use a locally administered,
    // unicast address for this RAM session only.
    request[11] = (request[11] & !3) | 2;
    if !control.send(&request) {
        return None;
    }
    let n = control.receive(&mut buffer)?;
    if event(buffer.get(..n)?)? != (COMPLETE, &[SET_ADDRESS, 0, 0, 0, 0, 0, 0]) {
        return None;
    }
    // Linux first removes the unconfigured index. Don't start the legacy
    // BlueZ HCI backend until the kernel publishes the configured index.
    for _ in 0..2 {
        let n = control.receive(&mut buffer)?;
        match event(buffer.get(..n)?)? {
            (INDEX_ADDED, []) => return power_on(control),
            (UNCONFIGURED_REMOVED, []) => (),
            _ => return None,
        }
    }
    None
}

#[cfg(not(test))]
mod linux {
    use super::{Control, configure};

    const AF_BLUETOOTH: u16 = 31;
    const HCI_CHANNEL_CONTROL: u16 = 3;
    const HCI_DEV_NONE: u16 = 0xffff;

    #[repr(C)]
    struct Poll {
        fd: i32,
        events: i16,
        revents: i16,
    }
    unsafe extern "C" {
        fn socket(domain: i32, kind: i32, protocol: i32) -> i32;
        fn bind(fd: i32, addr: *const u16, size: u32) -> i32;
        fn getrandom(buf: *mut u8, size: usize, flags: u32) -> isize;
        fn read(fd: i32, buf: *mut u8, len: usize) -> isize;
        fn write(fd: i32, buf: *const u8, len: usize) -> isize;
        fn poll(fds: *mut Poll, count: usize, ms: i32) -> i32;
        fn close(fd: i32) -> i32;
    }

    struct Socket(i32);

    impl Drop for Socket {
        fn drop(&mut self) {
            // SAFETY: this is the sole owner of the successfully opened fd.
            unsafe { close(self.0) };
        }
    }

    impl Control for Socket {
        fn send(&self, data: &[u8]) -> bool {
            // SAFETY: the slice is readable for this synchronous write.
            unsafe { write(self.0, data.as_ptr(), data.len()) == data.len() as isize }
        }

        fn receive(&self, buf: &mut [u8]) -> Option<usize> {
            let mut p = Poll {
                fd: self.0,
                events: 1,
                revents: 0,
            };
            // SAFETY: one live pollfd and a bounded writable receive buffer.
            unsafe {
                if poll(&mut p, 1, 1500) != 1 || p.revents != 1 {
                    return None;
                }
                usize::try_from(read(self.0, buf.as_mut_ptr(), buf.len())).ok()
            }
        }

        fn random(&self) -> Option<[u8; 6]> {
            let mut addr = [0; 6];
            // SAFETY: getrandom writes at most the given length.
            (unsafe { getrandom(addr.as_mut_ptr(), addr.len(), 0) } == 6).then_some(addr)
        }
    }

    #[cfg(daily)]
    fn wait_for_index() -> bool {
        unsafe extern "C" {
            fn access(path: *const core::ffi::c_char, mode: i32) -> i32;
            fn usleep(us: u32) -> i32;
        }
        for _ in 0..600 {
            // SAFETY: fixed RAM path published by the board supervisor.
            if unsafe { access(c"/run/hci-present".as_ptr(), 0) } == 0 {
                match open().ok().and_then(|s| super::enumerated(&s)) {
                    Some(false) => (),
                    Some(true) => return true,
                    None => return false,
                }
            }
            unsafe { usleep(100_000) };
        }
        false
    }

    fn open() -> Result<Socket, i32> {
        // SAFETY: Linux SOCK_RAW | SOCK_CLOEXEC, BTPROTO_HCI. No pointers.
        let fd = unsafe { socket(i32::from(AF_BLUETOOTH), 3 | 0x80000, 1) };
        if fd < 0 {
            return Err(-1);
        }
        let socket = Socket(fd);
        let addr = [AF_BLUETOOTH, HCI_DEV_NONE, HCI_CHANNEL_CONTROL];
        // SAFETY: sockaddr_hci is three native u16 fields.
        if unsafe { bind(fd, addr.as_ptr(), 6) } != 0 {
            return Err(-2);
        }
        Ok(socket)
    }

    #[unsafe(no_mangle)]
    extern "C" fn up_bluetooth() -> i32 {
        #[cfg(daily)]
        if !wait_for_index() {
            return -4;
        }
        match open() {
            Ok(socket) => configure(&socket).map_or(-3, i32::from),
            Err(error) => error,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::collections::VecDeque;

    struct Script {
        replies: RefCell<VecDeque<Vec<u8>>>,
        requests: RefCell<Vec<Vec<u8>>>,
    }

    impl Control for Script {
        fn send(&self, data: &[u8]) -> bool {
            self.requests.borrow_mut().push(data.to_vec());
            true
        }

        fn receive(&self, buf: &mut [u8]) -> Option<usize> {
            let next = self.replies.borrow_mut().pop_front()?;
            buf[..next.len()].copy_from_slice(&next);
            Some(next.len())
        }

        fn random(&self) -> Option<[u8; 6]> {
            Some([1, 2, 3, 4, 5, 7])
        }
    }

    fn controller(missing: u8) -> Script {
        let replies = VecDeque::from([
            vec![
                1, 0, 0, 0, 13, 0, 0x37, 0, 0, 29, 0, 2, 0, 0, 0, missing, 0, 0, 0,
            ],
            vec![1, 0, 0, 0, 7, 0, 0x39, 0, 0, 0, 0, 0, 0],
            vec![0x1e, 0, 0, 0, 0, 0],
            vec![4, 0, 0, 0, 0, 0],
            vec![1, 0, 0, 0, 7, 0, 5, 0, 0, 0x41, 0, 0, 0],
        ]);
        Script {
            replies: replies.into(),
            requests: RefCell::default(),
        }
    }

    #[test]
    fn wait_only_for_index_zero_and_never_configure_while_loading() {
        let absent = |op| vec![1, 0, 255, 255, 5, 0, op, 0, 0, 0, 0];
        let found = |op, index| vec![1, 0, 255, 255, 7, 0, op, 0, 0, 1, 0, index, 0];
        for (replies, expect) in [
            (vec![absent(0x36), absent(3)], Some(false)),
            (vec![found(0x36, 0)], Some(true)),
            (vec![absent(0x36), found(3, 0)], Some(true)),
            (vec![found(0x36, 1)], None),
            (vec![found(3, 0)], None),
            (vec![vec![0x1d, 0, 0, 0, 0, 0]], Some(true)),
            (vec![vec![1, 0]], None),
        ] {
            let s = controller(0);
            *s.replies.borrow_mut() = replies.into();
            assert_eq!(enumerated(&s), expect);
            assert!(s.requests.borrow().iter().all(|p| matches!(p[0], 0x36 | 3)));
        }
    }

    #[test]
    fn never_override_an_existing_address_or_external_configuration() {
        for (missing, expected) in [(0, Some(false)), (1, None), (3, None)] {
            let s = controller(missing);
            assert_eq!(configure(&s), expected);
            assert_eq!(s.requests.into_inner(), [[0x37, 0, 0, 0, 0, 0]]);
        }
    }

    #[test]
    fn only_replace_missing_address_and_wait_for_configured_index() {
        let s = controller(2);
        assert_eq!(configure(&s), Some(true));
        assert_eq!(s.requests.borrow().len(), 3);
        assert_eq!(s.requests.borrow()[2], [5, 0, 0, 0, 1, 0, 1]);
        assert_eq!(
            s.requests.borrow()[1],
            [0x39, 0, 0, 0, 6, 0, 1, 2, 3, 4, 5, 6]
        );
        let s = controller(2);
        s.replies.borrow_mut().remove(2);
        assert_eq!(configure(&s), Some(true));
    }

    #[test]
    fn reject_partial_or_unrelated_events_and_controller_errors() {
        for (index, offset) in [
            (0, 2),
            (0, 4),
            (0, 6),
            (0, 8),
            (0, 11),
            (1, 8),
            (1, 9),
            (2, 0),
            (3, 2),
        ] {
            let s = controller(2);
            s.replies.borrow_mut()[index][offset] =
                if (index, offset) == (0, 11) { 0 } else { 0xff };
            assert_eq!(configure(&s), None);
        }
        for (offset, bad) in [(2, 1), (6, READ_CONFIG), (8, 1), (9, 0x40)] {
            let s = controller(2);
            s.replies.borrow_mut()[4][offset] = bad;
            assert_eq!(configure(&s), None);
        }
        for len in 0..5 {
            let s = controller(2);
            s.replies.borrow_mut().truncate(len);
            assert_eq!(configure(&s), None);
        }
    }
}
