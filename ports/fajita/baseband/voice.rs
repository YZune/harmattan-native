// SPDX-License-Identifier: GPL-2.0-or-later
//! QMI Voice v2. Only linked into the separate one-call RAM image.
//! No party numbers from the network are copied out of the receive buffer.
use crate::{
    Buffer, Channel, Io, Result,
    qmi::{self, Status},
    qrtr::{Address, Inventory},
    receive,
};

// Voice v2 Indication Register: call notifications for this client only.
const NOTIFY: [u8; 11] = [0, 0, 0, 3, 0, 4, 0, 0x13, 1, 0, 1];
const DIAL: [u8; 15] = [
    0, 0, 0, 0x20, 0, 8, 0, 1, 5, 0, b'1', b'0', b'0', b'8', b'6',
];
const LIST: [u8; 7] = [0, 0, 0, 0x2f, 0, 0, 0];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Call {
    id: u8,
    state: u8,
    kind: u8,
    direction: u8,
    mode: u8,
    multiparty: bool,
}

impl Call {
    fn state(self) -> &'static str {
        match self.state {
            1 => "originating",
            2 => "incoming",
            3 => "active",
            4 => "starting",
            5 => "alerting",
            6 => "held",
            7 => "waiting",
            8 => "disconnecting",
            9 => "ended",
            10 => "setup",
            11 => "pre-alerting",
            _ => "unknown",
        }
    }

    fn mode(self) -> &'static str {
        match self.mode {
            1 => "cdma",
            2 => "gsm",
            3 => "umts",
            4 => "lte",
            _ => "unknown",
        }
    }
}

// The only field needed from Get All Call Info is the array of
// (ID, state, type, direction, mode, multiparty, ALS) records.
fn calls(info: Option<&[u8]>) -> Result<impl Iterator<Item = Call> + '_> {
    let (&count, rows) = info.unwrap_or(&[0]).split_first().ok_or("voice-list")?;
    if rows.len() != count as usize * 7 {
        return Err("voice-list");
    }
    let mut seen = [false; 256];
    for r in rows.chunks_exact(7) {
        if core::mem::replace(&mut seen[r[0] as usize], true) {
            return Err("voice-duplicate");
        }
    }
    Ok(rows.chunks_exact(7).map(|r| Call {
        id: r[0],
        state: r[1],
        kind: r[2],
        direction: r[3],
        mode: r[4],
        multiparty: r[5] != 0,
    }))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Step {
    Notify,
    Idle,
    Dial,
    Observe,
    Hangup,
    Release,
}

pub struct Session {
    pub online: bool,
    observed: u8,
    peer: Option<Address>,
    step: Step,
    txn: u16,
    id: Option<u8>,
    last: Option<Call>,
    due: i64,
    deadline: i64,
    end_at: i64,
    active: bool,
    reason: Option<&'static str>,
}

impl Session {
    pub const fn new() -> Self {
        Self {
            online: false,
            observed: 0,
            peer: None,
            step: Step::Idle,
            txn: 0,
            id: None,
            last: None,
            due: 0,
            deadline: 0,
            end_at: 0,
            active: false,
            reason: None,
        }
    }

    pub fn observe(&mut self, status: &Status) {
        if matches!(status, Status::Network { cs: "attached", .. }) {
            self.observed |= 8;
        }
        self.observed |= qmi::eligible(status);
    }

    pub fn begin(&mut self, io: &mut impl Io, inventory: &Inventory, now: i64) -> Result<()> {
        if !self.online || self.observed != 15 || self.peer.is_some() {
            return Err("registration");
        }
        self.peer = Some(inventory.voice()?);
        self.send(io, Step::Notify, now)
    }

    fn send(&mut self, io: &mut impl Io, step: Step, now: i64) -> Result<()> {
        self.txn = self.txn.checked_add(1).ok_or("voice-txn")?;
        let bytes: &[u8] = match step {
            Step::Notify => &numbered(NOTIFY, self.txn),
            Step::Idle | Step::Observe | Step::Release => &numbered(LIST, self.txn),
            Step::Dial => &numbered(DIAL, self.txn),
            Step::Hangup => &control(0x21, self.id.ok_or("voice-id")?, self.txn),
        };
        io.send(Channel::Status, self.peer.ok_or("voice-peer")?, bytes)?;
        self.step = step;
        self.deadline = now + if step == Step::Dial { 15_000 } else { 5_000 };
        match step {
            Step::Dial => io.report(format_args!("VOICE dial=sent\n")),
            Step::Hangup => io.report(format_args!("VOICE hangup=sent\n")),
            _ => Ok(()),
        }
    }

