// SPDX-License-Identifier: GPL-2.0-or-later
//! Fixed QMI over QRTR (no QMUX envelope). Layouts checked against
//! libqmi data/qmi-service-{uim,nas,imsa,dms}.json. No generic sender.
use crate::qrtr::{IMSA, NAS, UIM};
use core::fmt::{self, Write};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Read {
    Card,
    Network,
    Registration,
    Services,
    ModeBefore,
    NetworkBefore,
    Mode,
    ModeLate,
    NetworkLate,
}

pub const READS: [Read; 4] = [
    Read::Card,
    Read::Network,
    Read::Registration,
    Read::Services,
];

impl Read {
    pub fn name(self) -> &'static str {
        match self {
            Self::ModeBefore => "dms_before",
            Self::NetworkBefore => "nas_before",
            Self::Mode => "dms",
            Self::ModeLate => "dms_late",
            Self::NetworkLate => "nas_late",
            Self::Card => "uim",
            Self::Network => "nas",
            Self::Registration => "registration",
            Self::Services => "services",
        }
    }

    pub fn service(self) -> u32 {
        match self {
            Self::Card => UIM,
            Self::Network | Self::NetworkBefore | Self::NetworkLate => NAS,
            Self::ModeBefore | Self::Mode | Self::ModeLate => crate::qrtr::DMS,
            Self::Registration | Self::Services => IMSA,
        }
    }

    // Fixed status requests, each with a distinct transaction,
    // no arguments and no indication registration or subscription binding.
    pub const fn packet(self) -> [u8; 7] {
        match self {
            // Get Operating Mode (0x002d) has no arguments.
            Self::ModeBefore => [0, 7, 0, 0x2d, 0, 0, 0],
            Self::NetworkBefore => [0, 8, 0, 0x24, 0, 0, 0],
            Self::Mode => [0, 9, 0, 0x2d, 0, 0, 0],
            Self::ModeLate => [0, 10, 0, 0x2d, 0, 0, 0],
            Self::NetworkLate => [0, 11, 0, 0x24, 0, 0, 0],
            Self::Card => [0, 1, 0, 0x2f, 0, 0, 0],
            Self::Network => [0, 2, 0, 0x24, 0, 0, 0],
            Self::Registration => [0, 3, 0, 0x20, 0, 0, 0],
            Self::Services => [0, 4, 0, 0x21, 0, 0, 0],
        }
    }

    pub fn response(self, packet: &[u8]) -> Option<Status> {
        let (error, fields) = decode(packet, &self.packet())?;
        if error != 0 {
            return Some(Status::Rejected(rejection(error)));
        }
        // Never retain a slice from the reply. In particular, skip all
        // application IDs, location, PLMN, names and diagnostic strings.
        let tech = |tag: usize| value(fields[tag], &["wlan", "wwan", "iwlan"]);
        match self {
            Self::Card => cards(fields[0x10]?, |_, _, _, _| {}),
            Self::ModeBefore | Self::Mode | Self::ModeLate => operating_mode(&fields),
            Self::Network | Self::NetworkBefore | Self::NetworkLate => {
                network(fields[1]?, fields[0x10], fields[0x12], fields[0x27])
            }
            Self::Registration => Some(Status::Ims {
                state: value(
                    fields[0x12],
                    &["unregistered", "registering", "registered", "limited"],
                )?,
                access: tech(0x14)?,
            }),
            Self::Services => {
                let service =
                    |tag: usize| value(fields[tag], &["unavailable", "limited", "available"]);
                Some(Status::Services {
                    sms: service(0x10)?,
                    voice: service(0x11)?,
                    sms_access: tech(0x13)?,
                    voice_access: tech(0x14)?,
                })
            }
        }
    }
}

pub(super) const FIELD_COUNT: usize = 0x2f;
pub(super) type Fields<'a> = [Option<&'a [u8]>; FIELD_COUNT];

