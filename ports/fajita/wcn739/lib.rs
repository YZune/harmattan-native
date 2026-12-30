// SPDX-License-Identifier: GPL-2.0-or-later
//! Physical key, driver timing and IPv4 checks for the paired RAM images.
#![cfg_attr(not(test), no_std)]

mod permit;

const DOWN: u16 = 114;
const UP: u16 = 115;
const REJECT: i32 = -1;
const WAIT: i32 = 0;
const CONFIRM: i32 = 1;

#[derive(Default)]
#[repr(C)]
pub struct Consent {
    last: i64,
    started: i64,
    held: i64,
    releasing: i64,
    pressed: u32,
    done: u32,
}

impl Consent {
    fn event(&mut self, now: i64, code: u16, value: i32) -> i32 {
        if self.done != 0 || now <= 0 || now < self.last {
            return REJECT;
        }
        self.last = now;
        let bit = match code {
            DOWN => 1,
            UP => 2,
            _ => return REJECT,
        };
        match value {
            1 if self.pressed & bit == 0 && self.releasing == 0 => {
                if self.pressed == 0 {
                    self.started = now;
                } else if now - self.started <= 700 {
                    self.held = now;
                } else {
                    return REJECT;
                }
                self.pressed |= bit;
            }
            2 if self.pressed & bit != 0 => (),
            0 if self.pressed & bit != 0 && self.held != 0 => {
                if self.pressed == 3 {
                    if !(1500..=5000).contains(&(now - self.held)) {
                        return REJECT;
                    }
                    self.releasing = now;
                }
                self.pressed &= !bit;
                if self.pressed == 0 {
                    return if now - self.releasing <= 700 {
                        CONFIRM
                    } else {
                        REJECT
                    };
                }
            }
            _ => return REJECT,
        }
        WAIT
    }
}

// The hardware service holds one exclusive, zero-initialized record for
// its whole lifetime. A malformed or incomplete chord cannot be retried.
#[unsafe(no_mangle)]
pub extern "C" fn wcn_key(state: &mut Consent, time_ms: i64, code: u16, value: i32) -> i32 {
    let verdict = state.event(time_ms, code, value);
    if verdict != WAIT {
        state.done = 1;
    }
    verdict
}

// The caller has just rechecked MSS, QRTR, IPA, the platform binding,
// phy80211 and the down flags. Missing samples permanently stop the run.
#[derive(Default)]
#[repr(C)]
pub struct Down {
    last: i64,
    samples: u32,
    failed: u32,
}

#[unsafe(no_mangle)]
pub extern "C" fn wcn_down(state: &mut Down, elapsed: i64) -> i32 {
    if state.failed != 0
        || !(0..=300_000).contains(&elapsed)
        || if state.samples == 0 {
            elapsed != 0
        } else {
            !(10_000..=15_000).contains(&elapsed.saturating_sub(state.last))
        }
    {
        state.failed = 1;
        return REJECT;
    }
    state.last = elapsed;
    state.samples += 1;
    // Seven independent observations span at least one minute.
    i32::from(state.samples == 7)
}

/// Fixed-size snapshot collected by the monitoring process. Byte order for
/// IPv4 matches sockaddr_in and the little-endian ARM /proc/net/route file.
#[repr(C)]
pub struct LeaseSnapshot {
    address: [u8; 4],
    mask: [u8; 4],
    lease: [u8; 128],
    routes: [u8; 4096],
}

