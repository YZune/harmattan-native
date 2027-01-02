// SPDX-License-Identifier: GPL-2.0-or-later
//! Bounded observation inside the paired 7.3.9 hardware loop. No worker,
//! sleep or retries. Only the online, data, IMS and voice images can request RF
//! online mode after confirming a ready primary USIM.
#![cfg_attr(not(test), no_std)]

#[cfg(all(daily, not(pr13_overlay)))]
compile_error!("daily telephony requires PR1.3 OverlayFS");

#[cfg(any(test, data, ims))]
mod data;
#[cfg(any(test, daily))]
mod net_attrs;
#[cfg(phone)]
mod handset;
#[cfg(any(test, ims))]
mod ims;
#[cfg(not(test))]
mod linux;
#[cfg(any(mobile, phone))]
mod mobile;
#[cfg(resident)]
#[path = "../wcn739/permit.rs"]
mod permit;
#[cfg(inbound)]
mod pickup;
mod qmi;
mod qrtr;
#[cfg(any(data, ims))]
mod rmnet;
#[cfg(pr13_upstart)]
mod serving;
#[cfg(any(test, mobile, ims, pr13_upstart))]
mod signal;
#[cfg(any(test, daily))]
mod sms;
#[cfg(any(test, voice))]
mod voice;
#[cfg(any(test, voice))]
pub use voice::incoming;
#[cfg(test)]
mod tests;

use core::fmt;
use qmi::{READS, Read};
use qrtr::{Address, Inventory, LOOKUPS};

type Result<T> = core::result::Result<T, &'static str>;
const LIST_MS: i64 = 20_000;
const SNAPSHOT_MS: i64 = 120_000;
#[cfg(daily)]
mod daily;
mod timing;
const STABLE_MS: i64 = timing::session_end(220_000);
const TIMEOUT_MS: i64 = 5_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Channel {
    Registry,
    Status,
    #[cfg(pr13_upstart)]
    Serving,
    #[cfg(daily)]
    Voice,
    #[cfg(any(test, daily))]
    Wms,
    #[cfg(mobile)]
    Signal,
    #[cfg(ims)]
    Ims,
    #[cfg(ims)]
    Bearer,
    #[cfg(ims)]
    Query,
}

trait Io {
    fn send(&mut self, channel: Channel, to: Address, data: &[u8]) -> Result<()>;
    fn receive(&mut self, channel: Channel, data: &mut [u8]) -> Result<Option<(Address, usize)>>;
    fn close(&mut self, channel: Channel);
    fn report(&mut self, text: fmt::Arguments<'_>) -> Result<()>;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Batch {
    Before,
    Snapshot,
    Late,
}

impl Batch {
    fn reads(self, activation: bool) -> &'static [Read] {
        match self {
            Self::Before => &[Read::ModeBefore, Read::NetworkBefore],
            Self::Snapshot if activation => &[Read::Mode, READS[0], READS[1], READS[2], READS[3]],
            Self::Snapshot => &READS,
            Self::Late => &[Read::ModeLate, Read::NetworkLate],
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Wait,
    Listing(usize),
    #[cfg(any(test, activation))]
    Prepare,
    #[cfg(any(test, activation))]
    Inspect(Address),
    #[cfg(any(test, activation))]
    Activate(Address),
    #[cfg(any(test, online))]
    WaitOnline,
    #[cfg(any(test, online))]
    CheckPrimary(Address),
    #[cfg(any(test, online))]
    RequestOnline(Address),
    Settle,
    Early,
    Query(Batch, usize, Address),
    #[cfg(any(data, voice))]
    Session,
    Late(bool),
    Watch,
    Stable,
    #[cfg(all(pr13_upstart, any(test, daily)))]
    Unavailable,
    Stopped,
}

struct Observer {
    #[cfg(pr13_upstart)]
    feed: serving::Feed,
    #[cfg(pr13_upstart)]
    waiting_imsa: bool,
    inventory: Inventory,
    #[cfg(ims)]
    ims: ims::Observer,
    phase: Phase,
    origin: Option<(i64, u32)>,
    last: i64,
    deadline: i64,
    sent: usize,
    #[cfg(test)]
    accelerated: bool,
    #[cfg(test)]
    activate: bool,
    #[cfg(test)]
    enable_online: bool,
    #[cfg(all(test, pr13_upstart))]
    daily_desktop: bool,
    #[cfg(any(test, online))]
    mode_allows_online: bool,
    #[cfg(daily)]
    session: daily::Session,
    #[cfg(all(data, not(daily)))]
    session: data::Session,
    #[cfg(all(voice, not(daily)))]
    session: voice::Session,
}

impl Observer {
    const fn new() -> Self {
        Self {
            #[cfg(pr13_upstart)]
            feed: serving::Feed::new(),
            #[cfg(pr13_upstart)]
            waiting_imsa: false,
            inventory: Inventory::new(),
            #[cfg(ims)]
            ims: ims::Observer::new(),
            phase: Phase::Wait,
            origin: None,
            last: 0,
            deadline: 0,
            sent: 0,
            #[cfg(test)]
            accelerated: false,
            #[cfg(test)]
            activate: false,
            #[cfg(test)]
            enable_online: false,
            #[cfg(all(test, pr13_upstart))]
            daily_desktop: false,
            #[cfg(any(test, online))]
            mode_allows_online: false,
            #[cfg(daily)]
            session: daily::Session::new(),
            #[cfg(all(data, not(daily)))]
            session: data::Session::new(),
            #[cfg(all(voice, not(daily)))]
            session: voice::Session::new(),
        }
    }

