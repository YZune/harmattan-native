// SPDX-License-Identifier: GPL-2.0-or-later
//! Read-only serving system refreshes for the PR1.3 CSD and SSC drivers.
//! Separate QRTR clients keep the original diagnostic transactions intact.
use super::{Buffer, Channel, Inventory, Io, Read, Result, TIMEOUT_MS, qmi};

const PERIOD: i64 = 10_000;
const PORT: Channel = Channel::Serving;

pub(super) struct Feed {
    next: i64,
    deadline: i64,
    pending: Option<Read>,
    mode: u8,
    ready: bool,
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
            mode: 0,
            ready: false,
            primary: false,
            started: false,
            output: super::linux::Uim::new(),
        }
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
        let read = if let Some(read) = self.pending {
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
            match read {
                Read::Mode => {
                    let status = read.response(packet).ok_or("serving-mode")?;
                    self.mode = match status {
                        _ if qmi::eligible(&status) == 1 => 2,
                        qmi::Status::Mode {
                            mode:
                                "offline" | "low-power" | "mode-only-low-power" | "persistent-low-power",
                            ..
                        } => 1,
                        _ => 0,
                    };
                    Read::Card
                }
                Read::Card => {
                    let (card, selected) = qmi::online::check(packet).ok_or("serving-card")?;
                    if card.locked() || card.voltage_mismatch() {
                        return Err("serving-card");
                    }
                    self.ready = selected && self.primary;
                    Read::Network
                }
                Read::Network => {
                    let status = read.response(packet).ok_or("serving-nas")?;
                    let state = registration(&status, self.mode, self.ready);
                    let sim = u8::from(self.ready);
                    let mode = self.mode;
                    self.output.publish(now, [mode, sim, state])?;
                    io.report(format_args!(
                        "SERVING ms={elapsed} mode={mode} ready={sim} registration={state}\n"
                    ))?;
                    self.pending = None;
                    return Ok(());
                }
                _ => return Err("serving-order"),
            }
        } else {
            if now < self.next {
                return Ok(());
            }
            self.next = now + PERIOD;
            self.deadline = now + TIMEOUT_MS;
            Read::Mode
        };
        let peer = inventory.target(read.service())?;
        let packet = if read == Read::Card {
            qmi::online::CHECK
        } else {
            read.packet()
        };
        io.send(PORT, peer, &packet)?;
        self.pending = Some(read);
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