pub(super) fn decode<'a>(packet: &'a [u8], request: &[u8]) -> Option<(u16, Fields<'a>)> {
    let (header, mut data) = packet.split_at_checked(7)?;
    if header[0] != 2 || header[1..5] != request[1..5] || word(&header[5..])? as usize != data.len()
    {
        return None;
    }
    let mut seen = [false; 256];
    let mut result = None;
    let mut fields = [None; FIELD_COUNT];
    while !data.is_empty() {
        let (h, tail) = data.split_at_checked(3)?;
        let (field, rest) = tail.split_at_checked(word(&h[1..])? as usize)?;
        data = rest;
        let tag = h[0] as usize;
        if core::mem::replace(&mut seen[tag], true) {
            return None;
        }
        if tag == 2 {
            result = match field {
                [0, 0, 0, 0] => Some(0),
                [1, 0, a, b] if a | b != 0 => Some(u16::from_le_bytes([*a, *b])),
                _ => return None,
            };
        } else if let Some(entry) = fields.get_mut(tag) {
            *entry = Some(field);
        }
    }
    let error = result?;
    Some((error, fields))
}

#[cfg(any(test, activation))]
pub mod activation {
    use super::*;

    pub const INSPECT: [u8; 7] = [0, 5, 0, 0x2f, 0, 0, 0];
    // UIM Change Provisioning Session. Primary GW only, activate only,
    // first logical card (one-based in TLV 0x10). No slot switch.
    const PREFIX: [u8; 17] = [0, 6, 0, 0x38, 0, 0, 0, 1, 2, 0, 0, 1, 0x10, 0, 0, 1, 0];

    pub fn inspect(packet: &[u8]) -> Option<(Status, Option<&[u8]>)> {
        let (error, fields) = decode(packet, &INSPECT)?;
        if error != 0 {
            return Some((Status::Rejected(rejection(error)), None));
        }
        let mut count = 0;
        let mut candidate = None;
        let status = cards(fields[0x10]?, |slot, app, aid, pins| {
            count += 1;
            if slot == 0
                && app[0] == 2
                && app[1] == 1
                && matches!(app[2], 0 | 2)
                && pins[0] <= 1
                && pins[1] <= 3
                && (5..=16).contains(&aid.len())
            {
                candidate = Some(aid);
            }
        })?;
        // Only a single detected USIM and no existing primary or secondary
        // GW session. Ignore a second reader with no reset response.
        if count != 1
            || !matches!(
                status,
                Status::Cards {
                    states: ["initializing", "" | "absent" | "error-no-atr"],
                    gw: ["none", "none"]
                }
            )
        {
            candidate = None;
        }
        Some((status, candidate))
    }

    pub fn request<'a>(aid: &[u8], buf: &'a mut [u8; 33]) -> Option<&'a [u8]> {
        if !(5..=16).contains(&aid.len()) {
            return None;
        }
        let bytes = &mut buf[..PREFIX.len() + aid.len()];
        bytes[..PREFIX.len()].copy_from_slice(&PREFIX);
        bytes[5] = 10 + aid.len() as u8;
        bytes[13] = 2 + aid.len() as u8;
        bytes[16] = aid.len() as u8;
        bytes[PREFIX.len()..].copy_from_slice(aid);
        Some(bytes)
    }

    pub fn result(packet: &[u8]) -> Option<Label> {
        let (error, _) = decode(packet, &PREFIX)?;
        Some(if error == 0 {
            "accepted"
        } else {
            rejection(error)
        })
    }
}

#[cfg(any(test, online))]
pub mod online {
    use super::*;

    pub const CHECK: [u8; 7] = [0, 12, 0, 0x2f, 0, 0, 0];
    // DMS Set Operating Mode, one unsigned byte in TLV 1. Only ONLINE.
    pub const REQUEST: [u8; 11] = [0, 13, 0, 0x2e, 0, 4, 0, 1, 1, 0, 0];

    pub fn check(packet: &[u8]) -> Option<(Status, bool)> {
        let (error, fields) = decode(packet, &CHECK)?;
        if error != 0 {
            return Some((Status::Rejected(rejection(error)), false));
        }
        let mut usims = 0;
        let mut candidates = 0;
        let status = cards(fields[0x10]?, |slot, app, _, _| {
            candidates += 1;
            if slot == 0 && app[0] == 2 {
                usims += 1;
            }
        })?;
        let ready = candidates == 1
            && usims == 1
            && matches!(
                status,
                Status::Cards {
                    states: ["ready", "" | "absent" | "error-no-atr"],
                    gw: ["first", "none"],
                }
            );
        Some((status, ready))
    }

