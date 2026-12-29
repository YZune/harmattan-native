// SPDX-License-Identifier: GPL-2.0-or-later
//! WMS v1 for the registered daily session. The PR1.3 text manager owns
//! encoding. Only GSM point-to-point TPDUs cross the private ARM socket.
//! Packet layouts: libqmi data/qmi-service-wms.json.
use crate::{Address, Buffer, Channel, Inventory, Io, Result, qmi};

pub(super) trait Link {
    fn notify(&self, bytes: &[u8]) -> Result<()>;
}
#[cfg(daily)]
impl Link for crate::mobile::Client {
    fn notify(&self, bytes: &[u8]) -> Result<()> {
        self.notify(bytes)
    }
}

const PRIMARY: u8 = 0x45;
const REPORT: u8 = 1;
const GET: u8 = 0x33;
const ROUTES: u8 = 0x32;
const RAW: u8 = 0x20;
const RELEASE: i64 = 12_000;
const SEND_MS: i64 = 35_000;

#[derive(PartialEq, Clone, Copy)]
enum State {
    Off,
    Claim,
    Subscribe,
    Read,
    Install,
    Ready,
    Sending,
    Restore,
    Done,
}

pub(super) struct Session {
    state: State,
    peer: Address,
    seq: u16,
    pending: [u8; 7],
    expired: Option<[u8; 7]>,
    deadline: i64,
    routes: [u8; 26],
    saved: usize,
}