    fn immediate(&self) -> bool {
        #[cfg(test)]
        return self.accelerated;
        #[cfg(not(test))]
        return cfg!(any(daily, pr13_upstart));
    }

    fn activation(&self) -> bool {
        #[cfg(test)]
        return self.activate;
        #[cfg(not(test))]
        return cfg!(activation);
    }

    fn online(&self) -> bool {
        #[cfg(test)]
        return self.enable_online;
        #[cfg(not(test))]
        return cfg!(online);
    }

    #[cfg(all(pr13_upstart, any(test, daily)))]
    fn desktop(&self) -> bool {
        #[cfg(test)]
        return self.daily_desktop;
        #[cfg(not(test))]
        return true;
    }

    #[cfg(all(pr13_upstart, any(test, daily)))]
    fn passive(&mut self, io: &mut impl Io, reason: &str) -> Result<()> {
        self.feed.daily = true;
        self.feed.started = true;
        // The periodic read-only feed continues. Never retry activation
        // or an RF command, including for a locked or ambiguous card.
        self.phase = Phase::Late(reason == "locked");
        io.report(format_args!(
            "BASEBAND online=skipped\nBASEBAND cellular={reason}\n"
        ))
    }

    #[cfg(all(pr13_upstart, any(test, daily)))]
    fn waiting_for_service(&self, elapsed: i64) -> bool {
        #[cfg(daily)]
        if !self.session.online {
            return true;
        }
        self.desktop() && (!self.feed.packet || elapsed >= timing::LIVE_END)
    }

    fn snapshot_time(&self) -> i64 {
        #[cfg(all(pr13_upstart, any(test, daily)))]
        if self.desktop() {
            return self.deadline;
        }
        SNAPSHOT_MS
    }

    fn tick(&mut self, io: &mut impl Io, now: i64, local: u32, permit: i32) -> bool {
        if self.phase == Phase::Stopped {
            return false;
        }
        if let Err(reason) = self.step(io, now, local, permit) {
            #[cfg(all(pr13_upstart, any(test, daily)))]
            if self.desktop()
                && matches!(reason, "missing" | "timeout")
                && matches!(
                    self.phase,
                    Phase::Listing(_)
                        | Phase::Early
                        | Phase::Query(Batch::Before, ..)
                        | Phase::Prepare
                        | Phase::Inspect(_)
                )
            {
                // No SIM selection, RF command or bearer has been attempted.
                // Never mask an ambiguous transaction or a corrupt registry.
                #[cfg(ims)]
                if self.ims.stop(io).is_err() {
                    return false;
                }
                io.close(Channel::Status);
                io.close(Channel::Registry);
                self.phase = Phase::Unavailable;
                return io
                    .report(format_args!("BASEBAND cellular=isolated cause={reason}\n"))
                    .is_ok();
            }
            #[cfg(any(data, voice))]
            self.session.abort(io, &self.inventory);
            #[cfg(ims)]
            self.ims.abort(io, &self.inventory);
            #[cfg(pr13_upstart)]
            {
                io.close(Channel::Serving);
                let _ = self.feed.output.withdraw();
            }
            self.phase = Phase::Stopped;
            io.close(Channel::Status);
            io.close(Channel::Registry);
            let _ = io.report(format_args!("BASEBAND failed={reason}\n"));
            return false;
        }
        true
    }

