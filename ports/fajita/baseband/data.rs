// SPDX-License-Identifier: GPL-2.0-or-later
//! One IPv4 context at a time. QMI layouts follow libqmi's qmi-service-{dpm,wda,wds}.json.
//! DPM and WDA refer to embedded interface 1. Keep the WDS QRTR socket
//! alive from Bind Mux Data Port through Stop Network.
#[cfg(any(test, data))]
use crate::Result;
#[cfg(test)]
use crate::qmi;
#[cfg(any(test, data))]
use crate::qmi::{Fields, Status, eligible};

pub const MUX: u8 = 1;
pub(super) const fn mux(ims: bool) -> u8 {
    channel_id(cfg!(daily), ims)
}

const fn channel_id(combined: bool, ims: bool) -> u8 {
    if combined && !ims { 2 } else { MUX }
}
// A completed WLAN handoff may restore the previous CMNET request once.
// A DHCP renewal, an explicit cellular disconnect or a failed start cannot.
#[cfg(any(test, daily))]
pub(super) fn left_wlan(wlan_dns: Option<bool>, has_cmnet: bool, carrier: bool) -> bool {
    wlan_dns == Some(true) && !has_cmnet && !carrier
}

const EMBEDDED: &[u8] = &[4, 0, 0, 0, 1, 0, 0, 0];

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Op {
    Open,
    Format,
    Bind,
    Family,
    Start,
    Settings,
    Stop,
}

pub(super) struct Request {
    bytes: crate::Buffer<80>,
    used: usize,
}

impl Request {
    fn tlv(&mut self, tag: u8, value: &[u8]) {
        let i = self.used;
        self.bytes.0[i..i + 3].copy_from_slice(&[tag, value.len() as u8, 0]);
        self.used += 3 + value.len();
        self.bytes.0[i + 3..self.used].copy_from_slice(value);
    }
    pub(super) fn packet(&self) -> &[u8] {
        &self.bytes.0[..self.used]
    }
}

impl Op {
    pub(super) fn service(self) -> u32 {
        match self {
            Self::Open => 0x2f,
            Self::Format => 0x1a,
            _ => 1,
        }
    }
    #[cfg(any(test, data))]
    fn request(self, pipes: [u32; 2], handle: u32) -> Request {
        self.packet_for(pipes, handle, false, None)
    }
    #[cfg(any(test, ims))]
    pub(super) fn ims(self, pipes: [u32; 2], handle: u32, profile: Option<u8>) -> Request {
        self.packet_for(pipes, handle, true, profile)
    }
    fn packet_for(self, pipes: [u32; 2], handle: u32, ims: bool, profile: Option<u8>) -> Request {
        let family = if ims { 6 } else { 4 };
        let (id, msg) = match self {
            Self::Open => (14, 0x20),
            Self::Format => (15, 0x20),
            Self::Bind => (16, 0xa2),
            Self::Family => (17, 0x4d),
            Self::Start => (18, 0x20),
            Self::Settings => (19, 0x2d),
            Self::Stop => (20, 0x21),
        };
        let mut r = Request {
            bytes: crate::Buffer([0; 80]),
            used: 7,
        };
        r.bytes.0[..7].copy_from_slice(&[0, id, 0, msg, 0, 0, 0]);
        match self {
            Self::Open => {
                // AP TX goes to modem RX and AP RX to modem TX.
                let mut port = [0; 17];
                port[0] = 1;
                port[1..9].copy_from_slice(EMBEDDED);
                port[9..13].copy_from_slice(&pipes[0].to_le_bytes());
                port[13..].copy_from_slice(&pipes[1].to_le_bytes());
                r.tlv(0x11, &port);
            }
            Self::Format => {
                for (tag, n) in [
                    (0x11, 2u32),
                    (0x12, 8),
                    (0x13, 8),
                    (0x15, 32),
                    (0x16, 32768),
                ] {
                    r.tlv(tag, &n.to_le_bytes());
                }
                r.tlv(0x17, EMBEDDED);
            }
            Self::Bind => {
                r.tlv(0x10, EMBEDDED);
                r.tlv(0x11, &[mux(ims)]);
            }
            Self::Family => r.tlv(1, &[family]),
            Self::Start => {
                r.tlv(0x14, if ims { b"ims" } else { b"cmnet" });
                r.tlv(0x19, &[family]);
                if let Some(index) = profile {
                    r.tlv(0x31, &[index]);
                }
            }
            // CMNET needs DNS and MTU. IMS requests P-CSCF availability and
            // IM-CN instead. Neither reads back credentials, APN or profiles.
            Self::Settings => r.tlv(0x10, &(if ims { 0x18d00u32 } else { 0xa110 }).to_le_bytes()),
            Self::Stop => r.tlv(1, &handle.to_le_bytes()),
        }
        r.bytes.0[5] = (r.used - 7) as u8;
        r
    }
}

