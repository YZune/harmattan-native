// SPDX-License-Identifier: GPL-2.0-or-later
//! Shared transport, separate WDS, IMS and VOICE clients on the hardware loop.
use crate::{Address, Channel, Inventory, Io, Result, data, ims, qmi, voice};
use core::fmt;

struct Calls<'a, T>(&'a mut T);
fn channel(c: Channel) -> Channel {
    if c == Channel::Status {
        Channel::Voice
    } else {
        c
    }
}
impl<T: Io> Io for Calls<'_, T> {
    fn send(&mut self, c: Channel, to: Address, b: &[u8]) -> Result<()> {
        self.0.send(channel(c), to, b)
    }
    fn receive(&mut self, c: Channel, b: &mut [u8]) -> Result<Option<(Address, usize)>> {
        self.0.receive(channel(c), b)
    }
    fn close(&mut self, c: Channel) {
        self.0.close(channel(c))
    }
    fn report(&mut self, text: fmt::Arguments<'_>) -> Result<()> {
        self.0.report(text)
    }
}

pub(super) struct Session {
    pub online: bool,
    seen: u8,
    data: data::Session,
    calls: voice::Session,
    listening: bool,
    registered: bool,
    data_done: bool,
    calls_done: bool,
}
impl Session {
    pub const fn new() -> Self {
        Self {
            online: false,
            seen: 0,
            data: data::Session::new(),
            calls: voice::Session::new(),
            listening: false,
            registered: false,
            data_done: false,
            calls_done: false,
        }
    }
    pub fn observe(&mut self, status: &qmi::Status) {
        if matches!(status, qmi::Status::Mode { .. }) {
            self.seen = 0;
        }
        self.seen |= qmi::eligible(status);
        self.data.observe(status);
        self.calls.observe(status);
    }
    pub fn ready(&mut self) -> bool {
        let ok = self.online && self.seen == 7;
        self.seen = 0;
        ok
    }
    pub fn begin(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<()> {
        self.data.online = self.online;
        self.calls.online = self.online;
        self.data.begin(io, inv, now)
    }
    pub fn availability(&mut self, available: bool) -> Result<()> {
        if !self.data_done {
            self.data.availability(available)?;
        }
        Ok(())
    }
    pub fn sync(&mut self, ims: &mut ims::Observer, now: i64) {
        if self.data.formatting() {
            ims.data_formatting = true;
        } else if ims.data_formatting {
            ims.formatted = true;
            ims.data_formatting = false;
        }
        self.registered = ims.registered;
        self.data.shared = ims.formatted;
        self.data.ims_starting = ims.starting(now - self.data.attached_at);
    }
    pub fn poll(&mut self, io: &mut impl Io, inv: &Inventory, now: i64) -> Result<bool> {
        if !self.data_done {
            self.data_done = self.data.poll(io, inv, now)?;
        }
        let mut calls = Calls(io);
        if self.registered && !self.listening && now < crate::timing::LIVE_END {
            self.calls.begin(&mut calls, inv, now)?;
            self.listening = true;
        }
        if self.listening && !self.calls_done {
            self.calls_done = self.calls.poll(&mut calls, inv, now)?;
        }
        Ok(self.data_done && (self.calls_done || !self.listening))
    }
    pub fn abort(&mut self, io: &mut impl Io, inv: &Inventory) {
        if self.listening && !self.calls_done {
            self.calls.abort(&mut Calls(io), inv);
        }
        self.data.abort(io, inv);
    }
}