    pub fn abort(&mut self, io: &mut impl Io, _: &Inventory) {
        if self.id.is_some() && self.step == Step::Observe {
            let _ = self.send(io, Step::Hangup, 0);
        }
    }

    fn released(&mut self, io: &mut impl Io) -> Result<bool> {
        self.id = None;
        io.close(Channel::Status);
        if let Some(reason) = self.reason {
            io.report(format_args!("VOICE end={reason}\n"))?;
        }
        io.report(format_args!("VOICE idle=after\n"))?;
        Ok(true)
    }

    pub fn poll(&mut self, io: &mut impl Io, _: &Inventory, now: i64) -> Result<bool> {
        if self.deadline == 0 {
            if now >= self.due {
                self.send(io, self.step, now)?;
            }
            return Ok(false);
        }
        if now >= self.deadline {
            return Err("voice-timeout");
        }
        let mut data = Buffer([0; 4097]);
        let Some(packet) = receive(io, self.peer.ok_or("voice-peer")?, &mut data)? else {
            return Ok(false);
        };
        // All Call Status indications may be interleaved. Confirm state with a
        // fresh, transaction-matched snapshot even when indications are absent.
        if packet.first() == Some(&4) {
            if let Some(id) = self.id {
                self.reason = self.reason.or_else(|| end_indication(packet, id));
            }
            return Ok(false);
        }
        let msg = match self.step {
            Step::Notify => 3,
            Step::Dial => 0x20,
            Step::Hangup => 0x21,
            _ => 0x2f,
        };
        let [lo, hi] = self.txn.to_le_bytes();
        let (error, fields) = qmi::decode(packet, &[0, lo, hi, msg, 0]).ok_or("voice-reply")?;
        if self.step == Step::Notify {
            // Optional on older modems. Always confirm the call list before dialing.
            io.report(format_args!(
                "VOICE notifications={}\n",
                if error == 0 { "enabled" } else { "unavailable" }
            ))?;
            self.send(io, Step::Idle, now)?;
            return Ok(false);
        }
        if error != 0 {
            io.report(format_args!("VOICE rejected={}\n", qmi::rejection(error)))?;
            if self.id.is_some() {
                return Err("voice-release");
            }
            io.close(Channel::Status);
            return Ok(true);
        }
        self.deadline = 0;
        let info = fields[0x10];
        match self.step {
            Step::Notify => return Err("voice-step"),
            Step::Idle => {
                if calls(info)?.any(|c| c.state != 9) {
                    return Err("voice-busy");
                }
                io.report(format_args!("VOICE idle=before\n"))?;
                self.send(io, Step::Dial, now)?;
            }
            Step::Dial => {
                let Some(&[id]) = info else {
                    return Err("voice-id");
                };
                self.id = Some(id);
                self.step = Step::Observe;
                // Leave time for a network fallback and the confirmed release
                // before the IMS PDN is torn down.
                self.end_at = (now + 45_000).min(174_000);
                io.report(format_args!("VOICE dial=accepted\n"))?;
                self.send(io, Step::Observe, now)?;
            }
            Step::Observe | Step::Release => {
                if let Some(id) = self.id {
                    self.reason = self.reason.or_else(|| end_reason(fields[0x18]?, id));
                }
                let Some(call) = calls(info)?.find(|c| Some(c.id) == self.id) else {
                    return self.released(io);
                };
                if call.direction != 1 || !matches!(call.kind, 0 | 2) {
                    self.id = None;
                    return Err("voice-unowned");
                }
                if self.last != Some(call) {
                    self.last = Some(call);
                    io.report(format_args!(
                        "VOICE state={} mode={} type={}\n",
                        call.state(),
                        call.mode(),
                        if call.kind == 2 { "ip" } else { "voice" }
                    ))?;
                }
                if call.state == 9 {
                    return self.released(io);
                }
                if self.step == Step::Observe {
                    if call.state == 3 && !self.active {
                        self.active = true;
                        self.end_at = self.end_at.min(now + 3000);
                    }
                    if now >= self.end_at {
                        self.send(io, Step::Hangup, now)?;
                        return Ok(false);
                    }
                } else if now >= self.end_at {
                    return Err("voice-release");
                }
                self.due = now + 300;
            }
            Step::Hangup => {
                if info.is_some_and(|v| v != self.id.as_slice()) {
                    return Err("voice-id");
                }
                io.report(format_args!("VOICE hangup=accepted\n"))?;
                self.step = Step::Release;
                self.end_at = now + 8000;
                self.due = now;
            }
        }
        Ok(false)
    }
}