    pub fn result(packet: &[u8]) -> Option<Label> {
        let (error, _) = decode(packet, &REQUEST)?;
        Some(if error == 0 {
            "accepted"
        } else {
            rejection(error)
        })
    }
}

fn word(field: &[u8]) -> Option<u16> {
    Some(u16::from_le_bytes(field.try_into().ok()?))
}

type Label = &'static str;

// Only fixed classes from QmiProtocolError. In particular, never forward
// modem-supplied IMS text, a SIP response or an arbitrary numeric value.
pub(super) fn rejection(code: u16) -> Label {
    match code {
        1 => "malformed",
        3 => "internal",
        7 => "invalid-client",
        13 => "no-network",
        14 => "call-failed",
        16 => "not-provisioned",
        17 => "missing-argument",
        23 => "device-in-use",
        24 => "network-unsupported",
        25 => "device-unsupported",
        31 => "invalid-service",
        34 => "authentication-failed",
        11 | 12 | 35 | 36 | 104..=107 => "pin-restricted",
        37 => "uim-uninitialized",
        46 => "general",
        48 => "invalid-argument",
        50 => "no-entry",
        52 => "device-not-ready",
        53 => "network-not-ready",
        65 => "session-inactive",
        66 => "session-invalid",
        67 => "session-ownership",
        69 => "disabled",
        70 => "invalid-operation",
        71 => "invalid-command",
        74 => "information-unavailable",
        81 => "extended-internal",
        82 => "access-denied",
        90 => "incompatible-state",
        93 => "no-radio",
        94 => "not-supported",
        95 => "no-subscription",
        100 => "invalid-session-type",
        102 => "no-sim",
        115 => "no-permission",
        116 => "too-soon",
        117 => "time-not-acquired",
        118 => "operation-in-progress",
        _ => "other",
    }
}

// QmiUimCardError is meaningful only for a card in the error state.
// No ATR or possible removal does not prove that the slot is empty.
fn card_error(code: u8) -> Label {
    match code {
        0 => "error-unknown",
        1 => "error-power-down",
        2 => "error-poll",
        3 => "error-no-atr",
        4 => "error-voltage-mismatch",
        5 => "error-parity",
        6 => "error-possibly-removed",
        7 => "error-technical",
        _ => "error-other",
    }
}

fn value(field: Option<&[u8]>, names: &[Label]) -> Option<Label> {
    let Some(field) = field else {
        return Some("unknown");
    };
    let n = u32::from_le_bytes(field.try_into().ok()?);
    Some(names.get(n as usize).copied().unwrap_or("unknown"))
}

#[derive(Debug, PartialEq, Eq)]
pub enum Status {
    Rejected(Label),
    Mode {
        mode: Label,
        restricted: Label,
        reasons: Option<u16>,
    },
    Cards {
        states: [Label; 2],
        gw: [Label; 2],
    },
    Network {
        state: Label,
        cs: Label,
        ps: Label,
        radio: Label,
        roaming: Label,
        cmcc: Option<Label>,
    },
    Ims {
        state: Label,
        access: Label,
    },
    Services {
        sms: Label,
        voice: Label,
        sms_access: Label,
        voice_access: Label,
    },
}

#[cfg(any(test, data, voice, ims))]
pub(super) fn eligible(s: &Status) -> u8 {
    match s {
        Status::Mode {
            mode: "online",
            restricted: "unknown" | "no",
            reasons: None | Some(0),
        } => 1,
        Status::Cards {
            states: ["ready", "" | "absent" | "error-no-atr"],
            gw: ["first", "none"],
        } => 2,
        Status::Network {
            state: "registered",
            ps: "attached",
            radio: "lte",
            roaming: "no",
            cmcc: Some("matched"),
            ..
        } => 4,
        _ => 0,
    }
}

