// SPDX-License-Identifier: GPL-2.0-or-later
//! Retail SSC and CSD share observations, never their own modem clients.
//! Only the standalone diagnostic includes a reversible RF transition.
use super::{Buffer, Channel, Inventory, Io, Read, Result, TIMEOUT_MS, qmi, qrtr, signal};

const PERIOD: i64 = 10_000;
const PORT: Channel = Channel::Serving;
// DMS Set Operating Mode, low power (1, not persistent low power) then
// online (0). Distinct transactions from initial provisioning. No retry.
#[cfg(not(daily))]
const DOWN: [u8; 11] = [0, 21, 0, 0x2e, 0, 4, 0, 1, 1, 0, 1];
#[cfg(not(daily))]
const UP: [u8; 11] = [0, 22, 0, 0x2e, 0, 4, 0, 1, 1, 0, 0];

// A malformed or unrelated datagram still stops the session. Only a
// constant failure class may leave this parser, never the NAS payload.
pub(super) fn network_status(packet: &[u8]) -> Result<qmi::Status> {
    Read::Network.response(packet).ok_or_else(|| {
        let request = Read::Network.packet();
        match packet {
            [4, ..] => "serving-nas-indication",
            [2, _, _, _, _, _, _, ..] if packet[1..5] != request[1..5] => "serving-nas-mismatch",
            _ if qmi::decode(packet, &request).is_none() => "serving-nas-header",
            _ => "serving-nas-fields",
        }
    })
}

#[derive(Clone, Copy)]
enum Request {
    Mode,
    Card,
    Network,
    Strength,
    #[cfg(not(daily))]
    Suspend,
    #[cfg(not(daily))]
    Resume,
}
impl Request {
    fn service(self) -> u32 {
        match self {
            Self::Card => qrtr::UIM,
            Self::Network | Self::Strength => qrtr::NAS,
            _ => qrtr::DMS,
        }
    }
}
#[cfg(not(daily))]
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Cycle {
    Initial,
    Suspended(i64),
    Resuming,
    Complete,
}

pub(super) struct Feed {
    next: i64,
    deadline: i64,
    pending: Option<Request>,
    #[cfg(not(daily))]
    cycle: Cycle,
    mode: u8,
    ready: bool,
    lock: u8,
    pub packet: bool,
    pub daily: bool,
    registration: u8,
    pub primary: bool,
    pub started: bool,
    pub output: super::linux::Uim,
}

impl Feed {
    pub const fn new() -> Self {
        Self {
            next: 0,
            deadline: 0,
            pending: None,
            #[cfg(not(daily))]
            cycle: Cycle::Initial,
            mode: 0,
            ready: false,
            lock: 0,
            packet: false,
            daily: cfg!(daily),
            registration: 0,
            primary: false,
            started: false,
            output: super::linux::Uim::new(),
        }
    }

    fn request(&mut self, io: &mut impl Io, inventory: &Inventory, read: Request) -> Result<()> {
        let peer = inventory.target(read.service())?;
        let packet: &[u8] = match read {
            Request::Mode => &Read::Mode.packet(),
            Request::Card => &qmi::online::CHECK,
            Request::Network => &Read::Network.packet(),
            Request::Strength => &signal::REQUEST,
            #[cfg(not(daily))]
            Request::Suspend => &DOWN,
            #[cfg(not(daily))]
            Request::Resume => &UP,
        };
        io.send(PORT, peer, packet)?;
        self.pending = Some(read);
        Ok(())
    }

