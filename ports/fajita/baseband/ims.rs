// SPDX-License-Identifier: GPL-2.0-or-later
//! IMSDCM for a single modem-requested IMS IPv6 PDN. Layouts follow
//! libqmi's imsdcm, imsa and ims services and 81voltd's imsd.qmi.
//! Never export the address, profile, transaction, sequence or peer.
use crate::{
    Buffer, Result,
    data::Op,
    qmi::{self, Read},
};
use core::{fmt::Write, net::Ipv6Addr};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Start {
    sequence: [u8; 4],
    profile: Option<u8>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Action {
    Open(Start),
    Close,
    V4,
    Other,
    Auxiliary,
}

fn action(packet: &[u8]) -> Result<Action> {
    let (h, mut rest) = packet.split_at_checked(7).ok_or("ims-header")?;
    if h[0] != 0 || u16::from_le_bytes([h[5], h[6]]) as usize != rest.len() {
        return Err("ims-header");
    }
    let id = u16::from_le_bytes([h[3], h[4]]);
    if !matches!(id, 0x20 | 0x21) {
        return Ok(Action::Auxiliary);
    }
    let mut fields = [None; 0x14];
    while !rest.is_empty() {
        let (head, body) = rest.split_at_checked(3).ok_or("ims-field")?;
        let (v, tail) = body
            .split_at_checked(u16::from_le_bytes([head[1], head[2]]) as usize)
            .ok_or("ims-field")?;
        rest = tail;
        if let Some(entry) = fields.get_mut(head[0] as usize) {
            if entry.replace(v).is_some() {
                return Err("ims-duplicate");
            }
        }
    }
    let global = &[1, 0, 0, 0][..];
    if id == 0x21 {
        return Ok(
            if fields[1] == Some(&[PDP][..]) && fields[0x10] == Some(global) {
                Action::Close
            } else {
                Action::Other
            },
        );
    }
    // Global instance is not a subscription. Require an unambiguous
    // ready primary USIM independently before any WDS operation.
    let Some([3, apn @ ..]) = fields[1] else {
        return Ok(Action::Other);
    };
    let Some(sequence) = fields[0x10].and_then(|v| v.try_into().ok()) else {
        return Ok(Action::Other);
    };
    if apn.len() != 19
        || !apn[..3].eq_ignore_ascii_case(b"ims")
        || apn[3..7] != [0; 4]
        || !matches!(&apn[7..11], [1 | 2, 0, 0, 0])
        || fields[0x13] != Some(global)
        || fields[0x11].is_some_and(|v| v != [0; 4])
        || fields[0x12].is_some_and(|v| v != global)
    {
        return Ok(Action::Other);
    }
    let profile = match u16::from_le_bytes([apn[15], apn[16]]) {
        1..=254 => Some(apn[15]),
        0 | 0xffff => None,
        _ => return Ok(Action::Other),
    };
    Ok(match &apn[11..15] {
        [1, 0, 0, 0] => Action::Open(Start { sequence, profile }),
        [0, 0, 0, 0] => Action::V4,
        _ => Action::Other,
    })
}

const PDP: u8 = 1;
struct Message(Buffer<96>, usize);
impl Message {
    fn result(header: [u8; 4], error: u8) -> Self {
        let mut m = Self(Buffer([0; 96]), 7);
        m.0.0[0] = 2;
        m.0.0[1..5].copy_from_slice(&header);
        m.tlv(2, &[u8::from(error != 0), 0, error, 0]);
        m
    }
    fn tlv(&mut self, tag: u8, v: &[u8]) {
        let i = self.1;
        self.1 += 3 + v.len();
        self.0.0[i..i + 3].copy_from_slice(&[tag, v.len() as u8, 0]);
        self.0.0[i + 3..self.1].copy_from_slice(v);
        self.0.0[5] = (self.1 - 7) as u8;
    }
    fn packet(&self) -> &[u8] {
        &self.0.0[..self.1]
    }
    fn activated(header: [u8; 4], start: Start, ip: Option<Ipv6Addr>) -> Self {
        let mut m = Self::result(header, 0);
        if let Some(ip) = ip {
            m.0.0[..3].copy_from_slice(&[4, 0, 0]);
            m.tlv(1, &[PDP]);
            m.tlv(0x10, &start.sequence);
            let mut text = IpText(Buffer([0; 44]), 5);
            text.0.0[0] = 1;
            write!(text, "{ip}").expect("IPv6 fits in 39 characters");
            text.0.0[4] = (text.1 - 5) as u8;
            m.tlv(0x11, &text.0.0[..text.1]);
        } else {
            m.tlv(0x10, &[PDP]);
            m.tlv(0x11, &start.sequence);
        }
        m.tlv(0x12, &1u32.to_le_bytes());
        m
    }
    fn closed(header: [u8; 4]) -> Self {
        let mut m = Self::result(header, 0);
        m.tlv(0x10, &[PDP]);
        m.tlv(0x11, &1u32.to_le_bytes());
        m
    }
}
struct IpText(Buffer<44>, usize);
impl Write for IpText {
    fn write_str(&mut self, s: &str) -> core::fmt::Result {
        let end = self.1 + s.len();
        self.0
            .0
            .get_mut(self.1..end)
            .ok_or(core::fmt::Error)?
            .copy_from_slice(s.as_bytes());
        self.1 = end;
        Ok(())
    }
}

fn address(f: &qmi::Fields<'_>) -> Option<Ipv6Addr> {
    if f[0x2b].is_some_and(|v| v != [6]) {
        return None;
    }
    let [bytes @ .., 1..=128] = f[0x25]? else {
        return None;
    };
    let ip = Ipv6Addr::from(<[u8; 16]>::try_from(bytes).ok()?);
    (ip.segments()[0] & 0xe000 == 0x2000 || ip.is_unique_local()).then_some(ip)
}

// IMS binding is scoped to this QRTR client. Request the default (zero)
// explicitly. A successful Get Bind only confirms the echoed value, never
// a SIM slot, network registration or voice availability. No IMS Set or NV change.
const DEFAULT_BINDING: u8 = 0;
const BIND: &[u8] = &[
    0,
    21,
    0,
    0x33,
    0,
    7,
    0,
    0x10,
    4,
    0,
    DEFAULT_BINDING,
    0,
    0,
    0,
];
const GET_BIND: &[u8] = &[0, 22, 0, 0x34, 0, 0, 0];
const SETTINGS_BIND: &[u8] = &[0, 23, 0, 0x98, 0, 7, 0, 1, 4, 0, DEFAULT_BINDING, 0, 0, 0];
const ENABLED: &[u8] = &[0, 24, 0, 0x90, 0, 0, 0];
const QUERIES: [(&str, &[u8]); 6] = [
    ("bind", BIND),
    ("binding", GET_BIND),
    ("registration", &Read::Registration.packet()),
    ("services", &Read::Services.packet()),
    ("settings-bind", SETTINGS_BIND),
    ("settings", ENABLED),
];
fn enabled(field: Option<&[u8]>) -> &'static str {
    match field {
        Some([1]) => "yes",
        Some([0]) => "no",
        _ => "unknown",
    }
}
// WDS current settings. Report presence only. In particular, do not
// format, export or contact any of the returned P-CSCF servers.
fn servers(field: Option<&[u8]>, width: usize) -> &'static str {
    match field {
        Some([0]) => "no",
        Some([n, bytes @ ..])
            if *n > 0
                && bytes.len() == usize::from(*n) * width
                && bytes.chunks_exact(width).any(|a| a.iter().any(|b| *b != 0)) =>
        {
            "yes"
        }
        _ => "unknown",
    }
}
fn code_class(field: Option<&[u8]>) -> &'static str {
    match field {
        Some([a, b]) => match u16::from_le_bytes([*a, *b]) {
            0 => "zero",
            100..=199 => "1xx",
            200..=299 => "2xx",
            300..=399 => "3xx",
            400..=499 => "4xx",
            500..=599 => "5xx",
            600..=699 => "6xx",
            _ => "other",
        },
        _ => "absent",
    }
}
fn format_ok(fields: &qmi::Fields<'_>) -> bool {
    use crate::data::number;
    number(fields[0x11]) == Some(2)
        && number(fields[0x12]) == Some(8)
        && number(fields[0x13]) == Some(8)
}
// WDS Get Packet Service Status and Get Packet Statistics on the same
// IPv6 client as Start Network. These are bearer counters, not SIP traces.
// Each transaction is unique, including after a delayed response.
const FLOW_MS: [i64; 6] = [0, 4_000, 14_000, 34_000, 74_000, 115_000];