    fn step(&mut self, io: &mut impl Io, now: i64, local: u32, permit: i32) -> Result<()> {
        let first = self.origin.is_none();
        let (start, original) = *self.origin.get_or_insert((now, local));
        if permit != 1 || local != original || local == u32::MAX {
            return Err("guard");
        }
        if now < 0 || now < self.last || (!first && now - self.last > 1000) {
            return Err("clock");
        }
        self.last = now;
        #[cfg(all(pr13_upstart, any(test, daily)))]
        if self.phase == Phase::Unavailable {
            return Ok(());
        }
        let elapsed = now - start;
        // DMS is used for provisioning. DPM is needed for packet bearers.
        let lookups = if self.activation() {
            &LOOKUPS[..]
        } else {
            &LOOKUPS[..LOOKUPS.len() - 1]
        };
        if self.phase == Phase::Wait {
            if self.immediate() || elapsed >= LIST_MS {
                if cfg!(data) {
                    io.report(format_args!(
                        "BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1\n"
                    ))?;
                } else if self.online() {
                    io.report(format_args!(
                        "BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1\n"
                    ))?;
                } else if self.activation() {
                    io.report(format_args!(
                        "BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1\n"
                    ))?;
                } else {
                    io.report(format_args!("BASEBAND listing=1 causes=1 gw=1\n"))?;
                }
                self.lookup(io, local, 0, elapsed)?;
            }
            return Ok(());
        }
        let awaiting = match self.phase {
            Phase::Listing(_) | Phase::Query(..) => true,
            #[cfg(any(test, activation))]
            Phase::Inspect(_) | Phase::Activate(_) => true,
            #[cfg(any(test, online))]
            Phase::CheckPrimary(_) | Phase::RequestOnline(_) => true,
            _ => false,
        };
        if awaiting && elapsed >= self.deadline {
            return Err("timeout");
        }
        // Drain registry changes before accepting data or advancing a step.
        let mut pending = match self.phase {
            Phase::Listing(i) => Some(i),
            _ => None,
        };
        // qrtr_recvmsg returns the number of bytes copied. Reserve one
        // extra byte so a truncated datagram cannot look like a valid one.
        let mut ctrl = [0; 21];
        for _ in 0..32 {
            let Some((from, size)) = io.receive(Channel::Registry, &mut ctrl)? else {
                #[cfg(daily)]
                self.session.sync(&mut self.ims, elapsed);
                #[cfg(ims)]
                self.ims.poll(io, local, &self.inventory, elapsed)?;
                #[cfg(pr13_upstart)]
                self.feed.step(io, &self.inventory, now, elapsed)?;
                match self.phase {
                    Phase::Listing(i) if pending.is_none() => {
                        if i + 1 < lookups.len() {
                            self.lookup(io, local, i + 1, elapsed)?;
                        } else {
                            for (name, service) in &lookups[1..] {
                                #[cfg(ims)]
                                if *service == 0x12 || (!cfg!(daily) && *service == 0x2f) {
                                    continue;
                                }
                                io.report(format_args!(
                                    "BASEBAND endpoint={name} versions={}\n",
                                    self.inventory.versions(*service)
                                ))?;
                            }
                            #[cfg(ims)]
                            self.ims.start(io, local)?;
                            self.phase = if self.activation() {
                                Phase::Early
                            } else {
                                Phase::Settle
                            };
                        }
                    }
                    Phase::Early if self.immediate() || elapsed >= 30_000 => {
                        self.query(io, Batch::Before, 0, elapsed, false)?
                    }
                    #[cfg(any(test, activation))]
                    Phase::Prepare if self.immediate() || elapsed >= 40_000 => {
                        let peer = self.inventory.target(qrtr::UIM)?;
                        self.phase = Phase::Inspect(peer);
                        self.deadline = elapsed + TIMEOUT_MS;
                        io.send(Channel::Status, peer, &qmi::activation::INSPECT)?;
                    }
                    #[cfg(any(test, activation))]
                    Phase::Inspect(peer) | Phase::Activate(peer) => {
                        self.provision(io, peer, elapsed)?
                    }
                    #[cfg(any(test, online))]
                    Phase::WaitOnline if elapsed >= self.deadline => {
                        let peer = self.inventory.target(qrtr::UIM)?;
                        self.phase = Phase::CheckPrimary(peer);
                        self.deadline = elapsed + TIMEOUT_MS;
                        io.send(Channel::Status, peer, &qmi::online::CHECK)?;
                    }
                    #[cfg(any(test, online))]
                    Phase::CheckPrimary(peer) | Phase::RequestOnline(peer) => {
                        self.online_reply(io, peer, elapsed)?;
                    }
                    // Registration is a runtime observation, never a boot
                    // deadline. Keep the cheap serving feed running while
                    // waiting. Only a fresh eligible sample warrants the
                    // separate packet/voice guard snapshot.
                    #[cfg(all(pr13_upstart, any(test, daily)))]
                    Phase::Settle if self.waiting_for_service(elapsed) => {
                        if elapsed >= timing::LIVE_END {
                            io.report(format_args!("BASEBAND cellular=unavailable\n"))?;
                            self.phase = Phase::Late(false);
                        }
                    }
                    Phase::Settle if elapsed >= self.snapshot_time() => {
                        io.report(format_args!("BASEBAND snapshot=1\n"))?;
                        self.query(io, Batch::Snapshot, 0, elapsed, false)?;
                    }
                    Phase::Query(batch, i, peer) => self.reply(io, batch, i, peer, elapsed)?,
                    #[cfg(any(data, voice))]
                    Phase::Session => {
                        #[cfg(daily)]
                        {
                            self.session.sync(&mut self.ims, elapsed);
                            self.session.availability(self.feed.packet)?;
                        }
                        if self.session.poll(io, &self.inventory, elapsed)? {
                            self.phase = Phase::Late(false);
                        }
                    }
                    Phase::Late(locked) if elapsed >= timing::session_end(200_000) => {
                        self.query(io, Batch::Late, 0, elapsed, locked)?
                    }
                    Phase::Watch if elapsed >= STABLE_MS => {
                        #[cfg(ims)]
                        self.ims.stop(io)?;
                        io.report(format_args!("BASEBAND stable=1\n"))?;
                        self.phase = Phase::Stable;
                    }
                    _ => (),
                }
                return Ok(());
            };
            let bytes = ctrl.get(..size).ok_or("size")?;
            let end = self
                .inventory
                .notice(local, pending, from, bytes)
                .ok_or("registry")?;
            // Cold MSS can announce IMSA after its empty filtered listing.
            // Keep only that lookup open until its original deadline. No
            // command has run yet. Reject any changed or duplicate endpoint.
            #[cfg(pr13_upstart)]
            if self.immediate() && pending.is_some_and(|i| lookups[i].1 == qrtr::IMSA) {
                let target = self.inventory.target(qrtr::IMSA);
                if self.waiting_imsa {
                    if end {
                        return Err("registry");
                    }
                    if target.is_ok() {
                        self.waiting_imsa = false;
                        pending = None;
                    }
                    continue;
                }
                if end && target == Err("missing") {
                    self.waiting_imsa = true;
                    continue;
                }
            }
            if end {
                pending = None;
            }
        }
        Err("overflow")
    }