fn network_ready(snapshot: &LeaseSnapshot) -> Option<bool> {
    use core::net::Ipv4Addr;
    fn line(data: &[u8]) -> Option<&str> {
        core::str::from_utf8(&data[..data.iter().position(|b| *b == 0)?]).ok()
    }
    let mut parts = line(&snapshot.lease)?.split_ascii_whitespace();
    if parts.next()? != "wlan0" {
        return None;
    }
    let ip = parts.next()?.parse::<Ipv4Addr>().ok()?;
    let gateway = parts.next()?.parse::<Ipv4Addr>().ok()?;
    let mask = parts.next()?.parse::<Ipv4Addr>().ok()?;
    let bits = u32::from(mask);
    if parts.next().is_some()
        || ip.octets() != snapshot.address
        || mask.octets() != snapshot.mask
        || ip == gateway
        || ip.is_unspecified()
        || ip.is_loopback()
        || ip.is_link_local()
        || ip.is_multicast()
        || (u32::from(ip) ^ u32::from(gateway)) & bits != 0
        || !(1..=30).contains(&bits.leading_ones())
        || bits.leading_ones() != bits.count_ones()
    {
        return None;
    }
    let mut found = false;
    for row in line(&snapshot.routes)?.lines().skip(1) {
        let mut fields = row.split_ascii_whitespace();
        let iface = fields.next()?;
        let destination = fields.next()?;
        let next = fields.next()?;
        let flags = u32::from_str_radix(fields.next()?, 16).ok()?;
        if destination != "00000000" || fields.nth(3)? != "00000000" || flags & 1 == 0 {
            continue;
        }
        if found
            || iface != "wlan0"
            || flags & 3 != 3
            || u32::from_str_radix(next, 16).ok()? != u32::from_le_bytes(gateway.octets())
        {
            return None;
        }
        found = true;
    }
    Some(found)
}

#[unsafe(no_mangle)]
pub extern "C" fn wcn_lease(snapshot: &LeaseSnapshot) -> i32 {
    i32::from(network_ready(snapshot) == Some(true))
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    // SAFETY: terminate this service on an invariant failure.
    unsafe { abort() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bound_address_and_default_gateway_must_agree() {
        let mut value = LeaseSnapshot {
            address: [192, 0, 2, 10],
            mask: [255, 255, 255, 0],
            lease: [0; 128],
            routes: [0; 4096],
        };
        let lease = b"wlan0 192.0.2.10 192.0.2.1 255.255.255.0";
        value.lease[..lease.len()].copy_from_slice(lease);
        let route = b"Iface Destination Gateway Flags RefCnt Use Metric Mask\n";
        value.routes[..route.len()].copy_from_slice(route);
        assert_eq!(wcn_lease(&value), 0);
        let row = b"wlan0 00000000 010200C0 0003 0 0 0 00000000 0 0 0\n";
        value.routes[route.len()..route.len() + row.len()].copy_from_slice(row);
        assert_eq!(wcn_lease(&value), 1);
        value.address[3] += 1;
        assert_eq!(wcn_lease(&value), 0);
        value.address[3] -= 1;
        value.routes[route.len()] = b'x';
        assert_eq!(wcn_lease(&value), 0);
    }

    #[test]
    fn one_launch_after_continuous_binding() {
        for step in [10000, 10042, 15000] {
            let mut state = Down::default();
            for n in 0..12 {
                assert_eq!(wcn_down(&mut state, n * step), i32::from(n == 6));
            }
        }
        for elapsed in [-1, 0, 9999, 15001, i64::MAX] {
            let mut state = Down::default();
            assert_eq!(wcn_down(&mut state, 0), WAIT);
            assert_eq!(wcn_down(&mut state, elapsed), REJECT);
            assert_eq!(wcn_down(&mut state, 10000), REJECT);
        }
        assert_eq!(wcn_down(&mut Down::default(), 60000), REJECT);
    }

    #[test]
    fn physical_chord_only_once() {
        for (a, b) in [(UP, DOWN), (DOWN, UP)] {
            let mut state = Consent::default();
            for (time, key, value) in [(1, a, 1), (130, b, 1), (901, a, 2), (2030, b, 0)] {
                assert_eq!(wcn_key(&mut state, time, key, value), WAIT);
            }
            assert_eq!(wcn_key(&mut state, 2090, a, 0), CONFIRM);
            assert_eq!(wcn_key(&mut state, 3000, a, 1), REJECT);
        }
    }

    #[test]
    fn rejects_early_late_reordered_and_partial_input() {
        for (time, key, value) in [
            (100, UP, 1),
            (50, DOWN, 0),
            (199, UP, 0),
            (1650, DOWN, 0),
            (5300, UP, 0),
            (2050, 116, 1),
        ] {
            let mut state = Consent::default();
            assert_eq!(wcn_key(&mut state, 100, UP, 1), WAIT);
            assert_eq!(wcn_key(&mut state, 200, DOWN, 1), WAIT);
            assert_eq!(wcn_key(&mut state, time, key, value), REJECT);
            assert_eq!(wcn_key(&mut state, 2300, DOWN, 0), REJECT);
        }
    }
}