pub(super) fn number(bytes: Option<&[u8]>) -> Option<u32> {
    Some(u32::from_le_bytes(bytes?.try_into().ok()?))
}

#[cfg(any(test, data))]
#[derive(Debug, PartialEq, Eq)]
pub struct Lease {
    pub ip: [u8; 4],
    pub dns: [u8; 4],
    pub mtu: u32,
}

#[cfg(any(test, data))]
fn address(bytes: Option<&[u8]>) -> Option<[u8; 4]> {
    match number(bytes)?.to_be_bytes() {
        [0 | 127 | 224..=255, ..] | [169, 254, ..] => None,
        ip => Some(ip),
    }
}

// Linux ipa_endpoint.h fixes IPA_MTU at ETH_DATA_LEN. rmnet_vnd_change_mtu
// reserves both the MAP header and the MAPv4 uplink checksum header.
const IPA_MTU: u32 = 1500;
pub(super) const RMNET_MTU: u32 = IPA_MTU - 4 - 4;

#[cfg(any(test, data))]
fn settings(f: &Fields<'_>) -> Result<Lease> {
    if f[0x2b].is_some_and(|v| v != [4]) {
        return Err("family");
    }
    let mtu = if f[0x29].is_some() {
        number(f[0x29]).ok_or("mtu")?
    } else {
        RMNET_MTU
    };
    if !(576..=65535).contains(&mtu) {
        return Err("mtu");
    }
    Ok(Lease {
        ip: address(f[0x1e]).ok_or("address")?,
        dns: address(f[0x15])
            .or_else(|| address(f[0x16]))
            .ok_or("resolver")?,
        mtu: mtu.min(RMNET_MTU),
    })
}

#[cfg(data)]
pub use live::Session;

#[cfg(data)]
mod live {
    use super::*;
    use crate::{Buffer, Channel, Io, qmi, qrtr::Inventory, receive, rmnet::Link};

    pub struct Session {
        pub online: bool,
        #[cfg(daily)]
        pub shared: bool,
        #[cfg(daily)]
        pub ims_starting: bool,
        #[cfg(daily)]
        pub attached_at: i64,
        #[cfg(daily)]
        started: bool,
        observed: u8,
        op: Op,
        pipes: [u32; 2],
        handle: u32,
        deadline: i64,
        #[cfg(mobile)]
        client: crate::mobile::Client,
        #[cfg(mobile)]
        signal: crate::signal::Monitor,
        link: Link,
        web: u8,
        web_done: bool,
        failure: Option<&'static str>,
    }

    impl Session {
        pub const fn new() -> Self {
            Self {
                online: false,
                #[cfg(daily)]
                shared: false,
                #[cfg(daily)]
                ims_starting: false,
                #[cfg(daily)]
                attached_at: 0,
                #[cfg(daily)]
                started: false,
                observed: 0,
                op: Op::Open,
                pipes: [0; 2],
                handle: 0,
                deadline: 0,
                #[cfg(mobile)]
                client: crate::mobile::Client::new(),
                #[cfg(mobile)]
                signal: crate::signal::Monitor::new(),
                link: Link::data(),
                web: 0,
                web_done: cfg!(resident), // Never run paired web measurements on local service.
                failure: None,
            }
        }
        #[cfg(daily)]
        pub fn formatting(&self) -> bool {
            self.started && matches!(self.op, Op::Open | Op::Format)
        }
        pub fn observe(&mut self, s: &Status) {
            self.observed |= eligible(s);
        }