impl Session {
    pub const fn new() -> Self {
        Self {
            state: State::Off,
            peer: Address { node: 0, port: 0 },
            seq: 0,
            pending: [0; 7],
            expired: None,
            deadline: 0,
            routes: [0; 26],
            saved: 0,
        }
    }
    pub fn close(&mut self, io: &mut impl Io) {
        io.close(Channel::Wms);
        self.state = State::Done;
    }
    fn request(
        &mut self,
        io: &mut impl Io,
        now: i64,
        next: State,
        id: u8,
        body: &[u8],
    ) -> Result<()> {
        self.seq = self.seq.checked_add(1).ok_or("sms-sequence")?;
        let mut packet = Buffer([0; 200]);
        let p = &mut packet.0;
        p[1..3].copy_from_slice(&self.seq.to_le_bytes());
        p[3] = id;
        p[5] = body.len() as u8;
        p[7..7 + body.len()].copy_from_slice(body);
        self.pending.copy_from_slice(&p[..7]);
        io.send(Channel::Wms, self.peer, &p[..7 + body.len()])?;
        self.state = next;
        self.deadline = now + if id == RAW { SEND_MS } else { 5_000 };
        Ok(())
    }
    pub fn command(
        &mut self,
        io: &mut impl Io,
        arm: &impl Link,
        inv: &Inventory,
        now: i64,
        end: i64,
        bytes: &[u8],
    ) -> Result<()> {
        match bytes {
            b"start" if self.state == State::Off && now < end - RELEASE => {
                self.peer = inv.target(5)?;
                io.report(format_args!("PHONE sms=ring\n"))?;
                self.request(io, now, State::Claim, PRIMARY, &[1, 1, 0, 1])
            }
            [b'<', n @ 1..=12] => io.report(format_args!("PHONE sms=ring-received parts={n}\n")),
            b"failed" => io.report(format_args!("PHONE sms=ring-error\n")),
            [b'=', n @ 1..=12] => io.report(format_args!("PHONE sms=ring-sent parts={n}\n")),
            [b'>', tpdu @ ..] => {
                if self.state != State::Ready || now >= end - RELEASE - SEND_MS || !submit(tpdu) {
                    return arm.notify(b"sf");
                }
                // SMSC length zero selects the USIM's default. No non-IMS
                // fallback or retransmission after an uncertain outcome.
                let n = tpdu.len();
                let mut raw = Buffer([0; 188]);
                raw.0[..7].copy_from_slice(&[1, (n + 4) as u8, 0, 6, (n + 1) as u8, 0, 0]);
                raw.0[7..7 + n].copy_from_slice(tpdu);
                raw.0[7 + n..11 + n].copy_from_slice(&[0x13, 1, 0, 1]);
                self.request(io, now, State::Sending, RAW, &raw.0[..11 + n])?;
                io.report(format_args!("PHONE sms=submitted\n"))
            }
            _ => Err("sms-command"),
        }
    }
    fn routes(&mut self, io: &mut impl Io, now: i64, next: State) -> Result<()> {
        let mut body = [0; 29];
        body[..3].copy_from_slice(&[1, self.saved as u8, 0]);
        body[3..3 + self.saved].copy_from_slice(&self.routes[..self.saved]);
        if next == State::Install {
            for route in body[5..3 + self.saved].chunks_exact_mut(4) {
                // The modem acknowledges text deliveries. Preserve SIM
                // downloads, class 3, CDMA, and the status report setting.
                if matches!(route[1], 0 | 1 | 4) {
                    route[2..].copy_from_slice(&[0xff, 3]);
                }
            }
        }
        self.request(io, now, next, ROUTES, &body[..3 + self.saved])
    }
    pub fn poll(&mut self, io: &mut impl Io, arm: &impl Link, now: i64, end: i64) -> Result<()> {
        use State::*;
        if matches!(self.state, Off | Done) {
            return Ok(());
        }
        if self.state == Ready && now >= end - RELEASE {
            arm.notify(b"sx")?;
            return self.routes(io, now, Restore);
        }
        if self.state != Ready && now >= self.deadline {
            if self.state == Sending {
                self.expired = Some(self.pending);
                arm.notify(b"sx")?;
                arm.notify(b"sf")?;
                io.report(format_args!("PHONE sms=timeout\n"))?;
                return self.routes(io, now, Restore);
            }
            return Err("sms-timeout");
        }
        let mut packet = Buffer([0; 1025]);
        let Some((from, n)) = io.receive(Channel::Wms, &mut packet.0)? else {
            return Ok(());
        };
        if from != self.peer || !(7..=1024).contains(&n) {
            return Err("sms-peer");
        }
        let p = &packet.0[..n];
        if p[0] == 4 {
            match indication(p) {
                Ok(Some((tpdu, centre))) => {
                    let mut frame = Buffer([0; 201]);
                    let offset = 3 + centre.len();
                    frame.0[..3].copy_from_slice(&[b's', b'<', centre.len() as u8]);
                    frame.0[3..offset].copy_from_slice(centre);
                    frame.0[offset..offset + tpdu.len()].copy_from_slice(tpdu);
                    arm.notify(&frame.0[..offset + tpdu.len()])?;
                    io.report(format_args!("PHONE sms=received\n"))?;
                }
                Ok(None) => (),
                Err(_) => io.report(format_args!("PHONE sms=invalid-transfer\n"))?,
            }
            return Ok(());
        }
        // A late RAW_SEND reply is not the response to SET_ROUTES. Never
        // turn an uncertain outcome into a second send or another callback.
        if self
            .expired
            .is_some_and(|old| qmi::decode(p, &old).is_some())
        {
            self.expired = None;
            return Ok(());
        }
        let (code, f) = qmi::decode(p, &self.pending).ok_or("sms-reply")?;
        if code != 0 && self.state != Sending {
            io.report(format_args!(
                "PHONE sms=rejected op={} code={code}\n",
                self.pending[3]
            ))?;
            self.close(io);
            return Ok(());
        }
        match self.state {
            Claim => self.request(io, now, Subscribe, REPORT, &[0x10, 1, 0, 1]),
            Subscribe => self.request(io, now, Read, GET, &[]),
            Read => {
                let routes = f[1].ok_or("sms-routes")?;
                if !valid_routes(routes) {
                    return Err("sms-routes");
                }
                self.saved = routes.len();
                self.routes[..self.saved].copy_from_slice(routes);
                self.routes(io, now, Install)
            }
            Install => {
                self.state = Ready;
                io.report(format_args!("PHONE sms=ready\n"))?;
                arm.notify(b"sr")
            }
            Sending => {
                self.state = Ready;
                if code == 0 && matches!(f[1], Some([_, _])) {
                    io.report(format_args!("PHONE sms=accepted\n"))?;
                    arm.notify(b"so")
                } else {
                    io.report(format_args!("PHONE sms=send-error code={code}\n"))?;
                    arm.notify(b"sf")
                }
            }
            Restore => {
                self.close(io);
                io.report(format_args!("PHONE sms=restored\n"))
            }
            _ => Err("sms-state"),
        }
    }
}

