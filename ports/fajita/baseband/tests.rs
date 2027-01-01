// SPDX-License-Identifier: GPL-2.0-or-later
use super::*;
use qmi::Read;
use std::collections::VecDeque;
use std::fmt::Write;

const LOCAL: u32 = 1;
const REMOTE: u32 = 3;
const NS: Address = Address::control(LOCAL);
const ZERO: [u8; 20] = [4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

fn notice(id: u32, version: u32, node: u32, port: u32) -> Vec<u8> {
    [4, id, version, node, port]
        .into_iter()
        .flat_map(u32::to_le_bytes)
        .collect()
}

fn response(tx: u8, msg: u8, fields: &[(u8, &[u8])]) -> Vec<u8> {
    let mut data = vec![2, tx, 0, msg, 0, 0, 0];
    for (tag, field) in fields {
        data.push(*tag);
        data.extend((field.len() as u16).to_le_bytes());
        data.extend_from_slice(field);
    }
    let len = (data.len() as u16 - 7).to_le_bytes();
    data[5..7].copy_from_slice(&len);
    data
}

const OK: (u8, &[u8]) = (2, &[0; 4]);
fn card(app: u8, pin: u8) -> Vec<u8> {
    let mut data = vec![0xff; 8];
    data.extend([2, 1, 0, 0, 0, 0, 1, 2, app, 0, 0, 0, 0, 6]);
    data.extend(b"SECRET");
    data.extend([0, pin, 3, 10, 3, 3, 10, 0, 0, 0, 0, 0, 0]);
    data
}

fn empty_card(tx: u8, code: u8) -> Vec<u8> {
    let mut data = vec![0xff; 8];
    data.extend([2, code, 0, 0, 0, 3, 0, 0, 0, 0, 0, 0, 0]);
    response(tx, 0x2f, &[OK, (0x10, &data)])
}

fn normal(tx: u8) -> Vec<u8> {
    match tx {
        1 => response(1, 0x2f, &[OK, (0x10, &card(7, 3))]),
        2 => response(
            2,
            0x24,
            &[
                (1, &[1, 2, 1, 2, 1, 8]),
                OK,
                (0x10, &[1]),
                (0x12, b"\xcc\x01\x00\x00\x06SECRET"),
                (0x27, &[0xcc, 1, 0, 0, 0]),
            ],
        ),
        3 => response(
            3,
            0x20,
            &[
                OK,
                (0x12, &[2, 0, 0, 0]),
                (0x13, b"SECRET"),
                (0x14, &[1, 0, 0, 0]),
            ],
        ),
        4 => response(4, 0x21, &[OK, (0x10, &[1, 0, 0, 0]), (0x11, &[0; 4])]),
        _ => panic!("unexpected transaction"),
    }
}

type Packet = (Address, Vec<u8>);

#[derive(Default)]
struct Mock {
    listing: VecDeque<Packet>,
    #[cfg(pr13_upstart)]
    serving: VecDeque<Packet>,
    #[cfg(pr13_upstart)]
    low: bool,
    #[cfg(pr13_upstart)]
    cycle: Vec<Vec<u8>>,
    replies: VecDeque<Packet>,
    sent: Vec<Packet>,
    events: String,
    omit: Option<u32>,
    variant: Option<u32>,
    closed: Vec<Channel>,
    fail_send: bool,
    activated: bool,
    allow_online: bool,
    switched: bool,
    empty: Option<u8>,
    lock: Option<(u8, u8)>,
    #[cfg(pr13_upstart)]
    searching: bool,
    #[cfg(pr13_upstart)]
    foreign: Option<bool>,
}

impl Io for Mock {
    fn send(&mut self, channel: Channel, to: Address, data: &[u8]) -> Result<()> {
        if self.fail_send {
            return Err("send");
        }
        #[cfg(pr13_upstart)]
        if channel == Channel::Serving {
            let reply = match data[1] {
                9 => response(9, 0x2d, &[OK, (1, &[self.low as u8]), (0x11, &[0])]),
                12 if data[3] == 0x4f => {
                    response(12, 0x4f, &[OK, (0x14, &[180, 245, 161, 255, 30, 0])])
                }
                21 | 22 => {
                    assert_eq!(self.cycle.len(), (data[1] - 21) as usize);
                    self.low = data[1] == 21;
                    self.cycle.push(data.to_vec());
                    response(data[1], 0x2e, &[OK])
                }
                2 if self.low => response(2, 0x24, &[OK, (1, &[0, 2, 2, 0, 0])]),
                2 if let Some(roaming) = self.foreign => response(
                    2,
                    0x24,
                    &[
                        (1, &[1, 2, 1, 2, 1, 8]),
                        OK,
                        (0x10, &[u8::from(!roaming)]),
                        (0x12, &[0xcc, 1, 1, 0, 0]),
                        (0x27, &[0xcc, 1, 1, 0, 0]),
                    ],
                ),
                2 if self.searching => response(2, 0x24, &[OK, (1, &[2, 2, 2, 0, 0])]),
                12 if let Some((a, p)) = self.lock => {
                    response(12, 0x2f, &[OK, (0x10, &card(a, p))])
                }
                12 if self.empty.is_some() => empty_card(12, self.empty.unwrap()),
                12 => {
                    let mut after = card(7, 3);
                    after[..2].fill(0);
                    response(12, 0x2f, &[OK, (0x10, &after)])
                }
                2 => normal(2),
                _ => panic!("unexpected serving request"),
            };
            self.serving.push_back((to, reply));
            return Ok(());
        }
        self.sent.push((to, data.to_vec()));
        match channel {
            #[cfg(pr13_upstart)]
            Channel::Serving => unreachable!(),
            Channel::Wms => panic!("WMS outside daily"),
            Channel::Registry => {
                assert_eq!(data.len(), 20);
                assert_eq!(to, NS);
                assert_eq!(&data[..4], &[10, 0, 0, 0]);
                let id = u32::from_le_bytes(data[4..8].try_into().unwrap());
                let instance = if id == 0x31 { 0x201u32 } else { 0 };
                assert_eq!(&data[8..12], &instance.to_le_bytes());
                assert_eq!(&data[12..], &[0; 8]);
                if Some(id) != self.omit {
                    if id != 0x31 {
                        self.listing.push_back((NS, notice(id, 1, LOCAL, 10)));
                        self.listing.push_back((NS, notice(id, 1, 4, 100)));
                    }
                    let version = match id {
                        0x31 => 0x201,
                        1 => 0x102,
                        _ if self.variant == Some(id) => 0x201,
                        _ => 1,
                    };
                    self.listing
                        .push_back((NS, notice(id, version, REMOTE, 1000 + id)));
                }
                self.listing.push_back((NS, ZERO.to_vec()));
            }
            Channel::Status => {
                let expected = match data {
                    [0, 5, 0, 0x2f, 0, 0, 0] => 11,
                    [
                        0,
                        6,
                        0,
                        0x38,
                        0,
                        16,
                        0,
                        1,
                        2,
                        0,
                        0,
                        1,
                        0x10,
                        8,
                        0,
                        1,
                        6,
                        b'S',
                        b'E',
                        b'C',
                        b'R',
                        b'E',
                        b'T',
                    ] => {
                        assert!(!self.activated);
                        self.activated = true;
                        11
                    }
                    [0, 1 | 12, 0, 0x2f, 0, 0, 0] => 11,
                    [0, 13, 0, 0x2e, 0, 4, 0, 1, 1, 0, 0] => {
                        assert!(self.allow_online && self.activated && !self.switched);
                        self.switched = true;
                        2
                    }
                    [0, 2 | 8 | 11, 0, 0x24, 0, 0, 0] => 3,
                    [0, 7 | 9 | 10, 0, 0x2d, 0, 0, 0] => 2,
                    [0, 3, 0, 0x20, 0, 0, 0] | [0, 4, 0, 0x21, 0, 0, 0] => 33,
                    _ => panic!("not a status request"),
                };
                assert_eq!(
                    to,
                    Address {
                        node: REMOTE,
                        port: 1000 + expected
                    }
                );
                let reply = match data[1] {
                    1 | 5 | 12 if let Some((a, p)) = self.lock => {
                        response(data[1], 0x2f, &[OK, (0x10, &card(a, p))])
                    }
                    1 | 5 | 12 if self.empty.is_some() => empty_card(data[1], self.empty.unwrap()),
                    5 => response(5, 0x2f, &[OK, (0x10, &card(1, 0))]),
                    6 => response(6, 0x38, &[OK]),
                    13 => response(13, 0x2e, &[OK]),
                    7 if self.allow_online => response(7, 0x2d, &[OK, (1, &[5])]),
                    1 | 12 if self.activated => {
                        let mut after = card(7, 3);
                        after[..2].fill(0);
                        response(data[1], 0x2f, &[OK, (0x10, &after)])
                    }
                    7 => response(7, 0x2d, &[OK, (1, &[3]), (0x10, &[5, 0]), (0x11, &[1])]),
                    8 | 11 => response(data[1], 0x24, &[OK, (1, &[0, 2, 2, 0, 1, 0])]),
                    9 | 10 => response(
                        data[1],
                        0x2d,
                        &[OK, (1, &[u8::from(self.empty.is_some())]), (0x11, &[0])],
                    ),
                    tx => normal(tx),
                };
                self.replies.push_back((to, reply));
            }
        }
        Ok(())
    }

    fn receive(&mut self, channel: Channel, buf: &mut [u8]) -> Result<Option<(Address, usize)>> {
        let queue = match channel {
            Channel::Wms => panic!("WMS outside daily"),
            Channel::Registry => &mut self.listing,
            Channel::Status => &mut self.replies,
            #[cfg(pr13_upstart)]
            Channel::Serving => &mut self.serving,
        };
        Ok(queue.pop_front().map(|(peer, packet)| {
            let size = packet.len().min(buf.len());
            buf[..size].copy_from_slice(&packet[..size]);
            (peer, size)
        }))
    }

    fn close(&mut self, channel: Channel) {
        self.closed.push(channel);
    }
    fn report(&mut self, args: fmt::Arguments<'_>) -> Result<()> {
        self.events.write_fmt(args).unwrap();
        Ok(())
    }
}

fn advance(obs: &mut Observer, io: &mut Mock, end: i64) {
    for tick in (obs.last + 100..=end).step_by(100) {
        assert!(obs.tick(io, tick, LOCAL, 1), "{}", io.events);
    }
}

fn start(io: &mut Mock, elapsed: i64) -> Observer {
    let mut obs = Observer::new();
    assert!(obs.tick(io, 1000, LOCAL, 1));
    advance(&mut obs, io, 1000 + elapsed);
    obs
}

fn terminal(obs: &mut Observer, io: &mut Mock, time: i64) {
    let count = io.sent.len();
    assert!(
        !obs.tick(io, time, LOCAL, 1),
        "phase {:?} at {}, {}",
        obs.phase,
        time,
        io.events
    );
    assert!(!obs.tick(io, time + 100, LOCAL, 1));
    assert_eq!(io.sent.len(), count);
    assert_eq!(obs.phase, Phase::Stopped);
    assert!(io.closed.ends_with(&[Channel::Status, Channel::Registry]));
    assert_eq!(io.events.matches("BASEBAND failed=").count(), 1);
    assert!(!io.events.contains("SECRET"));
}

#[test]
fn complete_snapshot() {
    let mut io = Mock::default();
    let mut obs = start(&mut io, LIST_MS - 100);
    assert!(io.sent.is_empty());
    advance(&mut obs, &mut io, 1000 + SNAPSHOT_MS - 100);
    assert_eq!(
        io.sent.iter().map(|(_, data)| data[4]).collect::<Vec<_>>(),
        [49, 11, 3, 26, 1, 5, 9, 33]
    );
    advance(&mut obs, &mut io, 275000);
    assert_eq!(obs.phase, Phase::Stable);
    assert_eq!(io.sent.len(), 12);
    assert_eq!(io.closed, [Channel::Status; 4]);
    assert_eq!(io.events.lines().count(), 15);
    assert!(!io.events.contains("SECRET"));
    assert!(io.events.contains("endpoint=wds versions=2/1\n"));
    assert!(
        io.events
            .contains("uim=ok cards=ready,absent gw_primary=none gw_secondary=none\n")
    );
    assert!(io.events.contains(
        "nas=ok state=registered cs=detached ps=attached radio=lte roaming=no cmcc=matched\n"
    ));
    assert!(
        io.events
            .contains("registration=ok state=registered access=wwan\n")
    );
    assert!(
        io.events
            .contains("services=ok sms=limited voice=unavailable ")
    );
    assert!(
        io.events
            .ends_with("complete=1 queries=4\nBASEBAND stable=1\n")
    );
    // Host acceptance consumes this output from the production loop.
    print!("{}", io.events);
}

#[test]
fn absent_or_non_default_services_do_not_receive_requests() {
    let mut io = Mock {
        omit: Some(33),
        variant: Some(11),
        ..Mock::default()
    };
    let obs = start(&mut io, STABLE_MS);
    assert_eq!(obs.phase, Phase::Stable);
    assert_eq!(io.sent.len(), 9);
    assert!(io.events.contains("uim=unselected\n"));
    assert!(
        io.events
            .contains("registration=missing\nBASEBAND services=missing\n")
    );
    let mut inv = Inventory::new();
    assert_eq!(
        inv.notice(LOCAL, Some(0), NS, &notice(49, 513, 3, 10)),
        Some(false)
    );
    for port in [11, 12] {
        assert_eq!(
            inv.notice(LOCAL, Some(1), NS, &notice(11, 1, 3, port)),
            Some(false)
        );
    }
    assert_eq!(inv.target(11), Err("unselected"));
}

#[test]
fn locked_cards_stop_at_the_first_read() {
    for (app, pin, name) in [
        (2, 1, "pin"),
        (3, 4, "puk"),
        (5, 5, "blocked"),
        (6, 0, "illegal"),
        (4, 3, "personalized"),
    ] {
        let mut io = Mock::default();
        let mut obs = start(&mut io, SNAPSHOT_MS);
        io.replies[0].1 = response(1, 0x2f, &[OK, (0x10, &card(app, pin))]);
        advance(&mut obs, &mut io, STABLE_MS + 1000);
        assert_eq!(obs.phase, Phase::Stable);
        assert_eq!(io.sent.len(), 9);
        assert!(io.events.contains(&format!(
            "cards={name},absent gw_primary=none gw_secondary=none\n"
        )));
        assert_eq!(io.events.matches("=locked\n").count(), 3);
    }
}

#[test]
fn ignores_identity_and_reports_no_sim_without_guessing_ims() {
    let data = [
        0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 1, 0, 0, 0, 0, 0, 0,
    ];
    let status = Read::Card
        .response(&response(1, 47, &[OK, (16, &data)]))
        .unwrap();
    assert_eq!(
        status.to_string(),
        "ok cards=absent gw_primary=none gw_secondary=none"
    );
    let limited = Read::Registration
        .response(&response(3, 32, &[OK, (18, &[3, 0, 0, 0])]))
        .unwrap();
    assert_eq!(limited.to_string(), "ok state=limited access=unknown");
    let empty = Read::Services.response(&response(4, 33, &[OK])).unwrap();
    assert_eq!(
        empty.to_string(),
        "ok sms=unknown voice=unknown sms_access=unknown voice_access=unknown"
    );
    let err = Read::Network
        .response(&response(2, 36, &[(2, &[1, 0, 42, 0]), (0x12, b"SECRET")]))
        .unwrap();
    assert_eq!(err.to_string(), "rejected cause=other");
}

#[test]
fn serving_match_is_private_and_only_applies_to_registered_3gpp() {
    let status = |registration: u8, network: u8, plmn: &[u8], pcs: Option<&[u8]>| {
        let system = [registration, 2, 1, network, 1, 8];
        let mut fields = vec![OK, (1, system.as_slice()), (0x12, plmn)];
        if let Some(pcs) = pcs {
            fields.push((0x27, pcs));
        }
        let msg = response(2, 0x24, &fields);
        let result = Read::Network.response(&msg).unwrap().to_string();
        assert!(!result.contains("SECRET") && !result.contains("460"));
        result
    };
    for mnc in [0, 2, 4, 7, 8] {
        let plmn = [0xcc, 1, mnc, 0, 0];
        assert!(status(1, 2, &plmn, Some(&plmn)).ends_with(" cmcc=matched"));
        assert!(status(1, 2, &plmn, None).ends_with(" cmcc=possible"));
    }
    let codes = [0xcc, 1, 0, 0, 0];
    let name = b"\xcc\x01\x00\x00\x06SECRET";
    for registration in [0, 2, 3, 4, 255] {
        assert!(!status(registration, 2, name, Some(&codes)).contains("cmcc"));
    }
    for kind in [0, 1, 3, 255] {
        assert!(!status(1, kind, name, Some(&codes)).contains("cmcc"));
    }
    for end in 0..name.len() {
        assert!(!status(1, 2, &name[..end], Some(&codes)).contains("cmcc"));
    }
    for mismatch in [
        [0xcc, 1, 1, 0, 0],
        [0xcc, 1, 0, 1, 0],
        [0xcd, 1, 0, 0, 0],
        [0xcc, 2, 0, 0, 0],
    ] {
        assert!(!status(1, 2, &mismatch, Some(&mismatch)).contains("cmcc"));
        assert!(!status(1, 2, name, Some(&mismatch)).contains("cmcc"));
    }
    for invalid in [1, 2, 255] {
        assert!(!status(1, 2, name, Some(&[0xcc, 1, 0, 0, invalid])).contains("cmcc"));
    }
    for end in 0..codes.len() {
        assert!(!status(1, 2, name, Some(&codes[..end])).contains("cmcc"));
    }
}

#[test]
fn broken_or_misdirected_qmi_never_becomes_status() {
    for (i, read) in READS.iter().enumerate() {
        let good = normal(i as u8 + 1);
        for pos in 0..good.len() {
            assert_eq!(read.response(&good[..pos]), None);
        }
        for pos in 0..7 {
            let mut bad = good.clone();
            bad[pos] ^= 1;
            assert_eq!(read.response(&bad), None);
        }
        for fields in [
            &[OK, OK][..],
            &[],
            &[(2, &[0, 0, 3, 0][..])],
            &[(2, &[1, 0, 0, 0][..])],
        ] {
            assert_eq!(read.response(&response(good[1], good[3], fields)), None);
        }
    }
    let data = card(7, 3);
    for n in 0..data.len() {
        assert_eq!(
            Read::Card.response(&response(1, 47, &[OK, (16, &data[..n])])),
            None
        );
    }
    assert_eq!(
        Read::Card.response(&response(1, 47, &[OK, (16, &[0xff; 9])])),
        None
    );
    assert_eq!(
        Read::Network.response(&response(2, 36, &[OK, (1, &[2, 1, 0, 2, 2, 8])])),
        None
    );
    assert_eq!(
        Read::Registration.response(&response(3, 32, &[OK, (18, &[2])])),
        None
    );
    assert_eq!(
        Read::Services.response(&response(4, 33, &[OK, (17, &[1, 0, 0, 0]), (17, &[0; 4])])),
        None
    );
}

#[test]
fn endpoint_loss_duplicate_or_invalid_listing_is_terminal() {
    for fault in 0..10 {
        let mut io = Mock::default();
        let mut obs = start(&mut io, LIST_MS);
        match fault {
            0 => io.listing[0].0.port = 7,
            1 => io.listing[0].0.node = REMOTE,
            2 => io.listing[0].1[0] = 5,
            3 => io.listing[0].1 = notice(49, 513, LOCAL, 10),
            4 => io.listing[0].1 = notice(49, 1, REMOTE, 10),
            5 => io.listing[0].1 = notice(49, 513, REMOTE, 0),
            6 => io.listing[0].1.push(0),
            7 => io.listing.push_back((NS, ZERO.to_vec())),
            8 => io.listing[0].1 = ZERO.to_vec(),
            _ => io.listing[1].1 = notice(49, 513, REMOTE, 10),
        }
        terminal(&mut obs, &mut io, 1100 + LIST_MS);
    }
    let mut io = Mock::default();
    let mut obs = start(&mut io, SNAPSHOT_MS);
    let mut removed = notice(11, 1, REMOTE, 1011);
    removed[0] = 5;
    io.listing.push_back((NS, removed));
    terminal(&mut obs, &mut io, 1100 + SNAPSHOT_MS);
    assert!(io.events.contains("failed=registry"));
}

#[test]
fn no_retry_on_guard_loss_timeouts_or_wrong_peers() {
    for fault in 0..8 {
        let mut io = Mock::default();
        let mut obs = start(&mut io, SNAPSHOT_MS);
        let mut now = obs.last + 100;
        match fault {
            0 => io.replies[0].0.node ^= 1,
            1 => io.replies[0].0.port ^= 1,
            2 => io.replies[0].1[1] ^= 1,
            3 => io.replies[0].1[0] = 4,
            4 => io.replies[0].1 = vec![0; 5000],
            5 => {
                io.replies.clear();
                now = 1000 + SNAPSHOT_MS + TIMEOUT_MS;
                advance(&mut obs, &mut io, now - 100);
            }
            6 => assert!(!obs.tick(&mut io, now, LOCAL, 0)),
            _ => io.fail_send = true,
        }
        terminal(&mut obs, &mut io, now);
    }
    let mut io = Mock::default();
    let mut obs = start(&mut io, LIST_MS);
    io.listing.pop_back();
    let deadline = 1000 + LIST_MS + TIMEOUT_MS;
    advance(&mut obs, &mut io, deadline - 100);
    terminal(&mut obs, &mut io, deadline);
}

#[test]
fn time_reversal_and_missing_guard_samples_are_terminal() {
    for time in [999, 2001] {
        let mut io = Mock::default();
        let mut obs = start(&mut io, 0);
        terminal(&mut obs, &mut io, time);
    }
}

fn card_faults(left: u8, right: u8) -> Vec<u8> {
    let mut payload = vec![0xff; 8];
    payload.extend([2, 2, 0, 0, 0, left, 0, 2, 0, 0, 0, right, 0]);
    response(1, 47, &[OK, (16, &payload)])
}

#[test]
fn card_errors_and_imsa_failures_are_separate() {
    let mut io = Mock::default();
    let mut obs = start(&mut io, SNAPSHOT_MS);
    io.replies[0].1 = card_faults(3, 6);
    advance(&mut obs, &mut io, SNAPSHOT_MS + 1100);
    io.replies[0].1 = response(2, 36, &[OK, (1, &[2, 2, 2, 0, 1, 0])]);
    advance(&mut obs, &mut io, SNAPSHOT_MS + 1200);
    io.replies[0].1 = response(3, 32, &[(2, &[1, 0, 52, 0]), (0x13, b"SECRET")]);
    advance(&mut obs, &mut io, SNAPSHOT_MS + 1300);
    io.replies[0].1 = response(4, 33, &[(2, &[1, 0, 94, 0])]);
    advance(&mut obs, &mut io, STABLE_MS + 1000);
    assert_eq!(obs.phase, Phase::Stable);
    assert!(!io.events.contains("SECRET"));
    assert!(
        io.events.contains(
            "cards=error-no-atr,error-possibly-removed gw_primary=none gw_secondary=none\n"
        )
    );
    assert!(
        io.events.contains(
            "nas=ok state=searching cs=detached ps=detached radio=none roaming=unknown\n"
        )
    );
    assert!(
        io.events
            .contains("registration=rejected cause=device-not-ready\n")
    );
    assert!(
        io.events
            .contains("services=rejected cause=not-supported\n")
    );
    print!("{}", io.events);
}

#[test]
fn voltage_mismatch_stops_and_an_error_code_cannot_request_a_pin() {
    for packet in [card_faults(4, 1), card_faults(0, 4)] {
        let mut io = Mock::default();
        let mut obs = start(&mut io, SNAPSHOT_MS);
        io.replies[0].1 = packet;
        terminal(&mut obs, &mut io, SNAPSHOT_MS + 1100);
        assert_eq!(io.sent.len(), 9);
        assert!(io.events.contains("BASEBAND failed=card-voltage\n"));
    }
    for code in [11, 12, 35, 36, 104, 105, 106, 107] {
        let mut io = Mock::default();
        let mut obs = start(&mut io, SNAPSHOT_MS);
        io.replies[0].1 = response(1, 47, &[(2, &[1, 0, code, 0])]);
        advance(&mut obs, &mut io, STABLE_MS + 1000);
        assert_eq!(io.sent.len(), 9);
        assert!(io.events.contains("uim=rejected cause=pin-restricted\n"));
        assert_eq!(io.events.matches("=locked\n").count(), 3);
    }
}

#[test]
fn ready_application_cannot_hide_other_restrictions() {
    let check = |data: &[u8], expected: &str, restricted| {
        let packet = response(1, 47, &[OK, (16, data)]);
        let status = Read::Card.response(&packet).unwrap();
        assert_eq!(
            status.to_string(),
            format!("ok cards={expected},absent gw_primary=none gw_secondary=none")
        );
        assert_eq!(status.locked(), restricted);
    };
    let mut data = card(7, 3);
    data[10] = 4; // UPIN blocked, PIN1 disabled
    data[28] = 1; // UPIN replaces PIN1
    check(&data, "puk", true);
    data[10] = 2;
    check(&data, "ready", false);
    data[17] = 1; // personalization still in progress
    check(&data, "unknown", false);
    for state in 3..=5 {
        data[17] = state;
        check(&data, "personalized", true);
    }
    let mut data = card(7, 3);
    data[15] = 5; // ISIM by itself cannot establish readiness
    check(&data, "present", false);
    data[16] = 2;
    check(&data, "pin", true);
    let ready = card(7, 3);
    for (first, second) in [(&ready, &data), (&data, &ready)] {
        let mut both = first[..35].to_vec();
        both[14] = 2;
        both.extend_from_slice(&second[15..]);
        check(&both, "pin", true);
    }
}

#[test]
fn gw_resolution_uses_the_exact_logical_card_and_application() {
    let detected = card(1, 0);
    let ready = card(7, 3);
    let mut two = detected[..35].to_vec();
    two[14] = 2; // ISIM followed by USIM
    two[15] = 5;
    two.extend_from_slice(&detected[15..35]);
    two.extend_from_slice(&ready[9..35]); // second card, single USIM
    let check = |mut bytes: Vec<u8>, primary: u16, secondary: u16, result: &str| {
        bytes[0..2].copy_from_slice(&primary.to_le_bytes());
        bytes[2..4].fill(0); // unrelated 1x indices
        bytes[4..6].copy_from_slice(&secondary.to_le_bytes());
        bytes[6..8].fill(0);
        let msg = response(1, 47, &[OK, (16, &bytes)]);
        let summary = Read::Card.response(&msg).unwrap().to_string();
        assert_eq!(summary, result);
        assert!(!summary.contains("SECRET"));
    };
    check(
        two.clone(),
        1,
        0x100,
        "ok cards=initializing,ready gw_primary=first gw_secondary=second",
    );
    check(
        two.clone(),
        0x100,
        1,
        "ok cards=initializing,ready gw_primary=second gw_secondary=first",
    );
    check(
        two.clone(),
        0,
        0x101,
        "ok cards=initializing,ready gw_primary=unresolved gw_secondary=unresolved",
    );
    check(
        two,
        0xffff,
        0xffff,
        "ok cards=initializing,ready gw_primary=none gw_secondary=none",
    );
    check(
        detected,
        0,
        0x100,
        "ok cards=initializing,absent gw_primary=first gw_secondary=unresolved",
    );
    check(
        ready,
        0x200,
        0xff00,
        "ok cards=ready,absent gw_primary=unresolved gw_secondary=unresolved",
    );
    check(
        card(2, 1),
        0,
        0xffff,
        "ok cards=pin,absent gw_primary=first gw_secondary=none",
    );
}

#[test]
fn detected_card_alone_cannot_prove_a_primary_gw_session() {
    // These synthetic replies deliberately have the same older card
    // summary. Only the provisioning indices distinguish the two cases.
    for (selector, label) in [(u16::MAX, "none"), (0, "first")] {
        let mut data = card(1, 0);
        data[0..2].copy_from_slice(&selector.to_le_bytes());
        data[35..].copy_from_slice(&[2, 0, 0, 0, 3, 0]);
        let mut io = Mock::default();
        let mut obs = start(&mut io, SNAPSHOT_MS);
        io.replies[0].1 = response(1, 47, &[OK, (16, &data)]);
        advance(&mut obs, &mut io, STABLE_MS + 1000);
        assert!(io.events.contains(&format!(
            "uim=ok cards=initializing,error-no-atr gw_primary={label} gw_secondary=none\n"
        )));
        assert!(!io.events.contains("SECRET"));
        assert_eq!(io.sent.len(), 12);
        assert_eq!(obs.phase, Phase::Stable);
    }
}

#[test]
fn error_classes_are_bounded_even_for_vendor_values() {
    for (code, name) in [
        (0, "unknown"),
        (1, "power-down"),
        (2, "poll"),
        (3, "no-atr"),
        (4, "voltage-mismatch"),
        (5, "parity"),
        (6, "possibly-removed"),
        (7, "technical"),
        (255, "other"),
    ] {
        let label = Read::Card.response(&card_faults(code, 255)).unwrap();
        assert_eq!(
            label.to_string(),
            format!("ok cards=error-{name},error-other gw_primary=none gw_secondary=none")
        );
    }
    for (code, name) in [
        (1u16, "malformed"),
        (3, "internal"),
        (7, "invalid-client"),
        (13, "no-network"),
        (14, "call-failed"),
        (16, "not-provisioned"),
        (17, "missing-argument"),
        (23, "device-in-use"),
        (24, "network-unsupported"),
        (25, "device-unsupported"),
        (31, "invalid-service"),
        (34, "authentication-failed"),
        (35, "pin-restricted"),
        (36, "pin-restricted"),
        (37, "uim-uninitialized"),
        (46, "general"),
        (48, "invalid-argument"),
        (50, "no-entry"),
        (52, "device-not-ready"),
        (53, "network-not-ready"),
        (65, "session-inactive"),
        (66, "session-invalid"),
        (67, "session-ownership"),
        (69, "disabled"),
        (70, "invalid-operation"),
        (71, "invalid-command"),
        (74, "information-unavailable"),
        (81, "extended-internal"),
        (82, "access-denied"),
        (90, "incompatible-state"),
        (93, "no-radio"),
        (94, "not-supported"),
        (95, "no-subscription"),
        (100, "invalid-session-type"),
        (102, "no-sim"),
        (104, "pin-restricted"),
        (105, "pin-restricted"),
        (115, "no-permission"),
        (116, "too-soon"),
        (117, "time-not-acquired"),
        (118, "operation-in-progress"),
        (0x0134, "other"),
        (65535, "other"),
    ] {
        let [a, b] = code.to_le_bytes();
        let msg = response(3, 32, &[(2, &[1, 0, a, b]), (19, b"SECRET")]);
        let status = Read::Registration.response(&msg).unwrap();
        assert_eq!(status.to_string(), format!("rejected cause={name}"));
        println!("QMI {status}");
    }
}

#[test]
fn reject_control_alias_and_a_gap_from_zero() {
    let mut io = Mock::default();
    let mut obs = start(&mut io, LIST_MS);
    io.listing[0].1 = notice(49, 513, REMOTE, 65535);
    terminal(&mut obs, &mut io, LIST_MS + 1100);
    let mut io = Mock::default();
    let mut obs = Observer::new();
    assert!(obs.tick(&mut io, 0, LOCAL, 1));
    terminal(&mut obs, &mut io, 1001);
}

fn inspecting(io: &mut Mock) -> Observer {
    let mut obs = Observer::new();
    obs.activate = true;
    assert!(obs.tick(io, 1000, LOCAL, 1));
    advance(&mut obs, io, 41000);
    assert!(matches!(obs.phase, Phase::Inspect(_)));
    obs
}

#[test]
fn primary_activation() {
    let mut io = Mock::default();
    let mut obs = inspecting(&mut io);
    advance(&mut obs, &mut io, 275000);
    assert_eq!(obs.phase, Phase::Stable);
    assert_eq!(
        io.sent[9..].iter().map(|(_, b)| b[1]).collect::<Vec<_>>(),
        [7, 8, 5, 6, 9, 1, 2, 3, 4, 10, 11]
    );
    assert!(io.events.contains("activation=accepted\n"));
    assert!(
        io.events
            .contains("cards=ready,absent gw_primary=first gw_secondary=none")
    );
    assert!(!io.events.contains("SECRET"));
    print!("{}", io.events);
}

#[test]
fn no_replacement_or_guessing() {
    for (offset, value) in [
        (0, 0),
        (4, 0),
        (9, 0),
        (15, 1),
        (15, 5),
        (16, 2),
        (16, 7),
        (17, 4),
        (28, 2),
        (29, 1),
        (35, 1),
    ] {
        let mut input = card(1, 0);
        input[offset] = value;
        let packet = response(5, 0x2f, &[OK, (0x10, &input)]);
        assert!(qmi::activation::inspect(&packet).unwrap().1.is_none());
    }
    let mut two = card(1, 0);
    two[14] = 2;
    two.splice(35..35, card(1, 0)[15..35].iter().copied());
    let packet = response(5, 0x2f, &[OK, (0x10, &two)]);
    assert!(qmi::activation::inspect(&packet).unwrap().1.is_none());
    for length in [0, 4, 17, 255] {
        assert!(qmi::activation::request(&vec![1; length], &mut [0; 33]).is_none());
    }
    let mut io = Mock::default();
    let mut obs = inspecting(&mut io);
    let mut active = card(1, 0);
    active[..2].fill(0);
    io.replies[0].1 = response(5, 0x2f, &[OK, (0x10, &active)]);
    advance(&mut obs, &mut io, 275000);
    assert!(io.events.contains("activation=skipped\n"));
    assert!(!io.activated);
}

#[test]
fn no_retry_on_failed_activation() {
    for fault in 0..6 {
        let mut io = Mock::default();
        let mut obs = inspecting(&mut io);
        match fault {
            0 => io.replies[0].0.node = LOCAL,
            1 => io.replies[0].1 = response(5, 0x2f, &[OK, (0x10, &card(2, 1))]),
            2 => io.fail_send = true,
            _ => {
                advance(&mut obs, &mut io, 41100);
                match fault {
                    3 => io.replies[0].1 = response(6, 0x38, &[(2, &[1, 0, 70, 0])]),
                    4 => io.replies[0].1 = response(5, 0x38, &[OK]),
                    _ => {
                        io.replies.clear();
                        advance(&mut obs, &mut io, 46000);
                    }
                }
            }
        }
        let time = obs.last + 100;
        terminal(&mut obs, &mut io, time);
        assert_eq!(io.activated, fault >= 3);
    }
}

#[test]
fn dms_modes_and_optional_data_are_distinct() {
    for (raw, name) in [
        (0, "online"),
        (1, "low-power"),
        (2, "factory-test"),
        (3, "offline"),
        (4, "reset"),
        (5, "shutting-down"),
        (6, "persistent-low-power"),
        (7, "mode-only-low-power"),
        (8, "unknown"),
        (255, "unknown"),
    ] {
        let packet = response(9, 0x2d, &[OK, (1, &[raw]), (0x19, b"SECRET")]);
        let status = Read::Mode.response(&packet).unwrap().to_string();
        assert_eq!(
            status,
            format!("ok mode={name} restricted=unknown reason=unknown")
        );
        assert!(Read::ModeLate.response(&packet).is_none());
    }
    for (raw, reason) in [
        (0, "none"),
        (1, "host-image"),
        (2, "pri-image"),
        (4, "pri-version"),
        (8, "memory-full"),
        (0x8012, "pri-image,other"),
    ] {
        let bits = u16::to_le_bytes(raw);
        let packet = response(7, 0x2d, &[OK, (1, &[3]), (0x10, &bits), (0x11, &[0])]);
        assert_eq!(
            Read::ModeBefore.response(&packet).unwrap().to_string(),
            format!("ok mode=offline restricted=no reason={reason}")
        );
    }
    for packet in [
        response(9, 0x2d, &[OK]),
        response(9, 0x2e, &[OK, (1, &[0])]),
        response(9, 0x2d, &[OK, (1, &[0, 0])]),
        response(9, 0x2d, &[OK, (1, &[3]), (0x10, &[1])]),
        response(9, 0x2d, &[OK, (1, &[1]), (0x11, &[2])]),
        response(9, 0x2d, &[OK, (1, &[0]), (1, &[1])]),
    ] {
        assert!(Read::Mode.response(&packet).is_none());
    }
}

#[test]
fn no_query_to_an_alternate_dms_instance() {
    let mut io = Mock {
        variant: Some(qrtr::DMS),
        ..Mock::default()
    };
    let mut obs = inspecting(&mut io);
    advance(&mut obs, &mut io, 275000);
    assert_eq!(io.events.matches("=unselected\n").count(), 3);
    assert!(io.events.contains("complete=1 queries=6\n"));
    assert!(io.sent.iter().all(|(peer, _)| peer.port != 1002));
}

fn start_online(io: &mut Mock) -> Observer {
    let mut obs = Observer::new();
    obs.activate = true;
    obs.enable_online = true;
    assert!(obs.tick(io, 1000, LOCAL, 1));
    advance(&mut obs, io, 61000);
    assert!(matches!(obs.phase, Phase::CheckPrimary(_)));
    obs
}

#[test]
fn primary_then_online() {
    let mut io = Mock {
        allow_online: true,
        ..Mock::default()
    };
    let mut obs = start_online(&mut io);
    advance(&mut obs, &mut io, 275000);
    assert_eq!(obs.phase, Phase::Stable);
    assert_eq!(
        io.sent[9..].iter().map(|(_, b)| b[1]).collect::<Vec<_>>(),
        [7, 8, 5, 6, 12, 13, 9, 1, 2, 3, 4, 10, 11]
    );
    assert!(io.events.contains("BASEBAND online=accepted\n"));
    assert!(!io.events.contains("SECRET"));
    print!("{}", io.events);
}

#[cfg(pr13_upstart)]
pub(super) mod uim_io {
    use super::Result;

    pub struct Uim {
        pub state: Option<[u8; 5]>,
        pub trigger: bool,
        pub writes: usize,
    }

    impl Uim {
        pub const fn new() -> Self {
            Self {
                state: None,
                trigger: false,
                writes: 0,
            }
        }

        pub fn requested(&self) -> bool {
            self.trigger
        }

        pub fn publish(&mut self, _: i64, state: [u8; 5]) -> Result<()> {
            self.writes += 1;
            self.state = Some(state);
            Ok(())
        }

        pub fn withdraw(&mut self) -> Result<()> {
            self.state = None;
            Ok(())
        }
    }
}

#[cfg(pr13_upstart)]
#[test]
fn cold_imsa_before_commands() {
    for extra in [false, true] {
        let mut io = Mock {
            allow_online: true,
            omit: Some(qrtr::IMSA),
            ..Mock::default()
        };
        let mut obs = Observer::new();
        obs.accelerated = true;
        obs.activate = true;
        obs.enable_online = true;
        assert!(obs.tick(&mut io, 1000, LOCAL, 1));
        advance(&mut obs, &mut io, 3000);
        assert!(obs.waiting_imsa && !io.activated);
        io.listing
            .push_back((NS, notice(qrtr::IMSA, 1, REMOTE, 1033)));
        if extra {
            io.listing
                .push_back((NS, notice(qrtr::IMSA, 1, REMOTE, 1033)));
            terminal(&mut obs, &mut io, 3100);
        } else {
            advance(&mut obs, &mut io, 7500);
            assert!(io.activated && io.switched);
            assert!(!obs.waiting_imsa);
        }
    }
}

#[cfg(pr13_upstart)]
#[test]
fn daily_without_a_subscription_keeps_wlan_and_the_serving_feed() {
    for empty in [Some(0), Some(2), None] {
        let mut io = Mock {
            allow_online: true,
            empty,
            ..Mock::default()
        };
        io.low = empty.is_some();
        let mut obs = Observer::new();
        obs.accelerated = true;
        obs.activate = true;
        obs.enable_online = true;
        obs.daily_desktop = true;
        assert!(obs.tick(&mut io, 1000, LOCAL, 1));
        advance(&mut obs, &mut io, 280000);
        let absent = empty.is_some();
        assert_eq!(io.activated, !absent);
        assert_eq!(io.switched, !absent);
        assert!(io.cycle.is_empty());
        assert!(obs.feed.output.writes >= 20);
        assert!(io.events.contains("BASEBAND stable=1"));
        assert_eq!(io.events.contains("BASEBAND cellular=absent\n"), absent);
        if empty == Some(0) {
            print!("{}", io.events);
        }
        if absent {
            assert_eq!(obs.feed.output.state, Some([1, 0, 0, 0, 0]));
            assert!(!io.events.contains("BASEBAND snapshot="));
        } else {
            assert_eq!(obs.feed.output.state, Some([2, 1, 1, 4, 180]));
        }
    }
}

#[cfg(pr13_upstart)]
fn daily(io: &mut Mock) -> Observer {
    let mut obs = Observer::new();
    io.allow_online = true;
    obs.accelerated = true;
    obs.activate = true;
    obs.enable_online = true;
    obs.daily_desktop = true;
    assert!(obs.tick(io, 1000, LOCAL, 1));
    obs
}

#[cfg(pr13_upstart)]
#[test]
fn locked_card_is_observed_without_provisioning() {
    for (lock, code) in [((2, 1), 2), ((3, 4), 3)] {
        let mut io = Mock {
            lock: Some(lock),
            ..Mock::default()
        };
        let mut obs = daily(&mut io);
        advance(&mut obs, &mut io, 280000);
        assert!(!io.activated && !io.switched && io.cycle.is_empty());
        assert_eq!(obs.feed.output.state, Some([2, code, 0, 0, 0]));
        if code == 2 {
            print!("{}", io.events);
        }
        assert!(io.events.contains("BASEBAND cellular=locked\n"));
        assert!(io.events.contains("BASEBAND stable=1"));
        assert!(!io.events.contains("BASEBAND snapshot="));
    }
}

#[cfg(pr13_upstart)]
#[test]
fn daily_registration_can_arrive_after_ninety_seconds_or_never() {
    for recover in [true, false] {
        let mut io = Mock {
            searching: true,
            ..Mock::default()
        };
        let mut obs = daily(&mut io);
        advance(&mut obs, &mut io, 135000);
        assert_eq!(obs.feed.output.state, Some([2, 1, 3, 0, 0]));
        assert!(!io.events.contains("BASEBAND snapshot="));
        io.searching = !recover;
        advance(&mut obs, &mut io, 280000);
        assert_eq!(obs.feed.packet, recover);
        if !recover {
            print!("{}", io.events);
        }
        assert_eq!(
            io.events.matches("BASEBAND snapshot=").count(),
            recover as usize
        );
        assert_eq!(io.events.contains("cellular=unavailable"), !recover);
        assert!(io.events.contains("BASEBAND stable=1"));
        assert!(io.activated && io.switched && io.cycle.is_empty());
    }
}

#[cfg(pr13_upstart)]
#[test]
fn another_carrier_is_visible_without_a_cmnet_session() {
    for roaming in [true, false] {
        let mut io = Mock {
            foreign: Some(roaming),
            ..Mock::default()
        };
        let mut obs = daily(&mut io);
        advance(&mut obs, &mut io, 145_000);
        let registered = if roaming { 2 } else { 1 };
        assert_eq!(obs.feed.output.state, Some([2, 1, registered, 4, 180]));
        assert!(!obs.feed.packet && !io.events.contains("BASEBAND snapshot="));
        io.foreign = None;
        advance(&mut obs, &mut io, 175_000);
        assert!(obs.feed.packet);
        assert_eq!(io.events.matches("BASEBAND snapshot=").count(), 1);
        assert!(io.cycle.is_empty());
    }
}

#[cfg(pr13_upstart)]
#[test]
fn daily_packet_eligibility_tracks_the_current_sample() {
    let mut io = Mock::default();
    let mut obs = daily(&mut io);
    advance(&mut obs, &mut io, 30_000);
    assert!(obs.feed.packet);
    io.searching = true;
    advance(&mut obs, &mut io, 70_000);
    assert!(!obs.feed.packet);
    assert_eq!(obs.feed.output.state, Some([2, 1, 3, 0, 0]));
    io.searching = false;
    advance(&mut obs, &mut io, 110_000);
    assert!(obs.feed.packet);
    assert_eq!(io.events.matches("BASEBAND online=accepted").count(), 1);
    assert_eq!(io.events.matches("BASEBAND activation=accepted").count(), 1);
    assert!(io.cycle.is_empty());
}

#[cfg(pr13_upstart)]
#[test]
fn missing_uim_does_not_disable_the_hardware_monitor() {
    let mut io = Mock {
        omit: Some(qrtr::UIM),
        ..Mock::default()
    };
    let mut obs = daily(&mut io);
    advance(&mut obs, &mut io, 280000);
    assert_eq!(obs.phase, Phase::Unavailable);
    assert!(!io.activated && !io.switched);
    assert_eq!(
        io.events.matches("cellular=isolated cause=missing").count(),
        1
    );
    assert!(!obs.tick(&mut io, 280100, LOCAL, 0));
    assert!(io.events.contains("failed=guard"));
}

#[cfg(pr13_upstart)]
#[test]
fn initial_read_timeout_can_be_isolated_but_activation_timeout_is_terminal() {
    for tx in [5, 6] {
        let mut io = Mock::default();
        let mut obs = daily(&mut io);
        while obs.last < 10_000 && io.replies.front().map(|(_, reply)| reply[1]) != Some(tx) {
            let next = obs.last + 100;
            advance(&mut obs, &mut io, next);
        }
        assert_eq!(io.replies.pop_front().unwrap().1[1], tx);
        let deadline = obs.origin.unwrap().0 + obs.deadline;
        advance(&mut obs, &mut io, deadline - 100);
        if tx == 5 {
            advance(&mut obs, &mut io, 120_000);
            assert_eq!(obs.phase, Phase::Unavailable);
            assert!(!io.activated);
        } else {
            terminal(&mut obs, &mut io, deadline);
            assert!(io.activated);
        }
        assert!(!io.switched);
    }
}

#[cfg(pr13_upstart)]
#[test]
fn early_primary_then_loss_and_recovery_are_observed_once() {
    let mut io = Mock {
        allow_online: true,
        ..Mock::default()
    };
    let mut obs = Observer::new();
    obs.accelerated = true;
    obs.activate = true;
    obs.enable_online = true;
    assert!(obs.tick(&mut io, 1000, LOCAL, 1));
    advance(&mut obs, &mut io, 6500);
    assert_eq!(obs.feed.output.state, Some([2, 1, 1, 4, 180]));
    assert!(io.cycle.is_empty());
    obs.feed.output.trigger = true;
    advance(&mut obs, &mut io, 10000);
    assert_eq!(obs.feed.output.state, Some([1, 1, 0, 0, 0]));
    assert!(io.events.contains("bars=0 detached=1"));
    advance(&mut obs, &mut io, 280000);
    assert_eq!(obs.feed.output.state, Some([2, 1, 1, 4, 180]));
    assert_eq!(
        io.cycle,
        [
            vec![0, 21, 0, 0x2e, 0, 4, 0, 1, 1, 0, 1],
            vec![0, 22, 0, 0x2e, 0, 4, 0, 1, 1, 0, 0]
        ]
    );
}

#[cfg(pr13_upstart)]
#[test]
fn uim_requires_both_card_reads_and_withdraws_on_loss() {
    for (first, second, interrupted) in [
        (false, true, false),
        (true, false, false),
        (true, true, false),
        (true, true, true),
    ] {
        let mut io = Mock {
            allow_online: true,
            ..Mock::default()
        };
        let mut obs = start_online(&mut io);
        if !first {
            io.replies[0].1 = response(12, 0x2f, &[OK, (0x10, &card(7, 3))]);
        }
        advance(&mut obs, &mut io, 61_400);
        assert_eq!(obs.feed.output.writes, 0);
        if !second {
            assert_eq!(io.serving[0].1[1], 12);
            io.serving[0].1 = response(12, 0x2f, &[OK, (0x10, &card(7, 3))]);
        }
        advance(&mut obs, &mut io, 62_000);
        let expected = if first && second {
            [2, 1, 1, 4, 180]
        } else {
            [2, 0, 0, 0, 0]
        };
        assert_eq!(obs.feed.output.state, Some(expected));
        advance(&mut obs, &mut io, 262_000);
        assert_eq!(obs.phase, Phase::Stable);
        assert_eq!(obs.feed.output.writes, 21);
        assert_eq!(
            obs.feed.output.state,
            Some(if first {
                [2, 1, 1, 4, 180]
            } else {
                [2, 0, 0, 0, 0]
            })
        );
        if interrupted {
            assert!(!obs.tick(&mut io, 262_100, LOCAL, 0));
            assert_eq!(obs.feed.output.state, None);
        }
    }
}

#[cfg(pr13_upstart)]
#[test]
fn serving_reset_on_missing_or_wrong_peer() {
    for late in [false, true] {
        let mut io = Mock {
            allow_online: true,
            ..Mock::default()
        };
        let mut obs = start_online(&mut io);
        advance(&mut obs, &mut io, 71_300);
        assert_eq!(obs.feed.output.state, Some([2, 1, 1, 4, 180]));
        if late {
            io.serving.clear();
            advance(&mut obs, &mut io, 76_200);
        } else {
            io.serving[0].0.node = LOCAL;
        }
        let next = obs.last + 100;
        terminal(&mut obs, &mut io, next);
        assert_eq!(obs.feed.output.state, None);
    }
}

#[test]
fn online_requires_primary_and_no_restriction() {
    for fault in 0..6 {
        let mut io = Mock {
            allow_online: fault != 0,
            ..Mock::default()
        };
        let mut obs = start_online(&mut io);
        if fault != 0 {
            let mut input = card(7, 3);
            input[..2].fill(0);
            match fault {
                1 => input[16] = 1,
                2 => input[0] = 1,
                3 => input[4] = 0,
                4 => input[15] = 1,
                _ => input[35] = 1,
            }
            io.replies[0].1 = response(12, 0x2f, &[OK, (0x10, &input)]);
        }
        advance(&mut obs, &mut io, 275000);
        assert!(!io.switched);
        assert!(io.events.contains("online=skipped"));
    }
}

#[test]
fn online_is_never_repeated() {
    for fault in 0..5 {
        let mut io = Mock {
            allow_online: true,
            ..Mock::default()
        };
        let mut obs = start_online(&mut io);
        if fault == 0 {
            assert!(!obs.tick(&mut io, 61100, LOCAL, 0));
            assert!(!io.switched);
            continue;
        }
        advance(&mut obs, &mut io, 61100);
        assert!(io.switched);
        match fault {
            1 => io.replies[0].0.node = LOCAL,
            2 => io.replies[0].1 = response(13, 0x2d, &[OK]),
            3 => {
                io.replies.clear();
                advance(&mut obs, &mut io, 91000);
            }
            _ => {
                io.replies[0].1 = response(13, 0x2e, &[(2, &[1, 0, 70, 0])]);
                advance(&mut obs, &mut io, 275000);
                assert!(io.events.contains("online=invalid-operation"));
                continue;
            }
        }
        let next = obs.last + 100;
        terminal(&mut obs, &mut io, next);
    }
}

#[derive(Default)]
struct CallIo {
    sent: Vec<Vec<u8>>,
    replies: VecDeque<Vec<u8>>,
    events: String,
    closed: bool,
}

const VOICE_PEER: Address = Address {
    node: REMOTE,
    port: 17,
};

impl Io for CallIo {
    fn send(&mut self, channel: Channel, to: Address, data: &[u8]) -> Result<()> {
        assert_eq!((channel, to), (Channel::Status, VOICE_PEER));
        assert!(!self.closed);
        self.sent.push(data.to_vec());
        Ok(())
    }
    fn receive(&mut self, channel: Channel, data: &mut [u8]) -> Result<Option<(Address, usize)>> {
        assert_eq!(channel, Channel::Status);
        Ok(self.replies.pop_front().map(|b| {
            data[..b.len()].copy_from_slice(&b);
            (VOICE_PEER, b.len())
        }))
    }
    fn close(&mut self, channel: Channel) {
        assert_eq!(channel, Channel::Status);
        self.closed = true;
    }
    fn report(&mut self, text: fmt::Arguments<'_>) -> Result<()> {
        self.events.write_fmt(text).unwrap();
        Ok(())
    }
}

fn voice_setup() -> (voice::Session, Inventory, CallIo) {
    let mut i = Inventory::new();
    for (service, version, port) in [(0x31, 0x201, 11), (9, 0x102, 16), (9, 2, 17)] {
        let index = LOOKUPS.iter().position(|x| x.1 == service);
        assert_eq!(
            i.notice(LOCAL, index, NS, &notice(service, version, REMOTE, port)),
            Some(false)
        );
        if port == 16 {
            assert_eq!(i.voice(), Err("unselected"));
        }
    }
    assert_eq!(i.target(9), Err("unselected"));
    let mut session = voice::Session::new();
    let mut io = CallIo::default();
    session.online = true;
    session.observe(&qmi::Status::Mode {
        mode: "online",
        restricted: "no",
        reasons: None,
    });
    session.observe(&qmi::Status::Cards {
        states: ["ready", "absent"],
        gw: ["first", "none"],
    });
    for cs in ["detached", "attached"] {
        session.observe(&qmi::Status::Network {
            state: "registered",
            cs,
            ps: "attached",
            radio: "lte",
            roaming: "no",
            cmcc: Some("matched"),
        });
        if cs == "detached" {
            assert_eq!(session.begin(&mut io, &i, 0), Err("registration"));
        }
    }
    session.begin(&mut io, &i, 0).unwrap();
    assert_eq!(io.sent[0], [0, 1, 0, 3, 0, 4, 0, 0x13, 1, 0, 1]);
    io.replies.push_back(response(1, 3, &[OK]));
    assert!(!session.poll(&mut io, &i, 0).unwrap());
    assert_eq!(io.sent[1], [0, 2, 0, 0x2f, 0, 0, 0]);
    (session, i, io)
}

#[test]
fn voice_single_call_and_confirmed_release() {
    let (mut s, i, mut io) = voice_setup();
    for (now, msg, info) in [
        (1, 0x2f, &[0][..]),
        (2, 0x20, &[42]),
        (3, 0x2f, &[1, 42, 3, 0, 1, 2, 0, 0]),
        (3004, 0x2f, &[1, 42, 3, 0, 1, 2, 0, 0]),
        (3005, 0x21, &[42]),
        (3007, 0x2f, &[0]),
    ] {
        if now == 3004 || now == 3007 {
            assert!(!s.poll(&mut io, &i, now - 1).unwrap());
        }
        io.replies.push_back(response(
            io.sent.len() as u8,
            msg,
            &[OK, (0x10, info), (0x11, b"SECRET")],
        ));
        assert_eq!(s.poll(&mut io, &i, now), Ok(now == 3007));
    }
    assert_eq!(io.sent[2], b"\0\x03\0\x20\0\x08\0\x01\x05\x0010086");
    assert_eq!(io.sent[5], [0, 6, 0, 0x21, 0, 4, 0, 1, 1, 0, 42]);
    assert_eq!(io.sent.len(), 7);
    assert!(io.closed);
    assert_eq!(
        io.events,
        "VOICE notifications=enabled\nVOICE idle=before\nVOICE dial=sent\nVOICE dial=accepted\nVOICE state=active mode=gsm type=voice\nVOICE hangup=sent\nVOICE hangup=accepted\nVOICE idle=after\n"
    );
}

#[test]
fn voice_lte_ip_waits_for_conversation_and_checks_local_release() {
    let (mut s, inv, mut io) = voice_setup();
    io.replies.push_back(response(2, 0x2f, &[OK]));
    io.replies.push_back(response(3, 0x20, &[OK, (0x10, &[7])]));
    for now in 1..=2 {
        assert_eq!(s.poll(&mut io, &inv, now), Ok(false));
    }
    // Originating and alerting can last longer than the conversation timer.
    for (now, state) in [(3, 1), (3000, 5), (4500, 3), (7499, 3), (7800, 3)] {
        if now > 3 {
            assert_eq!(s.poll(&mut io, &inv, now - 1), Ok(false));
        }
        assert_eq!(io.sent.last().unwrap()[3], 0x2f);
        io.replies.push_back(response(
            io.sent.len() as u8,
            0x2f,
            &[OK, (0x10, &[1, 7, state, 2, 1, 4, 0, 0])],
        ));
        assert_eq!(s.poll(&mut io, &inv, now), Ok(false));
        assert_eq!(io.sent.last().unwrap()[3] == 0x21, now == 7800);
    }
    io.replies.push_back(response(9, 0x21, &[OK, (0x10, &[7])]));
    assert_eq!(s.poll(&mut io, &inv, 7801), Ok(false));
    assert_eq!(s.poll(&mut io, &inv, 7802), Ok(false));
    io.replies.push_back(response(
        10,
        0x2f,
        &[OK, (0x10, &[0]), (0x18, &[1, 7, 29, 0])],
    ));
    assert_eq!(s.poll(&mut io, &inv, 7803), Ok(true));
    assert!(io.closed);
    assert!(io.events.ends_with(concat!(
        "VOICE state=originating mode=lte type=ip\n",
        "VOICE state=alerting mode=lte type=ip\n",
        "VOICE state=active mode=lte type=ip\n",
        "VOICE hangup=sent\nVOICE hangup=accepted\nVOICE end=local\nVOICE idle=after\n"
    )));
}

#[test]
fn voice_does_not_disturb_other_calls_or_repeat() {
    for info in [
        &[1, 42, 2, 0, 2, 4, 0, 0][..],
        &[1, 0],
        &[2, 1, 9, 0, 1, 2, 0, 0, 1, 9, 0, 1, 2, 0, 0],
    ] {
        let (mut s, i, mut io) = voice_setup();
        io.replies.push_back(response(2, 0x2f, &[OK, (0x10, info)]));
        assert!(s.poll(&mut io, &i, 10).is_err());
        s.abort(&mut io, &i);
        assert_eq!(io.sent.len(), 2);
    }
    for unowned in [true, false] {
        let (mut s, i, mut io) = voice_setup();
        io.replies.push_back(response(2, 0x2f, &[OK]));
        io.replies.push_back(response(3, 0x20, &[OK, (0x10, &[5])]));
        for now in 1..=2 {
            assert!(!s.poll(&mut io, &i, now).unwrap());
        }
        if unowned {
            io.replies
                .push_back(response(4, 0x2f, &[OK, (0x10, &[1, 5, 2, 0, 2, 2, 0, 0])]));
        }
        assert!(
            s.poll(&mut io, &i, if unowned { 10 } else { 6000 })
                .is_err()
        );
        s.abort(&mut io, &i);
        assert_eq!(io.sent.iter().filter(|p| p[3] == 0x20).count(), 1);
        assert_eq!(
            io.sent.iter().filter(|p| p[3] == 0x21).count(),
            usize::from(!unowned)
        );
    }
}

#[test]
fn voice_waits_for_fallback_and_stops_once() {
    let (mut s, i, mut io) = voice_setup();
    io.replies.push_back(response(2, 0x2f, &[OK]));
    io.replies.push_back(response(3, 0x20, &[OK, (0x10, &[5])]));
    for now in 1..=2 {
        assert!(!s.poll(&mut io, &i, now).unwrap());
    }
    for (tx, now) in (4..).zip((3..=46_003).step_by(1000)) {
        if tx > 4 {
            assert!(!s.poll(&mut io, &i, now - 1).unwrap());
        }
        io.replies
            .push_back(response(tx, 0x2f, &[OK, (0x10, &[1, 5, 1, 2, 1, 4, 0, 0])]));
        assert!(!s.poll(&mut io, &i, now).unwrap());
        if io.sent.last().unwrap()[3] == 0x21 {
            assert!(now >= 45_002);
            break;
        }
    }
    assert_eq!(io.sent.iter().filter(|p| p[3] == 0x20).count(), 1);
    assert_eq!(io.sent.iter().filter(|p| p[3] == 0x21).count(), 1);
    assert!(io.events.contains("state=originating mode=lte type=ip"));
    s.abort(&mut io, &i);
    assert_eq!(io.sent.iter().filter(|p| p[3] == 0x21).count(), 1);
}

#[test]
fn release_notification_is_scoped_to_our_call() {
    let (mut s, inv, mut io) = voice_setup();
    io.replies.push_back(response(2, 0x2f, &[OK]));
    io.replies.push_back(response(3, 0x20, &[OK, (0x10, &[5])]));
    let mut end = response(
        0,
        0x2e,
        &[
            (1, &[1, 5, 9, 0, 1, 4, 0, 0]),
            (0x10, b"SECRET"),
            (0x14, &[2, 3, 25, 0, 5, 49, 1]),
        ],
    );
    end[0] = 4;
    let mut incoming = end.clone();
    incoming[14] = 2;
    let mut other = end.clone();
    other[11] = 7;
    io.replies
        .extend([incoming, other, end, response(4, 0x2f, &[OK])]);
    for now in 1..=6 {
        assert_eq!(s.poll(&mut io, &inv, now), Ok(now == 6));
    }
    assert!(
        io.events
            .ends_with("VOICE end=ip-timeout\nVOICE idle=after\n")
    );
    assert!(!io.events.contains("SECRET"));
    assert_eq!(io.sent.len(), 4);
}

#[cfg(pr13_upstart)]
#[test]
fn serving_nas_requires_a_matching_complete_reply() {
    use serving::network_status;
    let valid = response(2, 0x24, &[OK, (1, &[2, 2, 2, 0, 0])]);
    assert!(network_status(&valid).is_ok());
    let mut packet = valid.clone();
    packet[0] = 4;
    assert_eq!(
        network_status(&packet).err(),
        Some("serving-nas-indication")
    );
    packet[0] = 2;
    packet[1] = 99;
    assert_eq!(network_status(&packet).err(), Some("serving-nas-mismatch"));
    assert_eq!(
        network_status(&valid[..6]).err(),
        Some("serving-nas-header")
    );
    assert_eq!(
        network_status(&response(2, 0x24, &[OK])).err(),
        Some("serving-nas-fields")
    );
}