fn flow_request(index: usize, stats: bool) -> [u8; 14] {
    let txn = 40 + index as u8 * 2 + u8::from(stats);
    [
        0,
        txn,
        0,
        if stats { 0x24 } else { 0x22 },
        0,
        if stats { 7 } else { 0 },
        0,
        1,
        4,
        0,
        0xcf,
        3,
        0,
        0,
    ]
}

fn connection(field: Option<&[u8]>) -> &'static str {
    match field {
        Some([1]) => "down",
        Some([2]) => "up",
        Some([3]) => "suspended",
        Some([4]) => "authenticating",
        _ => "unknown",
    }
}

#[derive(Clone, Copy, Default)]
struct Counts([Option<u64>; 8]);
impl Counts {
    fn parse(f: &qmi::Fields<'_>) -> Self {
        let small = |i: usize| {
            crate::data::number(f[i])
                .filter(|&n| n != u32::MAX)
                .map(u64::from)
        };
        let large = |i: usize| {
            f[i].and_then(|v| v.try_into().ok())
                .map(u64::from_le_bytes)
                .filter(|&n| n != u64::MAX)
        };
        Self([
            small(0x10),
            small(0x11),
            large(0x19),
            large(0x1a),
            small(0x12),
            small(0x13),
            small(0x1d),
            small(0x1e),
        ])
    }
    fn change(&self, previous: Option<&Self>, i: usize) -> &'static str {
        let Some(n) = self.0[i] else { return "unknown" };
        match previous.and_then(|old| old.0[i]) {
            Some(p) if n < p => "reset",
            Some(p) if n > p => "grew",
            Some(_) => "same",
            None if n > 0 => "nonzero",
            None => "zero",
        }
    }
}