    fn lookup(&mut self, io: &mut impl Io, local: u32, i: usize, elapsed: i64) -> Result<()> {
        self.phase = Phase::Listing(i);
        self.deadline = elapsed + TIMEOUT_MS;
        io.send(Channel::Registry, Address::control(local), &qrtr::lookup(i))
    }

    fn query(
        &mut self,
        io: &mut impl Io,
        batch: Batch,
        first: usize,
        elapsed: i64,
        locked: bool,
    ) -> Result<()> {
        for (i, read) in batch
            .reads(self.activation())
            .iter()
            .enumerate()
            .skip(first)
        {
            let target = if locked {
                Err("locked")
            } else {
                self.inventory.target(read.service())
            };
            match target {
                Err(why) => io.report(format_args!("BASEBAND {}={why}\n", read.name()))?,
                Ok(peer) => {
                    self.phase = Phase::Query(batch, i, peer);
                    self.deadline = elapsed + TIMEOUT_MS;
                    io.send(Channel::Status, peer, &read.packet())?;
                    self.sent += 1;
                    return Ok(());
                }
            }
        }
        self.phase = match batch {
            #[cfg(any(test, activation))]
            Batch::Before if !locked => Phase::Prepare,
            Batch::Before => return Err("guard"),
            #[cfg(any(data, voice))]
            Batch::Snapshot if !locked => {
                #[cfg(daily)]
                if !self.session.ready() {
                    self.feed.packet = false;
                    self.deadline = elapsed;
                    self.phase = Phase::Settle;
                    return Ok(());
                }
                self.session.begin(io, &self.inventory, elapsed)?;
                Phase::Session
            }
            Batch::Snapshot if self.activation() => Phase::Late(locked),
            _ => {
                io.report(format_args!("BASEBAND complete=1 queries={}\n", self.sent))?;
                Phase::Watch
            }
        };
        Ok(())
    }

