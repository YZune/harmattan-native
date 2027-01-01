// SPDX-License-Identifier: GPL-2.0-or-later
//! PR1.3 daily radio requests. MCE and the board supervisor use the same
//! one-byte representation (mask in the high nibble, values in the low).
const MASTER: u8 = 1;
const CELLULAR: u8 = 2;
const WLAN: u8 = 4;
const BLUETOOTH: u8 = 8;
const MASTER_WLAN: u8 = MASTER | WLAN;

pub fn command(states: u32, mask: u32) -> Option<u8> {
    let mask = u8::try_from(mask).ok()?;
    let states = u8::try_from(states).ok()?;
    match mask {
        // Retain the original Internet switch and flight-mode calls.
        MASTER | WLAN | MASTER_WLAN if states & !MASTER_WLAN == 0 => {}
        CELLULAR | BLUETOOTH if states & !mask == 0 => {}
        _ => return None,
    }
    Some((mask << 4) | (states & mask))
}

#[cfg(any(test, pr13_networks))]
fn driver_ready(log: &[u8]) -> bool {
    log.split_inclusive(|b| *b == b'\n')
        .any(|line| line == b"MODEM ready=1 ipa=1 link_down=1 wlfw=1\n")
}

/// # Safety
/// PID 1 lends its NUL-terminated report for this synchronous observation.
#[cfg(pr13_networks)]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn up_daily_ready(log: *const core::ffi::c_char) -> i32 {
    // SAFETY: the supervisor owns the report until this call returns.
    i32::from(driver_ready(
        unsafe { core::ffi::CStr::from_ptr(log) }.to_bytes(),
    ))
}

#[test]
fn complete_handshake_only() {
    assert!(driver_ready(b"MODEM ready=1 ipa=1 link_down=1 wlfw=1\n"));
    assert!(!driver_ready(b"MODEM ready=1 ipa=1 link_down=1 wlfw=1"));
    assert!(!driver_ready(b"MODEM ready=1 ipa=1 link_down=1 wlfw=0\n"));
    assert!(!driver_ready(b"MOBILE profile\n"));
}

#[cfg(any(all(pr13_networks, resident), test))]
mod board {
    use super::*;
    use core::ffi::{CStr, c_char};

    // Only the installed supervisor owns the initial hardware grants.
    // Once handed off, the original services own on/off changes. Never
    // unload shared modules, restart a controller or repeat a QMI start.
    #[derive(Default)]
    #[repr(C)]
    pub struct Requests {
        wanted: u8,
        issued: u8,
    }

    impl Requests {
        fn change(&mut self, cmd: u8) -> bool {
            let mask = cmd >> 4;
            let bits = cmd & 15;
            if command(bits.into(), mask.into()) != Some(cmd) {
                return false;
            }
            if mask & MASTER != 0 && bits & MASTER == 0 {
                self.wanted = 0;
            } else {
                self.wanted = (self.wanted & !mask) | (bits & !MASTER);
            }
            true
        }

        fn poll(
            &mut self,
            cmd: Option<u8>,
            granted: bool,
            ready: bool,
            mut mark: impl FnMut(&CStr, bool) -> bool,
        ) -> bool {
            let had_request = self.wanted != 0 || self.issued != 0;
            if let Some(cmd) = cmd {
                if !self.change(cmd) {
                    return false;
                }
            }
            let requested = self.wanted != 0 || self.issued != 0;
            // Before the grant we can disarm the quiet wait. After it the
            // hardware service may already be loading modules. It checks
            // both markers throughout startup and monitoring. Keep them
            // intact and use the latest wanted bits for each handoff.
            if !granted && requested != had_request && !mark(c"/run/wcn-request", requested) {
                return false;
            }
            if granted && ready {
                for (bit, path) in [
                    (WLAN, c"/run/wlan-request"),
                    (CELLULAR, c"/run/cellular-request"),
                    (BLUETOOTH, c"/run/bluetooth-request"),
                ] {
                    if self.wanted & !self.issued & bit != 0 {
                        if !mark(path, true) {
                            return false;
                        }
                        self.issued |= bit;
                    }
                }
            }
            true
        }
    }

    impl Requests {
        // Called once after the retail HAL session confirms the exact
        // master + cellular + WLAN defaults. The usual power, heartbeat
        // and driver handshake still gate both individual consumers.
        fn boot(&mut self, mark: impl FnMut(&CStr, bool) -> bool) -> bool {
            self.wanted == 0 && self.issued == 0
                && self.poll(command(CELLULAR.into(), CELLULAR.into()), false, false, mark)
                && self.change(command(WLAN.into(), WLAN.into()).unwrap())
        }
    }

    /// # Safety
    /// PID 1 supplies its exclusive pair and synchronous marker operation.
    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn up_radio_boot(
        requests: *mut Requests, marker: extern "C" fn(*const c_char, i32) -> i32,
    ) -> i32 {
        // SAFETY: Same exclusive supervisor state as up_radio_poll.
        let requests = unsafe { &mut *requests };
        i32::from(requests.boot(|path, create| marker(path.as_ptr(), i32::from(create)) == 1))
    }