fn valid_routes(r: &[u8]) -> bool {
    if !(6..=26).contains(&r.len()) || r[1] != 0 || r.len() != 2 + 4 * r[0] as usize {
        return false;
    }
    let mut mask = 0u8;
    for entry in r[2..].chunks_exact(4) {
        if entry[0] != 0 || entry[1] > 5 || mask & (1 << entry[1]) != 0 {
            return false;
        }
        mask |= 1 << entry[1];
    }
    mask & 0x12 == 0x12
}

fn submit(t: &[u8]) -> bool {
    if !(9..=176).contains(&t.len()) || t[0] & 3 != 1 || !(1..=20).contains(&t[2]) {
        return false;
    }
    let address = (t[2] as usize).div_ceil(2);
    let vp = match (t[0] >> 3) & 3 {
        0 => 0,
        2 => 1,
        _ => 7,
    };
    let udl = 6 + address + vp;
    if udl >= t.len() || !matches!(t[3], 0x81 | 0x91 | 0xa1) || t[4 + address] != 0 {
        return false;
    }
    for i in 0..address * 2 {
        let d = (t[4 + i / 2] >> (4 * (i % 2))) & 15;
        if if i < t[2] as usize { d > 9 } else { d != 15 } {
            return false;
        }
    }
    let units = t[udl] as usize;
    let data = &t[udl + 1..];
    let header = if t[0] & 0x40 != 0 {
        let Some(n) = data.first() else { return false };
        1 + *n as usize
    } else {
        0
    };
    let bytes = match t[5 + address] & 0xec {
        0 if header * 8 < units * 7 => (units * 7).div_ceil(8),
        8 if header < units && (units - header).is_multiple_of(2) => units,
        _ => return false,
    };
    bytes <= 140 && data.len() == bytes
}

// Transfer-route reports can carry the SMSC separately in TLV 0x15.
// A bare DELIVER starts with flags, an address length and its type (bit 7
// set). A prefixed one starts with a zero length or the SMSC type in byte 1.
// In particular, a leading zero can also be a perfectly valid TP-MTI.
fn deliver(raw: &[u8]) -> Option<&[u8]> {
    fn valid(t: &[u8]) -> bool {
        (13..=176).contains(&t.len())
            && t[0] & 3 == 0
            && (1..=20).contains(&t[1])
            && t[2] & 0x80 != 0
    }
    if valid(raw) {
        return Some(raw);
    }
    let sc = *raw.first()? as usize;
    if sc != 0 && (!(2..=12).contains(&sc) || *raw.get(1)? & 0x80 == 0) {
        return None;
    }
    raw.get(sc + 1..).filter(|tpdu| valid(tpdu))
}