// Offline reason is conditional on OFFLINE. A missing restriction TLV
// is distinct from an explicit "not restricted".
fn operating_mode(fields: &Fields<'_>) -> Option<Status> {
    let &[raw] = fields[1]? else { return None };
    let mode = match raw {
        0 => "online",
        1 => "low-power",
        2 => "factory-test",
        3 => "offline",
        4 => "reset",
        5 => "shutting-down",
        6 => "persistent-low-power",
        7 => "mode-only-low-power",
        _ => "unknown",
    };
    let restricted = match fields[0x11] {
        None => "unknown",
        Some([0]) => "no",
        Some([1]) => "yes",
        _ => return None,
    };
    let reasons = match fields[0x10] {
        Some(bytes) => {
            let bits = word(bytes)?;
            (raw == 3).then_some(bits)
        }
        None => None,
    };
    Some(Status::Mode {
        mode,
        restricted,
        reasons,
    })
}

fn locked(state: Label) -> bool {
    matches!(
        state,
        "pin" | "puk" | "blocked" | "personalized" | "illegal"
    )
}

impl Status {
    pub fn locked(&self) -> bool {
        matches!(self, Self::Cards { states, .. } if states.iter().copied().any(locked))
            || matches!(self, Self::Rejected("pin-restricted"))
    }

    pub fn voltage_mismatch(&self) -> bool {
        matches!(self, Self::Cards { states, .. } if states.contains(&"error-voltage-mismatch"))
    }
}

impl fmt::Display for Status {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Mode {
                mode,
                restricted,
                reasons,
            } => {
                write!(out, "ok mode={mode} restricted={restricted} reason=")?;
                match reasons {
                    None => out.write_str("unknown"),
                    Some(0) => out.write_str("none"),
                    Some(bits) => {
                        let mut separator = "";
                        for (mask, name) in [
                            (1, "host-image"),
                            (2, "pri-image"),
                            (4, "pri-version"),
                            (8, "memory-full"),
                            (0xfff0, "other"),
                        ] {
                            if bits & mask != 0 {
                                out.write_str(separator)?;
                                out.write_str(name)?;
                                separator = ",";
                            }
                        }
                        Ok(())
                    }
                }
            }
            Self::Rejected(reason) => write!(out, "rejected cause={reason}"),
            Self::Cards { states, gw } => {
                write!(out, "ok cards={}", states[0])?;
                if !states[1].is_empty() {
                    out.write_char(',')?;
                    out.write_str(states[1])?;
                }
                write!(out, " gw_primary={} gw_secondary={}", gw[0], gw[1])
            }
            Self::Network {
                state,
                cs,
                ps,
                radio,
                roaming,
                cmcc,
            } => {
                write!(
                    out,
                    "ok state={state} cs={cs} ps={ps} radio={radio} roaming={roaming}"
                )?;
                if let Some(result) = cmcc {
                    write!(out, " cmcc={result}")?;
                }
                Ok(())
            }
            Self::Ims { state, access } => write!(out, "ok state={state} access={access}"),
            Self::Services {
                sms,
                voice,
                sms_access,
                voice_access,
            } => write!(
                out,
                "ok sms={sms} voice={voice} sms_access={sms_access} voice_access={voice_access}"
            ),
        }
    }
}

