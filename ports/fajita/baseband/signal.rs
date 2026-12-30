// SPDX-License-Identifier: GPL-2.0-or-later
//! NAS Get Signal Info (libqmi 1.36). Only publish a measured serving
//! LTE RSRP. Other radios and sentinels must not become full bars.
use crate::qmi;
#[cfg(any(test, mobile, pr13_upstart))]
pub(super) const REQUEST: [u8; 7] = [0, 12, 0, 0x4f, 0, 0, 0];

#[cfg(any(test, mobile, pr13_upstart))]
pub(super) fn bars(reply: &[u8]) -> Option<u8> {
    let (0, fields) = qmi::decode(reply, &REQUEST)? else {
        return None;
    };
    let [_, _, lo, hi, _, _] = *fields[0x14]? else {
        return None;
    };
    // PR1.3 has five levels and no LTE scale. Use 10 dB intervals
    // with a weak-signal floor, leaving zero for unavailable readings.
    Some(match i16::from_le_bytes([lo, hi]) {
        -140..=-121 => 1,
        -120..=-111 => 2,
        -110..=-101 => 3,
        -100..=-91 => 4,
        -90..=-44 => 5,
        _ => return None,
    })
}

// Both the measured desktop and IMS diagnostic can use NAS to
// read the LTE voice domain even if IMSA rejects both status reads.
#[cfg(any(test, mobile, ims))]
pub(super) const SYSTEM: [u8; 7] = [0, 14, 0, 0x4d, 0, 0, 0];
#[cfg(any(test, mobile))]
const PREFERENCE: [u8; 7] = [0, 15, 0, 0x34, 0, 0, 0];

#[cfg(any(test, mobile, ims))]
fn numeric(value: Option<&[u8]>) -> Option<u32> {
    Some(u32::from_le_bytes(value?.try_into().ok()?))
}

#[cfg(any(test, mobile))]
fn preference(reply: &[u8]) -> Option<&'static str> {
    let (0, f) = qmi::decode(reply, &PREFERENCE)? else {
        return None;
    };
    Some(match numeric(f[0x20]) {
        Some(0) => "cs-only",
        Some(1) => "ps-only",
        Some(2) => "cs-preferred",
        Some(3) => "ps-preferred",
        _ => "unknown",
    })
}

#[cfg(any(test, mobile, ims))]
pub(super) fn voice_info(reply: &[u8]) -> Option<[&'static str; 4]> {
    let (0, f) = qmi::decode(reply, &SYSTEM)? else {
        return None;
    };
    let flag = |tag: usize| match f[tag] {
        Some([0]) => "no",
        Some([1]) => "yes",
        _ => "unknown",
    };
    let domain = match numeric(f[0x2a]) {
        Some(0) => "none",
        Some(1) => "ims",
        Some(2) => "cdma",
        Some(3) => "3gpp",
        _ => "unknown",
    };
    let gsm = match f[0x12] {
        Some([0, _, _]) => "none",
        Some([1 | 3, _, _]) => "limited",
        Some([2, _, _]) => "available",
        Some([4, _, _]) => "power-save",
        _ => "unknown",
    };
    Some([domain, flag(0x21), flag(0x29), gsm])
}

#[cfg(mobile)]
mod live {
    use super::*;
    use crate::{
        Buffer, Channel, Io,
        qrtr::{Inventory, NAS},
    };
    pub struct Monitor {
        next: i64,
        pending: bool,
        last: Option<u8>,
        query: [u8; 7],
        sampled: bool,
    }
    impl Monitor {
        pub const fn new() -> Self {
            Self {
                next: 0,
                pending: false,
                last: None,
                query: REQUEST,
                sampled: cfg!(mobile_live),
            }
        }
        pub fn poll(&mut self, io: &mut impl Io, inventory: &Inventory, now: i64) -> Option<u8> {
            // A separate short-lived client cannot consume a WDS reply.
            // A missing reading must never interrupt a functioning bearer.
            let port = Channel::Signal;
            if !self.pending {
                if now < self.next {
                    return None;
                }
                self.pending = inventory
                    .target(NAS)
                    .and_then(|peer| io.send(port, peer, &self.query))
                    .is_ok();
                if self.pending {
                    self.next = now + crate::TIMEOUT_MS;
                    return None;
                }
            }
            let mut buf = Buffer([0; 4097]);
            let reply = if self.pending {
                match io.receive(port, &mut buf.0) {
                    Ok(None) if now < self.next => return None,
                    Ok(Some((sender, n)))
                        if n <= 4096 && Some(sender) == inventory.target(NAS).ok() =>
                    {
                        Some(&buf.0[..n])
                    }
                    _ => None,
                }
            } else {
                None
            };
            self.pending = false;
            self.next = now;
            io.close(port);
            if self.query != REQUEST {
                if self.query == SYSTEM {
                    let [domain, lte, ims, gsm] =
                        reply.and_then(voice_info).unwrap_or(["unknown"; 4]);
                    let _ = io.report(format_args!(
                        "MOBILE domain={domain} lte={lte} ims={ims} gsm={gsm}\n"
                    ));
                    self.query = PREFERENCE;
                } else {
                    let pref = reply.and_then(preference).unwrap_or("unknown");
                    let _ = io.report(format_args!("MOBILE preference={pref}\n"));
                    self.query = REQUEST;
                    self.sampled = true;
                }
                return None;
            }
            if self.sampled {
                self.next += 5000;
            } else {
                self.query = SYSTEM;
            }
            let value = reply.and_then(bars).unwrap_or(0);
            (self.last.replace(value) != Some(value)).then_some(value)
        }
    }
}
#[cfg(mobile)]
pub use live::Monitor;

#[test]
fn measured_lte_only() {
    let mut reply = [
        2, 12, 0, 0x4f, 0, 16, 0, 2, 4, 0, 0, 0, 0, 0, 0x14, 6, 0, 180, 245, 0, 0, 0, 0,
    ];
    for (rsrp, level) in [
        (-141i16, None),
        (-140, Some(1)),
        (-121, Some(1)),
        (-120, Some(2)),
        (-110, Some(3)),
        (-100, Some(4)),
        (-90, Some(5)),
        (-44, Some(5)),
        (-43, None),
        (0, None),
        (i16::MAX, None),
    ] {
        reply[19..21].copy_from_slice(&rsrp.to_le_bytes());
        assert_eq!(bars(&reply), level);
    }
    reply[19..21].copy_from_slice(&(-87i16).to_le_bytes());
    for n in 0..reply.len() {
        assert_eq!(bars(&reply[..n]), None)
    }
    for (at, v) in [(1, 11), (3, 0x24), (14, 0x10), (15, 5), (10, 1)] {
        let mut bad = reply;
        bad[at] = v;
        assert_eq!(bars(&bad), None)
    }
}

#[test]
fn service_support_is_independent_of_preference() {
    let packet = [
        2, 14, 0, 0x4d, 0, 28, 0, 2, 4, 0, 0, 0, 0, 0, 0x12, 3, 0, 4, 2, 1, 0x21, 1, 0, 0, 0x29, 1,
        0, 1, 0x2a, 4, 0, 3, 0, 0, 0,
    ];
    assert_eq!(
        voice_info(&packet),
        Some(["3gpp", "no", "yes", "power-save"])
    );
    assert_eq!(preference(&packet), None);
    let pref = [
        2, 15, 0, 0x34, 0, 14, 0, 2, 4, 0, 0, 0, 0, 0, 0x20, 4, 0, 3, 0, 0, 0,
    ];
    assert_eq!(preference(&pref), Some("ps-preferred"));
    assert_eq!(voice_info(&pref), None);
}