// QMI Voice v2, All Call Status 0x14 / Get All Call Info 0x18.
// Decode only the reason for our own outgoing call. No remote numbers,
// modem strings or vendor-specific raw codes enter the report.
fn end_reason(field: &[u8], id: u8) -> Option<&'static str> {
    let (&count, bytes) = field.split_first()?;
    if bytes.len() != usize::from(count) * 3 {
        return None;
    }
    let mut matches = bytes.chunks_exact(3).filter(|v| v[0] == id);
    let rec = matches.next()?;
    if matches.next().is_some() {
        return None;
    }
    Some(match u16::from_le_bytes([rec[1], rec[2]]) {
        21 | 106 | 108 | 223 | 236 => "no-service",
        25 | 145 | 156 => "normal",
        29 => "local",
        146 => "busy",
        147 | 148 => "no-answer",
        144 | 149 | 167 => "rejected",
        157..=164 => "capacity",
        186 | 222 | 226 => "timer",
        225 | 228..=233 => "radio",
        304 => "ip-unavailable",
        305 => "ip-timeout",
        309 => "ip-forbidden",
        300..=316 => "ip-other",
        _ => "other",
    })
}
fn end_indication(pkt: &[u8], id: u8) -> Option<&'static str> {
    let (h, body) = pkt.split_at_checked(7)?;
    if h[0] != 4 || h[3..5] != [0x2e, 0] || u16::from_le_bytes([h[5], h[6]]) as usize != body.len()
    {
        return None;
    }
    let f = qmi::fields(body)?;
    let call = calls(f[1]).ok()?.find(|c| c.id == id)?;
    if call.direction != 1 || call.state != 9 || !matches!(call.kind, 0 | 2) {
        return None;
    }
    end_reason(f[0x14]?, id)
}

fn numbered<const N: usize>(mut packet: [u8; N], txn: u16) -> [u8; N] {
    packet[1..3].copy_from_slice(&txn.to_le_bytes());
    packet
}

fn control(message: u8, id: u8, txn: u16) -> [u8; 11] {
    numbered([0, 0, 0, message, 0, 4, 0, 1, 1, 0, id], txn)
}

/// Single incoming voice call. Only an explicit instance action produces
/// a command. There is no automatic answer path in the radio observer.
pub mod incoming {
    use super::{calls, control};
    use crate::Result;

    /// The original Ring manager creates /com/nokia/csd/call/1 through /7.
    /// Keep the generation with any queued action across modem ID reuse.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub struct Instance(u64);

    impl Instance {
        pub fn slot(self) -> u8 {
            (self.0 % 7) as u8 + 1
        }
    }

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Event {
        Coming(Instance),
        Active(Instance),
        Ended(Instance),
    }

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Action {
        Answer,
        Release,
    }

    #[derive(Default)]
    pub struct Line {
        next: u64,
        current: Option<Offer>,
    }

    struct Offer {
        instance: Instance,
        id: u8,
        active: bool,
        answered: bool,
        releasing: bool,
    }