#[cfg(ims)]
struct Traffic {
    since: i64,
    index: usize,
    stats: bool,
    pending: bool,
    expires: i64,
    state: &'static str,
    last: Option<Counts>,
}
#[cfg(ims)]
impl Traffic {
    const fn new() -> Self {
        Self {
            since: 0,
            index: 0,
            stats: false,
            pending: false,
            expires: 0,
            state: "unknown",
            last: None,
        }
    }
    fn sample(
        &mut self,
        io: &mut impl crate::Io,
        peer: crate::Address,
        now: i64,
        buf: &mut crate::Buffer<4097>,
    ) -> Result<()> {
        use crate::Channel::Bearer;
        let Some(&offset) = FLOW_MS.get(self.index) else {
            return Ok(());
        };
        let request = flow_request(self.index, self.stats);
        if !self.pending {
            if now < self.since + offset || now >= 184_000 {
                return Ok(());
            }
            io.send(Bearer, peer, &request[..if self.stats { 14 } else { 7 }])?;
            self.pending = true;
            self.expires = now + 2500;
            return Ok(());
        }
        let mut counts = None;
        let mut outcome = "timeout";
        if let Some(packet) = live::read(io, Bearer, peer, buf)? {
            if delayed_flow(packet, request[1]) {
                return Ok(());
            }
            let (err, f) = qmi::decode(packet, &request).ok_or("ims-flow")?;
            if err == 0 {
                if self.stats {
                    counts = Some(Counts::parse(&f));
                } else {
                    self.state = connection(f[1]);
                }
                outcome = "ok";
            } else {
                outcome = qmi::rejection(err);
            }
        } else if now < self.expires {
            return Ok(());
        }
        self.pending = false;
        if !self.stats {
            self.stats = true;
            return Ok(());
        }
        let next = counts.unwrap_or_default();
        let at = |i| next.change(self.last.as_ref(), i);
        io.report(format_args!("IMSD flow={} status={outcome} tx={} rx={} txb={} rxb={} txerr={} rxerr={} txdrop={} rxdrop={}\n",
            self.state,at(0),at(1),at(2),at(3),at(4),at(5),at(6),at(7)))?;
        self.last = counts;
        self.index += 1;
        self.stats = false;
        self.state = "unknown";
        Ok(())
    }
}

// A stop request takes precedence over a pending statistics reply.
fn delayed_flow(packet: &[u8], before: u8) -> bool {
    matches!(packet,[2,txn,0,op,0,_,_,..] if (40..before).contains(txn)
        && *txn<40+2*FLOW_MS.len() as u8 && *op==if txn%2==0{0x22}else{0x24})
}
#[cfg(ims)]
pub use live::Observer;