        fn send(
            &mut self,
            io: &mut impl Io,
            inventory: &Inventory,
            now: i64,
            op: Op,
        ) -> Result<()> {
            self.op = op;
            let to = inventory.target(self.op.service())?;
            let packet = op.request(self.pipes, self.handle);
            self.deadline = now + if op == Op::Start { 30000 } else { 10000 };
            io.send(Channel::Status, to, packet.packet())
        }

        pub fn begin(&mut self, io: &mut impl Io, inventory: &Inventory, now: i64) -> Result<()> {
            if !self.online || self.observed != 7 {
                return Err("registration");
            }
            self.pipes = crate::linux::pipes()?;
            io.report(format_args!("BASEBAND data=begin\n"))?;
            #[cfg(mobile)]
            {
                let _ = inventory;
                #[cfg(daily)]
                {
                    self.attached_at = now;
                }
                // Local service waits for the original ICD2 Create. Once it
                // arrives, send() applies the ordinary QMI transaction timeout.
                self.deadline = if cfg!(resident) {
                    i64::MAX
                } else {
                    now + 25000
                };
                self.client.start()
            }
            #[cfg(not(mobile))]
            self.send(io, inventory, now, Op::Open)
        }

        #[cfg(daily)]
        fn idle(&mut self) {
            self.op = Op::Stop;
            self.client.requested = false;
            self.client.release = false;
            self.started = false;
            self.deadline = crate::timing::LIVE_END.saturating_add(2500);
        }

        pub fn abort(&mut self, io: &mut impl Io, inventory: &Inventory) {
            if self.handle != 0 && self.op != Op::Stop {
                let _ = self.send(io, inventory, 0, Op::Stop);
            }
            #[cfg(mobile)]
            {
                self.client.close();
                io.close(Channel::Signal);
            }
            let _ = self.link.clear();
            self.handle = 0;
        }