    impl Line {
        /// Accept only the Call Information field from a validated Get All
        /// Call Info reply. Never retain remote names, numbers or subaddresses.
        pub fn observe(&mut self, info: Option<&[u8]>) -> Result<Option<Event>> {
            let previous = self.current.take();
            let mut live = calls(info)?.filter(|c| c.state != 9);
            let call = live.next().filter(|c| {
                live.next().is_none()
                    && c.direction == 2
                    && matches!(c.kind, 0 | 2)
                    && !c.multiparty
            });
            if let Some(mut offer) = previous {
                let instance = offer.instance;
                if let Some(c) = call.filter(|c| c.id == offer.id) {
                    if c.state == 2 && !offer.active {
                        self.current = Some(offer);
                        return Ok(None);
                    }
                    if c.state == 3 {
                        let changed = !offer.active;
                        offer.active = true;
                        self.current = Some(offer);
                        return Ok(changed.then_some(Event::Active(instance)));
                    }
                }
                return Ok(Some(Event::Ended(instance)));
            }
            let Some(c) = call.filter(|c| c.state == 2) else {
                return Ok(None);
            };
            let instance = Instance(self.next);
            self.next = self.next.checked_add(1).ok_or("voice-instance")?;
            self.current = Some(Offer {
                instance,
                id: c.id,
                active: false,
                answered: false,
                releasing: false,
            });
            Ok(Some(Event::Coming(instance)))
        }

        /// The CSD endpoint must authenticate the Ring client and capture
        /// the current instance when queuing its Answer() or Release().
        pub fn command(&mut self, target: Instance, action: Action, txn: u16) -> Option<[u8; 11]> {
            let offer = self.current.as_mut()?;
            if txn == 0 || target != offer.instance || offer.releasing {
                return None;
            }
            let code = match action {
                Action::Answer if !offer.active && !offer.answered => {
                    offer.answered = true;
                    0x22
                }
                Action::Answer => return None,
                Action::Release => {
                    offer.releasing = true;
                    0x21
                }
            };
            Some(control(code, offer.id, txn))
        }
    }
}

#[cfg(test)]
mod incoming_tests {
    use super::incoming::{Action::*, Event::*, Line};
    const OFFER: &[u8] = &[1, 42, 2, 2, 2, 4, 0, 0];

    #[test]
    fn only_an_explicit_action_for_this_offer_can_answer() {
        let mut line = Line::default();
        let Some(Coming(first)) = line.observe(Some(OFFER)).unwrap() else {
            panic!()
        };
        assert_eq!(first.slot(), 1);
        assert_eq!(line.observe(Some(OFFER)), Ok(None));
        assert_eq!(line.command(first, Answer, 0), None);
        assert_eq!(
            line.command(first, Answer, 0x1234),
            Some([0, 0x34, 0x12, 0x22, 0, 4, 0, 1, 1, 0, 42])
        );
        assert_eq!(line.command(first, Answer, 2), None);
        assert_eq!(
            line.observe(Some(&[1, 42, 3, 2, 2, 4, 0, 0])),
            Ok(Some(Active(first)))
        );
        assert_eq!(
            line.command(first, Release, 3),
            Some([0, 3, 0, 0x21, 0, 4, 0, 1, 1, 0, 42])
        );
        assert_eq!(line.command(first, Release, 4), None);
        assert_eq!(line.observe(None), Ok(Some(Ended(first))));
        for n in 0..7 {
            let Some(Coming(next)) = line.observe(Some(OFFER)).unwrap() else {
                panic!()
            };
            if n == 6 {
                assert_eq!(next.slot(), first.slot());
            }
            assert_eq!(line.command(first, Answer, 5), None);
            assert_eq!(line.command(first, Release, 6), None);
            assert!(line.command(next, Release, 7).is_some());
            assert_eq!(line.command(next, Answer, 8), None);
            assert_eq!(line.observe(Some(&[0])), Ok(Some(Ended(next))));
        }
    }

    #[test]
    fn no_answer_to_outgoing_waiting_group_or_lost_calls() {
        let mut line = Line::default();
        for list in [
            &[1, 5, 2, 0, 1, 2, 0, 0][..],
            &[1, 5, 7, 0, 2, 2, 0, 0],
            &[1, 5, 2, 0, 2, 2, 1, 0],
            &[2, 5, 2, 0, 2, 2, 0, 0, 6, 3, 2, 1, 4, 0, 0],
            &[1, 5, 2, 9, 2, 2, 0, 0],
        ] {
            assert_eq!(line.observe(Some(list)), Ok(None));
        }
        let Some(Coming(old)) = line.observe(Some(OFFER)).unwrap() else {
            panic!()
        };
        assert!(line.observe(Some(&[1])).is_err());
        assert_eq!(line.command(old, Answer, 2), None);
    }
}