fn cards<'a>(
    data: &'a [u8],
    mut visit: impl FnMut(usize, &[u8], &'a [u8], &[u8]),
) -> Option<Status> {
    // Four GW/1x provisioning indices precede the logical card array.
    // Do not associate a default NAS client with a physical SIM slot.
    let (header, mut rest) = data.split_at_checked(9)?;
    // GW primary and secondary each encode a zero-based logical card
    // in the high byte and its application in the low byte. The two 1x
    // indices never select a 3GPP application. Keep only resolved labels.
    let indices = [word(&header[0..2])?, word(&header[4..6])?];
    let mut gw = indices.map(|n| if n == u16::MAX { "none" } else { "unresolved" });
    let mut states = ["", ""];
    let count = header[8] as usize;
    if count == 0 {
        states[0] = "unknown";
    }
    for (slot, state) in states.get_mut(..count)?.iter_mut().enumerate() {
        let (card, tail) = rest.split_at_checked(6)?;
        rest = tail;
        *state = match card[0] {
            0 => "absent",
            1 => "present",
            2 => card_error(card[4]),
            _ => "unknown",
        };
        let mut found = false;
        for index in 0..card[5] {
            let (app, tail) = rest.split_at_checked(7)?;
            let (aid, tail) = tail.split_at_checked(app[6] as usize)?;
            let (pins, next) = tail.split_at_checked(7)?;
            rest = next;
            if card[0] != 1 {
                continue;
            }
            // UPIN can replace PIN1. PIN2 protects separate operations
            // which this observer never issues.
            let pin = if pins[0] == 1 { card[1] } else { pins[1] };
            let app_state = match (app[1], pin) {
                (6, _) => "illegal",
                (_, 5) => "blocked",
                (3 | 5, _) | (_, 4) => "puk",
                (2, _) | (_, 1) => "pin",
                (4, _) => "personalized",
                _ if matches!(app[2], 3..=5) => "personalized",
                (7, 2 | 3) if pins[0] <= 1 && matches!(app[2], 0 | 2) => "ready",
                (1, _) => "initializing",
                _ => "unknown",
            };
            // Only SIM and USIM can establish readiness. Respect a
            // restriction on any application, including an ISIM.
            if matches!(app[0], 1 | 2) {
                visit(slot, app, aid, pins);
                for (session, selector) in gw.iter_mut().zip(indices) {
                    if selector == u16::from_be_bytes([slot as u8, index]) {
                        *session = ["first", "second"][slot];
                    }
                }
            } else if !locked(app_state) {
                continue;
            }
            if !found || locked(app_state) {
                *state = app_state;
            } else if !locked(*state) && *state != app_state {
                *state = "unknown";
            }
            found = true;
        }
    }
    rest.is_empty().then_some(Status::Cards { states, gw })
}

// In-place check of the serving network in the existing NAS reply. Never
// report the numbers or the description, or infer the subscription owner.
// AOSP TelephonyProvider, carrier ID 1435, two-digit MNC entries only.
fn serving_cmcc(plmn: Option<&[u8]>, pcs: Option<&[u8]>) -> Option<Label> {
    let (codes, description) = plmn?.split_at_checked(4)?;
    let (&size, text) = description.split_first()?;
    if size as usize != text.len()
        || word(&codes[..2])? != 460
        || !matches!(word(&codes[2..])?, 0 | 2 | 4 | 7 | 8)
    {
        return None;
    }
    match pcs {
        // Without TLV 0x27 a third digit could have been lost.
        None => Some("possible"),
        Some(field) if field.len() == 5 && &field[..4] == codes && field[4] == 0 => Some("matched"),
        _ => None,
    }
}

fn network(
    data: &[u8],
    roam: Option<&[u8]>,
    plmn: Option<&[u8]>,
    pcs: Option<&[u8]>,
) -> Option<Status> {
    let (h, rat) = data.split_at_checked(5)?;
    if h[4] as usize != rat.len() {
        return None;
    }
    let attach = |v| match v {
        1 => "attached",
        2 => "detached",
        _ => "unknown",
    };
    Some(Status::Network {
        // An old PLMN may still be present during a search or denial.
        cmcc: if h[0] == 1 && h[3] == 2 {
            serving_cmcc(plmn, pcs)
        } else {
            None
        },
        state: match h[0] {
            0 => "unregistered",
            1 => "registered",
            2 => "searching",
            3 => "denied",
            _ => "unknown",
        },
        cs: attach(h[1]),
        ps: attach(h[2]),
        radio: match rat {
            [] | [0xff] => "unknown",
            [0] => "none",
            [4] => "gsm",
            [5] => "umts",
            [8] => "lte",
            [9] => "tdscdma",
            [_] => "other",
            _ => "multiple",
        },
        roaming: match roam {
            Some([0]) => "yes",
            Some([1]) => "no",
            Some([_]) | None => "unknown",
            _ => return None,
        },
    })
}