    pub fn step(
        &mut self,
        io: &mut impl Io,
        inventory: &Inventory,
        now: i64,
        elapsed: i64,
    ) -> Result<()> {
        if !self.started {
            return Ok(());
        }
        let Some(read) = self.pending else {
            #[cfg(daily)]
            let requested = false;
            #[cfg(not(daily))]
            let requested = self.cycle == Cycle::Initial && self.output.requested();
            if now < self.next && !requested {
                return Ok(());
            }
            self.next = now + PERIOD;
            self.deadline = now + TIMEOUT_MS;
            return self.request(io, inventory, Request::Mode);
        };
        if now >= self.deadline {
            return Err("serving-timeout");
        }
        let mut data = Buffer([0; 4097]);
        let Some((peer, n)) = io.receive(PORT, &mut data.0)? else {
            return Ok(());
        };
        io.close(PORT);
        if inventory.target(read.service())? != peer {
            return Err("serving-sender");
        }
        let packet = data.0[..4096].get(..n).ok_or("serving-size")?;
        self.pending = None;
        let mut signal = (0, 0);
        let mut detached = false;
        match read {
            Request::Mode => {
                let status = Read::Mode.response(packet).ok_or("serving-mode")?;
                self.mode = match status {
                    _ if qmi::eligible(&status) == 1 => 2,
                    qmi::Status::Mode {
                        mode: "low-power", ..
                    } => 1,
                    _ => 0,
                };
                return self.request(io, inventory, Request::Card);
            }
            Request::Card => {
                let (card, selected) = qmi::online::check(packet).ok_or("serving-card")?;
                if card.voltage_mismatch() || card.locked() && !self.daily {
                    return Err("serving-card");
                }
                self.ready = selected && self.primary;
                self.lock = match card {
                    qmi::Status::Cards {
                        states: ["pin", "" | "absent" | "error-no-atr"],
                        ..
                    } => 2,
                    qmi::Status::Cards {
                        states: ["puk", "" | "absent" | "error-no-atr"],
                        ..
                    } => 3,
                    _ => 0,
                };
                if !card.locked() {
                    return self.request(io, inventory, Request::Network);
                }
                // Report the real lock to SIM1 and SSC. No PIN operation,
                // NAS request or inferred subscription on a locked card.
                self.registration = 0;
                self.packet = false;
            }
            Request::Network => {
                let status = network_status(packet)?;
                self.registration = registration(&status, self.mode, self.ready);
                self.packet = self.registration == 1 && qmi::eligible(&status) == 4;
                detached = matches!(
                    status,
                    qmi::Status::Network {
                        state: "unregistered" | "searching",
                        cs: "detached" | "unknown",
                        ps: "detached" | "unknown",
                        ..
                    }
                );
                if matches!(self.registration, 1 | 2)
                    && matches!(status, qmi::Status::Network { radio: "lte", .. })
                {
                    return self.request(io, inventory, Request::Strength);
                }
            }
            Request::Strength => {
                let (_, fields) =
                    qmi::decode(packet, &signal::REQUEST).ok_or("serving-strength")?;
                if let (Some(level), Some([rssi, ..])) = (signal::bars(packet), fields[0x14]) {
                    let dbm = *rssi as i8;
                    if (-125..=-20).contains(&dbm) {
                        signal = (level, *rssi);
                    }
                }
            }
            #[cfg(not(daily))]
            Request::Suspend | Request::Resume => {
                let suspend = matches!(read, Request::Suspend);
                let command = if suspend { &DOWN } else { &UP };
                if !matches!(qmi::decode(packet, command), Some((0, _))) {
                    return Err("operating-mode");
                }
                self.cycle = if suspend {
                    Cycle::Suspended(now)
                } else {
                    Cycle::Resuming
                };
                self.next = now + 500;
                return io.report(format_args!(
                    "TRANSITION ms={elapsed} mode={} accepted=1\n",
                    if suspend { "low" } else { "online" }
                ));
            }
        }
        let (mode, sim, state) = (
            self.mode,
            self.lock.max(u8::from(self.ready)),
            self.registration,
        );
        let (bars, rssi) = signal;
        self.output.publish(now, [mode, sim, state, bars, rssi])?;
        io.report(format_args!(
            "SERVING ms={elapsed} mode={mode} ready={sim} registration={state} bars={bars} detached={}\n",
            u8::from(detached)
        ))?;
        let registered = matches!(state, 1 | 2);
        #[cfg(daily)]
        if !registered && elapsed < 20_000 {
            self.next = now + 1000;
        }
        #[cfg(not(daily))]
        if self.cycle == Cycle::Initial && self.output.requested() {
            if !registered || bars == 0 || elapsed >= 80_000 {
                return Err("suspend-condition");
            }
            self.deadline = now + 30_000;
            return self.request(io, inventory, Request::Suspend);
        }
        #[cfg(not(daily))]
        match self.cycle {
            Cycle::Suspended(start) if now - start >= 6000 => {
                if !self.ready || mode != 1 {
                    return Err("resume-condition");
                }
                self.deadline = now + 30_000;
                return self.request(io, inventory, Request::Resume);
            }
            Cycle::Resuming if registered && bars > 0 => self.cycle = Cycle::Complete,
            Cycle::Suspended(_) | Cycle::Resuming => self.next = now + 1000,
            Cycle::Initial if !registered && elapsed < 20_000 => self.next = now + 1000,
            _ => {}
        }
        Ok(())
    }
}

// Wire values describe observations, never the N9 numeric ABI. A previous
// PLMN or a registration without a usable domain cannot imply service.
fn registration(status: &qmi::Status, mode: u8, ready: bool) -> u8 {
    use qmi::Status::Network;
    if mode != 2 || !ready {
        return 0;
    }
    match status {
        Network {
            state: "registered",
            cs,
            ps,
            roaming,
            ..
        } if *cs == "attached" || *ps == "attached" => match *roaming {
            "no" => 1,
            "yes" => 2,
            _ => 0,
        },
        Network {
            state: "searching", ..
        } => 3,
        Network {
            state: "denied", ..
        } => 4,
        Network {
            state: "unregistered",
            ..
        } => 5,
        _ => 0,
    }
}