    #[cfg(any(test, activation))]
    fn provision(&mut self, io: &mut impl Io, peer: Address, elapsed: i64) -> Result<()> {
        use qmi::activation;
        let mut data = Buffer([0; 4097]);
        let Some(packet) = receive(io, peer, &mut data)? else {
            return Ok(());
        };
        if self.phase == Phase::Inspect(peer) {
            let (status, target) = activation::inspect(packet).ok_or("inspect")?;
            io.report(format_args!("BASEBAND before={status}\n"))?;
            #[cfg(all(pr13_upstart, any(test, daily)))]
            if self.desktop() && status.locked() && !status.voltage_mismatch() {
                io.close(Channel::Status);
                io.report(format_args!("BASEBAND activation=skipped\n"))?;
                return self.passive(io, "locked");
            }
            if status.locked()
                || status.voltage_mismatch()
                || matches!(status, qmi::Status::Rejected(_))
            {
                return Err("card");
            }
            if let Some(aid) = target {
                let mut request = Buffer([0; 33]);
                let bytes = activation::request(aid, &mut request.0).ok_or("application")?;
                self.phase = Phase::Activate(peer);
                self.deadline = elapsed + TIMEOUT_MS;
                return io.send(Channel::Status, peer, bytes);
            }
            io.report(format_args!("BASEBAND activation=skipped\n"))?;
        } else {
            let result = activation::result(packet).ok_or("activation")?;
            io.report(format_args!("BASEBAND activation={result}\n"))?;
            if result != "accepted" {
                return Err("activation");
            }
        }
        io.close(Channel::Status);
        self.phase = Phase::Settle;
        #[cfg(any(test, online))]
        if self.online() {
            self.phase = Phase::WaitOnline;
            // Activate returns before the UIM has finished selecting the app.
            // The first immediate read can still report personalization.
            self.deadline = if self.immediate() {
                elapsed + 1500
            } else {
                60_000
            };
        }
        Ok(())
    }