fn indication(packet: &[u8]) -> Result<Option<(&[u8], &[u8])>> {
    let (h, b) = packet.split_at_checked(7).ok_or("header")?;
    if h[0] != 4 || h[3..5] != [1, 0] {
        return Ok(None);
    }
    if u16::from_le_bytes([h[5], h[6]]) as usize != b.len() {
        return Err("length");
    }
    let fields = qmi::fields(b).ok_or("fields")?;
    let Some(mt) = fields[0x11] else {
        return Ok(None);
    };
    let (info, raw) = mt.split_at_checked(8).ok_or("transfer")?;
    if info[0] != 1 || info[5] != 6 || u16::from_le_bytes([info[6], info[7]]) as usize != raw.len()
    {
        return Err("format");
    }
    let tpdu = deliver(raw).ok_or("deliver")?;
    let prefix = raw.len() - tpdu.len();
    let centre = if prefix > 1 {
        &raw[1..prefix]
    } else {
        fields[0x15].ok_or("missing-smsc")?
    };
    if !(1..=22).contains(&centre.len()) {
        return Err("invalid-smsc");
    }
    Ok(Some((tpdu, centre)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{cell::RefCell, fmt};
    const PEER: Address = Address { node: 3, port: 81 };
    const ROUTE: &[u8] = &[3, 0, 0, 1, 1, 1, 0, 2, 0, 1, 0, 4, 1, 1];
    const TEXT: &[u8] = &[1, 0, 3, 0x81, 0x21, 0xf3, 0, 0, 3, 65, 225, 16];
    #[derive(Default)]
    struct Modem {
        out: Vec<u8>,
        reply: Vec<u8>,
        closed: bool,
        events: String,
    }
    impl Modem {
        fn accept(&mut self, id: u8, tlv: &[u8]) {
            assert_eq!(self.out[3], id);
            self.reply = self.out[..7].to_vec();
            self.reply[0] = 2;
            self.reply.extend([2, 4, 0, 0, 0, 0, 0]);
            self.reply.extend(tlv);
            self.reply[5] = (7 + tlv.len()) as u8;
        }
    }
    impl Io for Modem {
        fn send(&mut self, c: Channel, to: Address, p: &[u8]) -> Result<()> {
            assert_eq!((c, to), (Channel::Wms, PEER));
            assert_eq!(p[5] as usize, p.len() - 7);
            self.out = p.to_vec();
            Ok(())
        }
        fn receive(&mut self, c: Channel, b: &mut [u8]) -> Result<Option<(Address, usize)>> {
            assert_eq!(c, Channel::Wms);
            let n = self.reply.len();
            if n == 0 {
                return Ok(None);
            }
            b[..n].copy_from_slice(&self.reply);
            self.reply.clear();
            Ok(Some((PEER, n)))
        }
        fn close(&mut self, c: Channel) {
            assert_eq!(c, Channel::Wms);
            self.closed = true
        }
        fn report(&mut self, text: fmt::Arguments<'_>) -> Result<()> {
            self.events += &text.to_string();
            Ok(())
        }
    }
    impl Link for RefCell<Vec<u8>> {
        fn notify(&self, b: &[u8]) -> Result<()> {
            self.replace(b.to_vec());
            Ok(())
        }
    }
    #[test]
    fn send_receive_and_restore() {
        let mut inv = Inventory::new();
        let mut s = Session::new();
        let mut io = Modem::default();
        let link = RefCell::new(Vec::new());
        for (id, v, port) in [(0x31u32, 0x201, 80), (5, 1, 81)] {
            let idx = crate::LOOKUPS.iter().position(|row| row.1 == id);
            let notice: Vec<_> = [4, id, v, 3, port]
                .into_iter()
                .flat_map(u32::to_le_bytes)
                .collect();
            assert_eq!(
                inv.notice(1, idx, Address::control(1), &notice),
                Some(false)
            );
        }
        let submit = [b">".as_slice(), TEXT].concat();
        let end = 200_000;
        s.command(&mut io, &link, &inv, 0, end, &submit).unwrap();
        assert_eq!(*link.borrow(), b"sf");
        assert!(io.out.is_empty());
        s.command(&mut io, &link, &inv, 0, end, b"start").unwrap();
        for id in [PRIMARY, REPORT, GET, ROUTES] {
            let mut tlv = vec![1, 14, 0];
            tlv.extend(ROUTE);
            io.accept(id, if id == GET { &tlv } else { &[] });
            s.poll(&mut io, &link, 100, end).unwrap();
            if id == GET {
                assert_eq!(
                    &io.out[10..],
                    &[3, 0, 0, 1, 255, 3, 0, 2, 0, 1, 0, 4, 255, 3]
                );
            }
        }
        assert_eq!(*link.borrow(), b"sr");
        s.command(&mut io, &link, &inv, 200, end, &submit).unwrap();
        assert_eq!(&io.out[7..14], &[1, 16, 0, 6, 13, 0, 0]);
        assert_eq!(&io.out[14..26], TEXT);
        let deliver = [
            0, 3, 0x81, 0x21, 0xf3, 0, 8, 0x62, 1, 1, 0, 0, 0, 0, 2, 0x4e, 0,
        ];
        io.reply = vec![4, 1, 0, 1, 0, 35, 0, 17, 26, 0, 1, 5, 0, 0, 0, 6, 18, 0, 0];
        io.reply.extend(deliver);
        io.reply.extend([0x15, 3, 0, 0x91, 0x21, 0xf3]);
        s.poll(&mut io, &link, 250, end).unwrap();
        assert_eq!(&link.borrow()[..6], &[b's', b'<', 3, 0x91, 0x21, 0xf3]);
        assert_eq!(&link.borrow()[6..], &deliver);
        io.accept(RAW, &[1, 2, 0, 9, 0]);
        s.poll(&mut io, &link, 300, end).unwrap();
        assert_eq!(*link.borrow(), b"so");
        s.poll(&mut io, &link, end - RELEASE, end).unwrap();
        assert_eq!(&io.out[10..], ROUTE);
        io.accept(ROUTES, &[]);
        s.poll(&mut io, &link, end - RELEASE + 500, end).unwrap();
        assert!(io.closed);
        assert!(!io.events.contains("123"));
    }
    #[test]
    fn timeout_restores_even_if_the_modem_replies_late() {
        let mut s = Session::new();
        let mut io = Modem::default();
        let link = RefCell::new(Vec::new());
        s.state = State::Ready;
        s.peer = PEER;
        s.saved = ROUTE.len();
        s.routes[..s.saved].copy_from_slice(ROUTE);
        let cmd = [b">".as_slice(), TEXT].concat();
        let inv = Inventory::new();
        let end = 200_000;
        s.command(&mut io, &link, &inv, 0, end, &cmd).unwrap();
        io.accept(RAW, &[1, 2, 0, 9, 0]);
        s.poll(&mut io, &link, SEND_MS, end).unwrap();
        assert_eq!(*link.borrow(), b"sf");
        assert_eq!(&io.out[10..], ROUTE);
        s.poll(&mut io, &link, SEND_MS + 1, end).unwrap();
        s.command(&mut io, &link, &inv, SEND_MS + 2, end, &cmd)
            .unwrap();
        io.accept(ROUTES, &[]);
        s.poll(&mut io, &link, SEND_MS + 3, end).unwrap();
        assert!(io.closed);
        assert_eq!(
            io.events,
            "PHONE sms=submitted\nPHONE sms=timeout\nPHONE sms=restored\n"
        );
    }
    #[test]
    fn transfer_route_smsc_is_optional() {
        let mut t = [
            0x44, 5, 0xa1, 0x21, 0x43, 0xf5, 0, 8, 0x62, 1, 1, 0, 0, 0, 0, 8, 5, 0, 3, 7, 2, 1,
            0x4e, 0,
        ];
        for flags in [0, 4, 0x40, 0x44, 0x64] {
            t[0] = flags;
            for sc in [&[][..], &[0], &[4, 0x91, 0x21, 0x43, 0x65]] {
                let n = (sc.len() + t.len()) as u8;
                let mut report = vec![
                    4,
                    2,
                    0,
                    1,
                    0,
                    n + 11,
                    0,
                    17,
                    n + 8,
                    0,
                    1,
                    12,
                    0,
                    0,
                    0,
                    6,
                    n,
                    0,
                ];
                report.extend(sc);
                report.extend(t);
                if sc.len() <= 1 {
                    report.extend([0x15, 3, 0, 0x91, 0x12, 0x34, 0x16, 1, 0, 1]);
                    report[5] += 10;
                }
                let centre: &[u8] = if sc.len() <= 1 {
                    &[0x91, 0x12, 0x34]
                } else {
                    &sc[1..]
                };
                assert_eq!(indication(&report), Ok(Some((t.as_slice(), centre))));
                for i in [5, 8, 10, 15, 16] {
                    report[i] ^= 1;
                    assert!(indication(&report).is_err());
                    report[i] ^= 1;
                }
            }
        }
        assert_eq!(indication(&[4, 1, 0, 1, 0, 0, 0]), Ok(None));
        assert!(deliver(&[0x44; 32]).is_none());
    }
    #[test]
    fn reject_invalid_or_non_text() {
        for i in 0..TEXT.len() {
            assert!(!submit(&TEXT[..i]));
        }
        for (i, v) in [
            (0, 2),
            (0, 0x41),
            (2, 22),
            (4, 0xab),
            (6, 1),
            (7, 4),
            (7, 8),
            (8, 161),
        ] {
            let mut t = TEXT.to_vec();
            t[i] = v;
            assert!(!submit(&t));
        }
        for i in 0..ROUTE.len() {
            assert!(!valid_routes(&ROUTE[..i]));
        }
        assert!(indication(&[4, 1, 0, 1, 0, 3, 0, 17, 0, 0]).is_err());
    }
}