        pub fn poll(&mut self, io: &mut impl Io, inventory: &Inventory, now: i64) -> Result<bool> {
            if now >= self.deadline
                || now >= crate::timing::session_end(if cfg!(daily) { 218_000 } else { 199_000 })
            {
                return Err("data-timeout");
            }
            #[cfg(mobile)]
            {
                if cfg!(daily) || !self.client.release {
                    if let Some(bars) = self.signal.poll(io, inventory, now) {
                        self.client.notify(&[b'S', bars])?;
                    }
                } else {
                    io.close(Channel::Signal);
                }
                #[cfg(not(daily))]
                let pending = !self.client.requested;
                #[cfg(daily)]
                let pending = !self.started;
                self.client.read(io)?;
                if pending {
                    #[cfg(daily)]
                    if now >= crate::timing::LIVE_END {
                        self.client.close();
                        io.close(Channel::Signal);
                        return Ok(true);
                    }
                    #[cfg(daily)]
                    if self.op == Op::Stop && self.web_done && !self.client.requested {
                        match self.link.update_dns(now, io)? {
                            Some(true) => io.report(format_args!("MOBILE resolver=wlan\n"))?,
                            Some(false) => self.client.notify(b"W")?,
                            None => (),
                        }
                    }
                    if self.client.requested {
                        #[cfg(daily)]
                        {
                            if self.ims_starting {
                                return Ok(false);
                            }
                            if self.op == Op::Stop {
                                io.report(format_args!("BASEBAND data=resume\n"))?;
                            }
                            self.started = true;
                            if self.shared {
                                self.link.create(false)?;
                                self.send(io, inventory, now, Op::Bind)?;
                                return Ok(false);
                            }
                        }
                        self.send(io, inventory, now, Op::Open)?;
                    }
                    return Ok(false);
                }
                if self.op == Op::Stop && self.handle == 0 {
                    if now >= self.deadline - 500 {
                        self.client.close();
                        io.close(Channel::Signal);
                        return Ok(true);
                    }
                    return Ok(false);
                }
            }
            #[cfg(daily)]
            if self.web != 0 {
                if let Some(wifi) = self.link.update_dns(now, io)? {
                    io.report(format_args!(
                        "MOBILE resolver={}\n",
                        if wifi { "wlan" } else { "cmnet" }
                    ))?;
                }
            }
            if self.web != 0 {
                if !cfg!(resident)
                    && let Some(code) = self.link.wait()?
                {
                    io.report(format_args!(
                        "BASEBAND data=https{} status={code}\n",
                        self.web
                    ))?;
                    if self.web == 1 && now < 170000 {
                        self.web = 2;
                        self.link.probe(2)?;
                        return Ok(false);
                    }
                    self.web_done = true;
                }
                // Include a full 10 s link monitor interval even on a fast response.
                #[cfg(mobile)]
                let finished = self.client.release;
                #[cfg(not(mobile))]
                let finished = now >= self.link.since + 11500;
                #[cfg(daily)]
                let finished = finished || now >= crate::timing::LIVE_END;
                if self.web_done && finished {
                    let (tx, rx) = self.link.traffic()?;
                    io.report(format_args!("BASEBAND data=traffic tx={tx} rx={rx}\n"))?;
                    self.web = 0;
                    self.send(io, inventory, now, Op::Stop)?;
                }
                return Ok(false);
            }
            let mut bytes = Buffer([0; 4097]);
            let peer = inventory.target(self.op.service())?;
            let Some(packet) = receive(io, peer, &mut bytes)? else {
                return Ok(false);
            };
            if packet.len() >= 7
                && packet[0] == 4
                && self.op.service() == 1
                && u16::from_le_bytes([packet[5], packet[6]]) as usize == packet.len() - 7
            {
                // Unsolicited WDS indications cannot advance this exchange.
                return Ok(false);
            }
            let request = self.op.request(self.pipes, self.handle);
            let (error, f) = qmi::decode(packet, request.packet()).ok_or("data-reply")?;
            if error != 0 {
                io.report(format_args!(
                    "BASEBAND data=rejected cause={}\n",
                    qmi::rejection(error)
                ))?;
                #[cfg(daily)]
                if self.op == Op::Start && qmi::rejection(error) == "call-failed" {
                    // WDS has not returned a handle. Withdraw only this
                    // context. Never redial on behalf of the user.
                    self.link.clear()?;
                    io.close(Channel::Status);
                    self.client.notify(&[0])?;
                    self.idle();
                    return Ok(false);
                }
                return Err("data-request");
            }
            let (stage, next) = match self.op {
                Op::Open => ("dpm", Op::Format),
                Op::Format => {
                    if number(f[0x11]) != Some(2)
                        || number(f[0x12]) != Some(8)
                        || number(f[0x13]) != Some(8)
                    {
                        return Err("qmap-format");
                    }
                    self.link.create(false)?;
                    ("qmap4", Op::Bind)
                }
                Op::Bind => ("mux", Op::Family),
                Op::Family => ("ipv4", Op::Start),
                Op::Start => {
                    self.handle = number(f[1])
                        .filter(|h| !matches!(*h, 0 | u32::MAX))
                        .ok_or("handle")?;
                    ("started", Op::Settings)
                }
                Op::Settings => {
                    if let Err(e) = settings(&f).and_then(|lease| {
                        #[cfg(mobile)]
                        let payload = [lease.ip, lease.dns];
                        self.link.configure(lease, now)?;
                        #[cfg(daily)]
                        if let Some(wifi) = self.link.update_dns(now, io)? {
                            io.report(format_args!(
                                "MOBILE resolver={}\n",
                                if wifi { "wlan" } else { "cmnet" }
                            ))?;
                        }
                        #[cfg(mobile)]
                        self.client.notify(payload.as_flattened())?;
                        Ok(())
                    }) {
                        // A local setup error still owns a PDN. Wait for Stop
                        // Network before reporting the failed configuration.
                        self.failure = Some(e);
                        self.send(io, inventory, now, Op::Stop)?;
                        return Ok(false);
                    }
                    io.report(format_args!("BASEBAND data=up dns=1 route=1\n"))?;
                    // Only the first connection owns the two metered web
                    // checks. Subsequent connections belong to ICD2.
                    if !cfg!(resident) && !self.web_done {
                        self.link.probe(1)?;
                    }
                    self.web = 1;
                    #[cfg(daily)]
                    {
                        self.deadline = crate::timing::LIVE_END.saturating_add(10000);
                    }
                    #[cfg(not(daily))]
                    {
                        self.deadline = (now + 45000 + crate::timing::PAGE_WAIT_MS).min(187000)
                            + crate::timing::EXTRA_MS;
                    }
                    return Ok(false);
                }
                Op::Stop => {
                    self.handle = 0;
                    self.link.clear()?;
                    io.close(Channel::Status);
                    io.report(format_args!("BASEBAND data=stopped link_down=1\n"))?;
                    if let Some(e) = self.failure {
                        return Err(e);
                    }
                    #[cfg(mobile)]
                    {
                        self.client.notify(&[0])?;
                        #[cfg(daily)]
                        if self.client.release && now < crate::timing::LIVE_END {
                            // A WLAN handoff ends this WDS context, not the
                            // SIM or registration providers. Only a fresh ICD2
                            // Connect may open another CMNET context.
                            self.idle();
                            return Ok(false);
                        }
                        self.deadline = now + 2500;
                        return Ok(false);
                    }
                    #[cfg(not(mobile))]
                    return Ok(true);
                }
            };
            io.report(format_args!("BASEBAND data={stage}\n"))?;
            self.send(io, inventory, now, next)?;
            Ok(false)
        }
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn wifi_loss_only_after_an_actual_handoff() {
        assert!(super::left_wlan(Some(true), false, false));
        for previous in [None, Some(false)] {
            assert!(!super::left_wlan(previous, false, false));
        }
        assert!(!super::left_wlan(Some(true), false, true));
        assert!(!super::left_wlan(Some(true), true, false));
    }