    #[cfg(any(test, online))]
    fn online_reply(&mut self, io: &mut impl Io, peer: Address, elapsed: i64) -> Result<()> {
        use qmi::online;
        let mut data = Buffer([0; 4097]);
        let Some(packet) = receive(io, peer, &mut data)? else {
            return Ok(());
        };
        io.close(Channel::Status);
        if self.phase == Phase::CheckPrimary(peer) {
            let (status, ready) = online::check(packet).ok_or("primary")?;
            io.report(format_args!("BASEBAND primary={status}\n"))?;
            #[cfg(all(pr13_upstart, any(test, daily)))]
            if self.desktop() && status.locked() && !status.voltage_mismatch() {
                return self.passive(io, "locked");
            }
            if status.locked()
                || status.voltage_mismatch()
                || matches!(status, qmi::Status::Rejected(_))
            {
                return Err("card");
            }
            #[cfg(all(pr13_upstart, any(test, daily)))]
            {
                if self.desktop() && !ready {
                    // Only a completed UIM read with no subscription can
                    // dispense with a packet session. Keep polling NAS/UIM.
                    if matches!(
                        status,
                        qmi::Status::Cards {
                            states: ["absent" | "error-no-atr", "" | "absent" | "error-no-atr"],
                            gw: ["none", "none"]
                        }
                    ) {
                        return self.passive(io, "absent");
                    }
                    if elapsed < 30_000 {
                        self.deadline = elapsed + 500;
                        self.phase = Phase::WaitOnline;
                        return Ok(());
                    }
                    return self.passive(io, "unready");
                }
            }
            #[cfg(pr13_upstart)]
            {
                self.feed.primary = ready;
            }
            if ready && self.mode_allows_online {
                let dms = self.inventory.target(qrtr::DMS)?;
                self.phase = Phase::RequestOnline(dms);
                // Network acquisition can outlast a status query. Never repeat the command.
                self.deadline = elapsed + 30_000;
                return io.send(Channel::Status, dms, &online::REQUEST);
            }
            io.report(format_args!("BASEBAND online=skipped\n"))?;
        } else {
            let result = online::result(packet).ok_or("online")?;
            io.report(format_args!("BASEBAND online={result}\n"))?;
            #[cfg(any(data, voice))]
            {
                self.session.online = result == "accepted";
            }
            #[cfg(ims)]
            {
                self.ims.online = result == "accepted";
            }
            if result == "pin-restricted" {
                return Err("card");
            }
        }
        #[cfg(pr13_upstart)]
        {
            self.feed.started = true;
        }
        self.deadline = elapsed;
        self.phase = Phase::Settle;
        Ok(())
    }

    fn reply(
        &mut self,
        io: &mut impl Io,
        batch: Batch,
        i: usize,
        peer: Address,
        elapsed: i64,
    ) -> Result<()> {
        let mut data = Buffer([0; 4097]);
        let Some(packet) = receive(io, peer, &mut data)? else {
            return Ok(());
        };
        let read = batch.reads(self.activation())[i];
        let status = read.response(packet).ok_or("reply")?;
        #[cfg(any(data, voice))]
        if batch == Batch::Snapshot {
            self.session.observe(&status);
        }
        drop(data);
        // No subscription. Retire this client before using any other service.
        io.close(Channel::Status);
        io.report(format_args!("BASEBAND {}={status}\n", read.name()))?;
        if status.voltage_mismatch() {
            return Err("card-voltage");
        }
        #[cfg(any(test, online))]
        if read == Read::ModeBefore {
            self.mode_allows_online = matches!(
                status,
                qmi::Status::Mode {
                    mode: "shutting-down" | "low-power" | "mode-only-low-power" | "offline",
                    restricted: "unknown" | "no",
                    reasons: None | Some(0),
                }
            );
        }
        self.query(io, batch, i + 1, elapsed, status.locked())
    }
}

fn receive<'a>(
    io: &mut impl Io,
    peer: Address,
    data: &'a mut Buffer<4097>,
) -> Result<Option<&'a [u8]>> {
    let Some((from, size)) = io.receive(Channel::Status, &mut data.0)? else {
        return Ok(None);
    };
    if from != peer {
        return Err("sender");
    }
    Ok(Some(data.0[..4096].get(..size).ok_or("size")?))
}

struct Buffer<const N: usize>([u8; N]);

impl<const N: usize> Drop for Buffer<N> {
    fn drop(&mut self) {
        for byte in &mut self.0 {
            // SAFETY: byte is a live, exclusively owned byte. Erase the
            // buffer even on a send failure or a misdirected response.
            unsafe { core::ptr::write_volatile(byte, 0) };
        }
    }
}

// In host tests the QRTR state machine never writes to the host /run.
#[cfg(all(test, pr13_upstart))]
use tests::uim_io as linux;