#[cfg(ims)]
mod live {
    use super::*;
    use crate::{
        Channel, Io,
        data::number,
        qrtr::{Address, IMSA, Inventory, NAS},
    };
    const SAMPLES: [i64; 4] = [75_000, 105_000, 145_000, 180_000];
    const PORT: Channel = Channel::Ims;
    const SERVICE: u32 = 770;
    const CHECK: [Read; 3] = [Read::Mode, Read::Card, Read::Network];
    #[derive(Clone, Copy, PartialEq, Eq)]
    enum Phase {
        Idle,
        Guard(usize),
        Wds(Op),
        Active,
        Done,
    }
    struct Owner {
        peer: Address,
        header: [u8; 4],
        start: Start,
    }
    pub struct Observer {
        running: bool,
        confirmed: bool,
        pub online: bool,
        #[cfg(daily)]
        pub registered: bool,
        #[cfg(daily)]
        pub formatted: bool,
        #[cfg(daily)]
        pub data_formatting: bool,
        phase: Phase,
        owner: Option<Owner>,
        pipes: [u32; 2],
        handle: u32,
        deadline: i64,
        close: Option<[u8; 4]>,
        link: crate::rmnet::Link,
        traffic: Traffic,
        round: usize,
        nas_index: usize,
        query: usize,
        due: i64,
        sent: bool,
    }
    pub(super) fn read<'a>(
        io: &mut impl Io,
        channel: Channel,
        peer: Address,
        b: &'a mut Buffer<4097>,
    ) -> Result<Option<&'a [u8]>> {
        let Some((from, n)) = io.receive(channel, &mut b.0)? else {
            return Ok(None);
        };
        if from != peer {
            return Err("ims-peer");
        }
        let v = b.0[..4096].get(..n).ok_or("ims-size")?;
        if v.first() == Some(&4) {
            return Ok(None);
        }
        Ok(Some(v))
    }
    impl Observer {
        pub const fn new() -> Self {
            Self {
                running: false,
                confirmed: false,
                online: false,
                #[cfg(daily)]
                registered: false,
                #[cfg(daily)]
                formatted: false,
                #[cfg(daily)]
                data_formatting: false,
                phase: Phase::Idle,
                owner: None,
                pipes: [0; 2],
                handle: 0,
                deadline: 0,
                close: None,
                link: crate::rmnet::Link::new(),
                traffic: Traffic::new(),
                round: 0,
                nas_index: 0,
                query: 0,
                due: if cfg!(daily) { 0 } else { SAMPLES[0] },
                sent: false,
            }
        }
        #[cfg(daily)]
        pub fn starting(&self, since_attach: i64) -> bool {
            // A home LTE attachment may precede the modem's IMS request.
            // Give its default bearer priority. An active bearer releases
            // CMNET immediately, even before SIP registration completes.
            match self.phase {
                Phase::Idle => since_attach < 5_000,
                Phase::Guard(_) | Phase::Wds(_) => true,
                Phase::Active | Phase::Done => false,
            }
        }
        fn domain(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<()> {
            // Query NAS on a new socket after closing both IMS clients.
            let Some(&at) = [117_000, 125_000, 139_000, 155_000].get(self.nas_index) else {
                return Ok(());
            };
            let peer = inv.target(NAS)?;
            if !self.sent {
                if now < at {
                    return Ok(());
                }
                io.send(Channel::Query, peer, &crate::signal::SYSTEM)?;
                self.due = now + 5000;
                self.sent = true;
                return Ok(());
            }
            let mut b = Buffer([0; 4097]);
            let reply = read(io, Channel::Query, peer, &mut b)?;
            if reply.is_none() && now < self.due {
                return Ok(());
            }
            io.close(Channel::Query);
            self.sent = false;
            self.nas_index += 1;
            let [domain, lte, ims, gsm] = reply
                .and_then(crate::signal::voice_info)
                .unwrap_or(["unknown"; 4]);
            io.report(format_args!(
                "IMSD domain={domain} lte={lte} ims={ims} gsm={gsm}\n"
            ))
        }
        fn query(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<()> {
            #[cfg(daily)]
            {
                if self.phase != Phase::Active || self.registered {
                    return Ok(());
                }
                if self.query >= QUERIES.len() {
                    if now < self.due + 1000 {
                        return Ok(());
                    }
                    self.query = 0;
                    self.due = now;
                }
            }
            // A complete round uses fresh clients. Never reuse an old binding
            // or let an in-flight NAS reply satisfy a later IMS request.
            if self.query >= QUERIES.len()
                && !self.sent
                && SAMPLES.get(self.round + 1).is_some_and(|at| now >= *at)
            {
                self.round += 1;
                self.query = 0;
                self.due = now;
            }
            let Some(&(name, request)) = QUERIES.get(self.query) else {
                return self.domain(io, inv, now);
            };
            let Ok(peer) = inv.target(if self.query < 4 { IMSA } else { 0x12 }) else {
                if self.query < 4 {
                    self.query = 4;
                } else {
                    self.query = QUERIES.len();
                    io.report(format_args!("IMSD settings=unavailable\n"))?;
                }
                return Ok(());
            };
            if !self.sent {
                if now < self.due {
                    return Ok(());
                }
                io.send(Channel::Query, peer, request)?;
                self.due = now + 5000;
                self.sent = true;
                return Ok(());
            }
            if now >= self.due {
                return Err("ims-query-timeout");
            }
            let mut b = Buffer([0; 4097]);
            let Some(packet) = read(io, Channel::Query, peer, &mut b)? else {
                return Ok(());
            };
            let (err, f) = qmi::decode(packet, request).ok_or("ims-query")?;
            if err != 0 {
                io.report(format_args!(
                    "IMSD {name}=rejected cause={}\n",
                    qmi::rejection(err)
                ))?;
            } else {
                match self.query {
                    1 => io.report(format_args!(
                        "IMSD binding={}\n",
                        if number(f[0x10]) == Some(DEFAULT_BINDING.into()) {
                            "default"
                        } else {
                            "unknown"
                        }
                    ))?,
                    2 | 3 => {
                        let r = if self.query == 2 {
                            Read::Registration
                        } else {
                            Read::Services
                        };
                        let status = r.response(packet).ok_or("ims-status")?;
                        io.report(format_args!("IMSD {name}={status}\n"))?;
                        #[cfg(daily)]
                        if matches!(
                            status,
                            qmi::Status::Ims {
                                state: "registered",
                                access: "wwan"
                            }
                        ) {
                            self.registered = true;
                        }
                        if r == Read::Registration {
                            io.report(format_args!("IMSD code={}\n", code_class(f[0x11])))?;
                        }
                    }
                    5 => io.report(format_args!(
                        "IMSD settings=ok registration={} voice={} sms={}\n",
                        enabled(f[0x19]),
                        enabled(f[0x11]),
                        enabled(f[0x1b])
                    ))?,
                    _ => io.report(format_args!("IMSD {name}=accepted\n"))?,
                }
            }
            self.query += 1;
            self.sent = false;
            self.due = now;
            if matches!(self.query, 4 | 6) {
                io.close(Channel::Query);
            }
            Ok(())
        }
        fn send(&mut self, io: &mut impl Io, inv: &Inventory, now: i64, next: Phase) -> Result<()> {
            self.phase = next;
            self.deadline = now + 5000;
            match next {
                Phase::Guard(i) => {
                    let r = CHECK[i];
                    io.send(Channel::Bearer, inv.target(r.service())?, &r.packet())
                }
                Phase::Wds(op) => {
                    if op == Op::Start {
                        self.deadline = now + 30000;
                    }
                    let req = op.ims(
                        self.pipes,
                        self.handle,
                        self.owner.as_ref().ok_or("ims-owner")?.start.profile,
                    );
                    io.send(Channel::Bearer, inv.target(op.service())?, req.packet())
                }
                _ => Err("ims-phase"),
            }
        }
        fn finish(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<()> {
            if self.handle != 0 {
                self.send(io, inv, now, Phase::Wds(Op::Stop))
            } else {
                let traffic = (self.traffic.since != 0)
                    .then(|| self.link.traffic())
                    .transpose()?;
                self.link.clear()?;
                if let Some((tx, rx)) = traffic {
                    io.report(format_args!("IMSD link=down tx={tx} rx={rx}\n"))?;
                }
                io.close(Channel::Bearer);
                self.phase = Phase::Done;
                Ok(())
            }
        }
        fn bearer(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<()> {
            let mut b = Buffer([0; 4097]);
            if matches!(self.phase, Phase::Guard(_) | Phase::Wds(_)) && now >= self.deadline {
                return Err("ims-timeout");
            }
            let op = match self.phase {
                Phase::Active
                    if now
                        >= crate::timing::session_end(if cfg!(daily) {
                            210_000
                        } else {
                            187_000
                        }) =>
                {
                    return self.finish(io, inv, now);
                }
                Phase::Active => return self.traffic.sample(io, inv.target(1)?, now, &mut b),
                Phase::Guard(i) => {
                    #[cfg(daily)]
                    if self.data_formatting {
                        return Ok(());
                    }
                    let r = CHECK[i];
                    let Some(pkt) = read(io, Channel::Bearer, inv.target(r.service())?, &mut b)?
                    else {
                        return Ok(());
                    };
                    let status = r.response(pkt).ok_or("ims-guard")?;
                    io.close(Channel::Bearer);
                    if qmi::eligible(&status) != 1 << i {
                        let o = self.owner.as_ref().ok_or("ims-owner")?;
                        io.send(PORT, o.peer, Message::result(o.header, 13).packet())?;
                        io.report(format_args!("IMSD pdn=ineligible\n"))?;
                        // A later unsolicited modem request must pass a new
                        // guard. Never originate one after a coverage change.
                        self.owner = None;
                        self.phase = if cfg!(daily) {
                            Phase::Idle
                        } else {
                            Phase::Done
                        };
                        return Ok(());
                    }
                    if i + 1 < CHECK.len() {
                        return self.send(io, inv, now, Phase::Guard(i + 1));
                    }
                    self.pipes = crate::linux::pipes()?;
                    io.report(format_args!("IMSD pdn=begin\n"))?;
                    #[cfg(daily)]
                    if self.formatted {
                        self.link.create(true)?;
                        return self.send(io, inv, now, Phase::Wds(Op::Bind));
                    }
                    return self.send(io, inv, now, Phase::Wds(Op::Open));
                }
                Phase::Wds(op) => op,
                _ => return Ok(()),
            };
            let Some(pkt) = read(io, Channel::Bearer, inv.target(op.service())?, &mut b)? else {
                return Ok(());
            };
            let owner = self.owner.as_ref().ok_or("ims-owner")?;
            let req = op.ims(self.pipes, self.handle, owner.start.profile);
            if op == Op::Stop && delayed_flow(pkt, u8::MAX) {
                return Ok(());
            }
            let (err, f) = qmi::decode(pkt, req.packet()).ok_or("ims-wds")?;
            if err != 0 {
                io.report(format_args!(
                    "IMSD pdn=rejected cause={}\n",
                    qmi::rejection(err)
                ))?;
                if op == Op::Stop {
                    return Err("ims-stop");
                }
                io.send(PORT, owner.peer, Message::result(owner.header, 14).packet())?;
                return self.finish(io, inv, now);
            }
            let (label, next) = match op {
                Op::Open => ("dpm", Op::Format),
                Op::Format => {
                    if !format_ok(&f) {
                        return Err("ims-format");
                    }
                    self.link.create(true)?;
                    #[cfg(daily)]
                    {
                        self.formatted = true;
                    }
                    ("qmap4", Op::Bind)
                }
                Op::Bind => ("mux", Op::Family),
                Op::Family => ("ipv6", Op::Start),
                Op::Start => {
                    self.handle = number(f[1])
                        .filter(|n| !matches!(*n, 0 | u32::MAX))
                        .ok_or("ims-handle")?;
                    ("started", Op::Settings)
                }
                Op::Settings => {
                    io.report(format_args!(
                        "IMSD pco={} proxy4={} proxy6={} imcn={}\n",
                        enabled(f[0x22]),
                        servers(f[0x23], 4),
                        servers(f[0x2e], 16),
                        enabled(f[0x2c])
                    ))?;
                    let Some(ip) = address(&f) else {
                        io.send(PORT, owner.peer, Message::result(owner.header, 13).packet())?;
                        io.report(format_args!("IMSD pdn=no-address\n"))?;
                        return self.finish(io, inv, now);
                    };
                    // Forward the assigned address only after IPA and the
                    // matching QMAP mux are up. No IP route or resolver here.
                    self.link.up(crate::data::RMNET_MTU)?;
                    io.report(format_args!("IMSD link=up\n"))?;
                    io.send(
                        PORT,
                        owner.peer,
                        Message::activated(owner.header, owner.start, None).packet(),
                    )?;
                    io.send(
                        PORT,
                        owner.peer,
                        Message::activated(owner.header, owner.start, Some(ip)).packet(),
                    )?;
                    self.traffic.since = now;
                    self.phase = Phase::Active;
                    return io.report(format_args!("IMSD pdn=up\n"));
                }
                Op::Stop => {
                    self.handle = 0;
                    if let Some(header) = self.close.take() {
                        io.send(PORT, owner.peer, Message::closed(header).packet())?;
                    }
                    self.finish(io, inv, now)?;
                    return io.report(format_args!("IMSD pdn=stopped\n"));
                }
            };
            io.report(format_args!("IMSD pdn={label}\n"))?;
            self.send(io, inv, now, Phase::Wds(next))
        }
        pub fn abort(&mut self, io: &mut impl Io, inv: &Inventory) {
            if self.handle != 0 && self.phase != Phase::Wds(Op::Stop) {
                let _ = self.finish(io, inv, 0);
            }
            let _ = self.link.clear();
            for ch in [PORT, Channel::Query, Channel::Bearer] {
                io.close(ch);
            }
        }
        pub fn start(&mut self, io: &mut impl Io, local: u32) -> Result<()> {
            let mut pkt = [0; 20];
            pkt[0] = 4; // QRTR_NEW_SERVER. The kernel supplies the local address.
            pkt[4..8].copy_from_slice(&SERVICE.to_le_bytes());
            pkt[8] = 1;
            io.send(PORT, Address::control(local), &pkt)?;
            io.report(format_args!("IMSD published=1\n"))?;
            // Check the local listing, independently of the modem.
            pkt[0] = 10;
            pkt[8] = 0;
            io.send(PORT, Address::control(local), &pkt)?;
            self.running = true;
            Ok(())
        }
        pub fn poll(
            &mut self,
            io: &mut impl Io,
            local: u32,
            inventory: &Inventory,
            now: i64,
        ) -> Result<()> {
            if !self.running {
                return Ok(());
            }
            self.bearer(io, inventory, now)?;
            self.query(io, inventory, now)?;
            let mut buf = Buffer([0; 4097]);
            let Some((from, n)) = io.receive(PORT, &mut buf.0)? else {
                return Ok(());
            };
            let data = buf.0[..4096].get(..n).ok_or("ims-size")?;
            if from == Address::control(local) {
                if n == 20
                    && data[..4] == 4u32.to_le_bytes()
                    && data[4..8] == SERVICE.to_le_bytes()
                    && data[8..12] == 1u32.to_le_bytes()
                    && data[12..16] == local.to_le_bytes()
                {
                    if self.confirmed {
                        return Err("ims-conflict");
                    }
                    self.confirmed = true;
                    io.report(format_args!("IMSD local=1\n"))?;
                }
                return Ok(());
            }
            if from.node != inventory.target(NAS)?.node
                || from.port >= 0xffff_fffe
                || from.port == 0xffff
                || from.port == 0
            {
                return Ok(());
            }
            let act = action(data)?;
            let label = match act {
                Action::Open(_) => "ims-v6",
                Action::V4 => "ims-v4",
                Action::Close => "stop",
                Action::Other => "other",
                Action::Auxiliary => "auxiliary",
            };
            io.report(format_args!("IMSD request={label}\n"))?;
            let header = data[1..5].try_into().map_err(|_| "ims-header")?;
            let error = match act {
                Action::Open(start)
                    if self.phase == Phase::Idle
                        && self.confirmed
                        && self.online
                        && now < crate::timing::session_end(140_000) =>
                {
                    self.owner = Some(Owner {
                        peer: from,
                        header,
                        start,
                    });
                    return self.send(io, inventory, now, Phase::Guard(0));
                }
                Action::Close
                    if self.phase == Phase::Active
                        && self.owner.as_ref().is_some_and(|o| o.peer == from) =>
                {
                    self.close = Some(header);
                    return self.finish(io, inventory, now);
                }
                Action::Auxiliary => 0,
                _ => 94,
            };
            io.send(PORT, from, Message::result(header, error).packet())
        }
        pub fn stop(&mut self, io: &mut impl Io) -> Result<()> {
            if self.handle != 0 || !matches!(self.phase, Phase::Done | Phase::Idle) {
                return Err("ims-pending");
            }
            self.running = false;
            io.close(PORT);
            io.report(format_args!("IMSD stopped=1\n"))
        }
    }
}

#[test]
fn primary_packet_and_wds() {
    let mut q = vec![
        0, 0x23, 1, 0x20, 0, 37, 0, 1, 20, 0, 3, b'i', b'm', b's', 0, 0, 0, 0, 2, 0, 0, 0, 1, 0, 0,
        0, 2, 0, 255, 255, 0x10, 4, 0, 101, 0, 0, 0, 0x13, 4, 0, 1, 0, 0, 0,
    ];
    let start = Start {
        sequence: [101, 0, 0, 0],
        profile: Some(2),
    };
    assert_eq!(action(&q), Ok(Action::Open(start)));
    for n in 0..q.len() {
        assert!(action(&q[..n]).is_err());
    }
    for at in [11, 14, 22, 40] {
        let mut changed = q.clone();
        changed[at] = 3;
        assert_eq!(action(&changed), Ok(Action::Other));
    }
    q[22] = 0;
    assert_eq!(action(&q), Ok(Action::V4));
    q[37] = 0x10;
    assert_eq!(action(&q), Err("ims-duplicate"));
    assert_eq!(Op::Start.service(), 1);
    assert_eq!(
        &Op::Start.ims([0; 2], 0, start.profile).packet()[7..],
        b"\x14\x03\0ims\x19\x01\0\x06\x31\x01\0\x02"
    );
    let h = [0x23, 1, 0x20, 0];
    let mut f: qmi::Fields = [None; qmi::FIELD_COUNT];
    assert!(!format_ok(&f));
    assert!(address(&f).is_none());
    f[0x25] = Some(&[0xfe, 0x80, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 64]);
    assert!(address(&f).is_none());
    f[0x25] = Some(&[0x20, 1, 0x0d, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 64]);
    let ip = address(&f).unwrap();
    let m = Message::activated(h, start, None);
    assert_eq!(
        &m.packet()[14..],
        &[16, 1, 0, 1, 17, 4, 0, 101, 0, 0, 0, 18, 4, 0, 1, 0, 0, 0]
    );
    let ind = Message::activated(h, start, Some(ip));
    assert_eq!(&ind.packet()[0..5], &[4, 0, 0, 32, 0]);
    assert_eq!(
        &ind.packet()[25..44],
        b"\x11\x10\0\x01\0\0\0\x0b2001:db8::1"
    );
    assert_eq!(Message::closed([4, 0, 33, 0]).packet().len(), 25);
    assert_eq!(&QUERIES[0].1[7..], &[0x10, 4, 0, 0, 0, 0, 0]);
    assert_eq!(&QUERIES[4].1[7..], &[1, 4, 0, 0, 0, 0, 0]);
    assert_eq!(QUERIES[4].1[7], 1);
    assert_eq!(enabled(Some(&[0])), "no");
    assert_eq!(enabled(None), "unknown");
    assert_eq!(servers(None, 16), "unknown");
    assert_eq!(servers(Some(&[0]), 16), "no");
    assert_eq!(servers(Some(&[1, 1, 2, 3, 4]), 4), "yes");
    assert_eq!(servers(Some(&[1, 1, 2, 3, 4]), 16), "unknown");
    assert_eq!(code_class(Some(&[0x98, 1])), "4xx");
    assert_eq!(code_class(Some(&[1])), "absent");
}

#[test]
fn wds_counters_distinguish_absence_and_reset() {
    assert_eq!(connection(Some(&[2])), "up");
    assert_eq!(connection(Some(&[3])), "suspended");
    assert_eq!(connection(None), "unknown");
    assert_eq!(&flow_request(0, false)[..7], &[0, 40, 0, 0x22, 0, 0, 0]);
    assert_eq!(
        &flow_request(1, true),
        &[0, 43, 0, 0x24, 0, 7, 0, 1, 4, 0, 207, 3, 0, 0]
    );
    let mut f: qmi::Fields = [None; qmi::FIELD_COUNT];
    f[16] = Some(&[0; 4]);
    f[17] = Some(&[1, 0, 0, 0]);
    f[0x19] = Some(&[0xff; 8]);
    f[0x1a] = Some(&[0, 0, 0, 0, 1, 0, 0, 0]);
    let first = Counts::parse(&f);
    for (i, expected) in ["zero", "nonzero", "unknown", "nonzero", "unknown"]
        .iter()
        .enumerate()
    {
        assert_eq!(first.change(None, i), *expected);
    }
    f[16] = Some(&[2, 0, 0, 0]);
    f[17] = Some(&[0; 4]);
    let next = Counts::parse(&f);
    assert_eq!(next.change(Some(&first), 0), "grew");
    assert_eq!(next.change(Some(&first), 1), "reset");
    assert_eq!(next.change(Some(&first), 3), "same");
    assert!(delayed_flow(&[2, 41, 0, 36, 0, 0, 0], 42));
    assert!(!delayed_flow(&[2, 41, 0, 36, 0, 0, 0], 41));
    assert!(!delayed_flow(&[2, 20, 0, 33, 0, 0, 0], 255));
}