    #[test]
    fn retail_boot_does_not_grant_or_start_bluetooth() {
        let mut r = Requests::default();
        assert!(r.boot(|p, create| p == c"/run/wcn-request" && create));
        assert_eq!((r.wanted, r.issued), (CELLULAR | WLAN, 0));
        assert!(!r.boot(|_, _| panic!()));
        assert!(r.poll(None, true, false, |_, _| panic!()));
        assert!(r.poll(None, true, true, |p, create| {
            create && (p == c"/run/cellular-request" || p == c"/run/wlan-request")
        }));
        assert_eq!(r.issued, CELLULAR | WLAN);
        assert!(r.poll(None, true, true, |_, _| panic!()));
        assert!(!Requests::default().boot(|_, _| false));
    }

    /// # Safety
    /// PID 1 passes its exclusive, zero-initialized pair of bytes and a
    /// synchronous file operation. Zero means no new message this poll.
    #[unsafe(no_mangle)]
    pub unsafe extern "C" fn up_radio_poll(
        requests: *mut Requests,
        cmd: u8,
        granted: i32,
        ready: i32,
        marker: extern "C" fn(*const c_char, i32) -> i32,
    ) -> i32 {
        // SAFETY: the sole supervisor loop owns this state, including during callbacks.
        let requests = unsafe { &mut *requests };
        i32::from(requests.poll(
            (cmd != 0).then_some(cmd),
            granted != 0,
            ready != 0,
            |path, create| marker(path.as_ptr(), i32::from(create)) == 1,
        ))
    }

    #[test]
    fn each_first_request_starts_only_its_consumer_once() {
        for (bit, path) in [
            (2, c"/run/cellular-request"),
            (4, c"/run/wlan-request"),
            (8, c"/run/bluetooth-request"),
        ] {
            let mut r = Requests::default();
            let mut events = Vec::new();
            let mut mark = |p: &CStr, create| {
                events.push((p.to_owned(), create));
                true
            };
            let on = command(bit, bit);
            assert!(r.poll(on, false, false, &mut mark));
            assert!(r.poll(on, true, false, &mut mark));
            assert!(r.poll(None, true, true, &mut mark));
            assert!(r.poll(command(0, bit), true, true, &mut mark));
            assert!(r.poll(on, true, true, &mut mark));
            assert_eq!(
                events,
                [
                    (c"/run/wcn-request".to_owned(), true),
                    (path.to_owned(), true)
                ]
            );
        }
    }

    #[test]
    fn master_and_cancel_are_not_grants() {
        let mut r = Requests::default();
        assert!(r.poll(command(1, 1), false, false, |_, _| panic!()));
        assert!(r.poll(command(5, 5), false, false, |_, create| create));
        assert!(r.poll(command(2, 2), false, false, |_, _| panic!()));
        assert!(r.poll(command(0, 4), false, false, |_, _| panic!()));
        assert_eq!(r.wanted, CELLULAR);
        assert!(r.poll(command(0, 1), false, false, |_, create| !create));
        assert_eq!(r.wanted, 0);
        assert!(!r.poll(Some(0x77), false, false, |_, _| panic!()));
    }

    #[test]
    fn cancelling_after_grant_keeps_the_driver_but_forgets_the_consumer() {
        for bit in [2, 4, 5, 8] {
            for off in [command(0, bit), command(0, 1)] {
                for ready in [false, true] {
                    let mut r = Requests::default();
                    assert!(r.poll(command(bit, bit), false, false, |path, create| {
                        create && path == c"/run/wcn-request"
                    }));
                    // Cancellation can arrive on the very poll that observes readiness.
                    assert!(r.poll(off, true, ready, |_, _| panic!()));
                    assert!(r.poll(None, true, true, |_, _| panic!()));
                    assert_eq!((r.wanted, r.issued), (0, 0));
                    // A different switch must not recreate the shared marker or
                    // bring back the cancelled request.
                    let next = if bit == 8 { 2 } else { 8 };
                    assert!(r.poll(command(next, next), true, true, |path, create| {
                        create && path != c"/run/wcn-request"
                    }));
                    assert_eq!(r.issued, next as u8);
                }
            }
        }
    }

    #[test]
    fn missing_permit_and_marker_errors_never_count_as_handoffs() {
        let mut r = Requests::default();
        assert!(r.poll(command(8, 8), false, true, |path, create| {
            create && path == c"/run/wcn-request"
        }));
        assert_eq!(r.issued, 0);
        assert!(!r.poll(None, true, true, |path, create| {
            assert!(create && path == c"/run/bluetooth-request");
            false
        }));
        assert_eq!(r.issued, 0);
    }
}

#[test]
fn only_one_device_per_request() {
    for mask in 0..=255 {
        for states in 0..=255 {
            let ok = match mask {
                1 | 4 | 5 => matches!(states, 0 | 1 | 4 | 5),
                2 | 8 => states == 0 || states == mask,
                _ => false,
            };
            assert_eq!(command(states, mask).is_some(), ok);
        }
    }
    assert_eq!(command(2, 0x102), None);
    assert_eq!(command(0x80000008, 8), None);
}