    #[test]
    fn two_clients_share_only_the_parent() {
        for ims in [true, false] {
            assert_eq!(super::channel_id(false, ims), 1);
        }
        assert_eq!(super::channel_id(true, true), 1);
        assert_eq!(super::channel_id(true, false), 2);
    }

    use super::*;
    #[test]
    fn wire() {
        for (i, op) in [
            Op::Open,
            Op::Format,
            Op::Bind,
            Op::Family,
            Op::Start,
            Op::Settings,
            Op::Stop,
        ]
        .into_iter()
        .enumerate()
        {
            let request = op.request([3, 7], 0x12345678);
            let p = request.packet();
            assert_eq!(p[1], 14 + i as u8);
            assert_eq!(p[5] as usize + 7, p.len());
            if op == Op::Open {
                assert_eq!(&p[19..], &[3, 0, 0, 0, 7, 0, 0, 0]);
            }
            if op == Op::Start {
                assert_eq!(&p[7..], b"\x14\x05\0cmnet\x19\x01\0\x04");
            }
            if op == Op::Stop {
                assert_eq!(&p[7..], &[1, 4, 0, 0x78, 0x56, 0x34, 0x12]);
            }
        }
    }

    #[test]
    fn network() {
        for roaming in ["unknown", "yes", "no"] {
            let s = Status::Network {
                state: "registered",
                cs: "unknown",
                ps: "attached",
                radio: "lte",
                roaming,
                cmcc: Some("matched"),
            };
            assert_eq!(eligible(&s) == 4, roaming == "no");
        }
        let mut f: Fields = [None; qmi::FIELD_COUNT];
        f[0x1e] = Some(&[7, 2, 1, 10]);
        f[0x15] = Some(&[0; 4]);
        assert!(settings(&f).is_err());
        f[0x16] = Some(&[1, 0, 0, 10]);
        assert_eq!(
            settings(&f).unwrap(),
            Lease {
                ip: [10, 1, 2, 7],
                dns: [10, 0, 0, 1],
                mtu: 1492
            }
        );
        f[0x29] = Some(&[0xdc, 5, 0, 0]);
        assert_eq!(settings(&f).unwrap().mtu, 1492);
        f[0x29] = Some(&[0x78, 5, 0, 0]);
        assert_eq!(settings(&f).unwrap().mtu, 1400);
        f[0x2b] = Some(&[6]);
        assert!(settings(&f).is_err());
        f[0x2b] = Some(&[4]);
        f[0x29] = Some(&[0; 4]);
        assert!(settings(&f).is_err());
    }
}
