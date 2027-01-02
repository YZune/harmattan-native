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
#[cfg(not(phone))]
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
    #[cfg(any(not(inbound), daily))]
    Dial,
    #[cfg(inbound)]
    Answer,
    Observe,
    Hangup,
    Release,
}

#[cfg(any(test, daily))]
pub fn valid_dial_number(digits: &[u8]) -> bool {
    let rest = digits.strip_prefix(b"+").unwrap_or(digits);
    (1..=20).contains(&rest.len()) && rest.iter().all(u8::is_ascii_digit)
}

#[cfg(any(test, daily))]
pub fn dial_packet(digits: &[u8], txn: u16, out: &mut [u8; 31]) -> Result<usize> {
    if txn == 0 || !valid_dial_number(digits) {
        return Err("voice-target");
    }
    let len = digits.len();
    let [lo, hi] = txn.to_le_bytes();
    out[..10].copy_from_slice(&[0, lo, hi, 0x20, 0, (len + 3) as u8, 0, 1, len as u8, 0]);
    out[10..10 + len].copy_from_slice(digits);
    Ok(10 + len)
}

#[cfg(any(test, daily))]
pub mod audio_policy {
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Route {
        Earpiece,
        Speaker,
    }

    pub const SPEAKER_WAIT_MS: i64 = 800;
    const EARPIECE_GAINS: [i32; 6] = [64, 74, 78, 81, 84, 88];

    pub fn clamp_volume(raw: i32) -> u8 {
        raw.clamp(0, 5) as u8
    }

    /// WCD934x RX0 Digital Volume starts at -84 dB in 1 dB steps.
    /// Map PR1.3's 6 steps (0..=5) to [-20, -10, -6, -3, 0, +4] dB.
    pub fn earpiece_gain(step: u8) -> i32 {
        EARPIECE_GAINS[usize::from(step.min(5))]
    }

    /// Scale step 0..=5 across a TFA9894 Playback Volume range when available.
    /// Returns None when the container exposes only a single vstep (max <= 0).
    pub fn speaker_volume_step(step: u8, max: i32) -> Option<i32> {
        if max <= 0 {
            return None;
        }
        let s = i32::from(step.min(5));
        Some((s * max + 2) / 5)
    }

    pub fn route_from_flag(flag: u8) -> Option<Route> {
        match flag {
            0 => Some(Route::Earpiece),
            1 => Some(Route::Speaker),
            _ => None,
        }
    }

    pub fn should_claim_speaker(audio_on: bool, active: Route, desired: Route) -> bool {
        audio_on && (active == Route::Speaker || desired == Route::Speaker)
    }
}

#[cfg(any(test, daily))]
pub mod ui_policy {
    pub const MAX_UI_RESTARTS: u8 = 5;
    pub const UI_RESTART_COOLDOWN_MS: i64 = 1_000;
    pub const UI_RESTART_WINDOW_MS: i64 = 60_000;

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub struct Respawn {
        recent: [i64; MAX_UI_RESTARTS as usize],
        count: u8,
        restart_at: Option<i64>,
    }

    impl Respawn {
        pub const fn new() -> Self {
            Self {
                recent: [0; MAX_UI_RESTARTS as usize],
                count: 0,
                restart_at: None,
            }
        }

        fn prune(&mut self, now: i64) {
            let mut keep = 0usize;
            for i in 0..usize::from(self.count) {
                let ts = self.recent[i];
                if now.saturating_sub(ts) < UI_RESTART_WINDOW_MS {
                    self.recent[keep] = ts;
                    keep += 1;
                }
            }
            self.count = keep as u8;
        }

        pub fn on_exit(&mut self, waiting: bool, now: i64, live_end: i64) {
            self.prune(now);
            if !waiting
                && self.count < MAX_UI_RESTARTS
                && now < live_end.saturating_sub(15_000)
            {
                self.restart_at = Some(now + UI_RESTART_COOLDOWN_MS);
            }
        }

        pub fn take_due(&mut self, now: i64) -> bool {
            self.prune(now);
            if self.restart_at.is_some_and(|at| now >= at) {
                self.restart_at = None;
                if self.count < MAX_UI_RESTARTS {
                    self.recent[usize::from(self.count)] = now;
                    self.count += 1;
                    return true;
                }
            }
            false
        }

        pub fn cancel(&mut self) {
            self.restart_at = None;
        }
    }
}

#[cfg(any(test, daily))]
pub mod outgoing {
    use super::{dial_packet, valid_dial_number};
    use crate::{Buffer, Result};

    pub struct Dial {
        digits: Buffer<21>,
        len: usize,
    }

    impl Dial {
        pub const fn new() -> Self {
            Self {
                digits: Buffer([0; 21]),
                len: 0,
            }
        }

        pub fn pending(&self) -> bool {
            self.len > 0
        }

        pub fn queue(&mut self, digits: &[u8]) -> Result<()> {
            if self.len > 0 || !valid_dial_number(digits) {
                return Err("voice-target");
            }
            self.digits.0[..digits.len()].copy_from_slice(digits);
            self.len = digits.len();
            Ok(())
        }

        pub fn take_frame(&mut self, txn: u16, out: &mut [u8; 31]) -> Result<usize> {
            if self.len == 0 {
                return Err("voice-target");
            }
            let res = dial_packet(&self.digits.0[..self.len], txn, out);
            self.clear();
            res
        }

        pub fn clear(&mut self) {
            for byte in &mut self.digits.0 {
                // SAFETY: byte is a live, exclusively owned byte. Erase the
                // dialed target immediately on consume, cancel, or drop.
                unsafe { core::ptr::write_volatile(byte, 0) };
            }
            self.len = 0;
        }
    }
}

#[cfg(any(test, all(phone, not(inbound))))]
fn to_mobile(digits: &[u8], txn: u16) -> Result<[u8; 21]> {
    if digits.len() != 11
        || digits[0] != b'1'
        || !(b'3'..=b'9').contains(&digits[1])
        || !digits.iter().all(u8::is_ascii_digit)
    {
        return Err("voice-target");
    }
    let mut frame = [0; 21];
    frame[..10].copy_from_slice(&[0, 0, 0, 0x20, 0, 14, 0, 1, 11, 0]);
    frame[10..].copy_from_slice(digits);
    Ok(numbered(frame, txn))
}
#[cfg(all(phone, not(inbound)))]
fn destination() -> Result<[u8; 11]> {
    unsafe extern "C" {
        fn open(path: *const core::ffi::c_char, flags: i32, ...) -> i32;
        fn read(fd: i32, buf: *mut u8, n: usize) -> isize;
        fn close(fd: i32) -> i32;
    }
    // The paired host sent exactly one raw frame after the online event.
    // No default target, no CLI argument, no number in the capture.
    let mut data = [0u8; 13];
    let fd = unsafe { open(c"/dev/ttyGS0".as_ptr(), 0x80000 | 0x800 | 0x100) };
    if fd < 0 {
        return Err("voice-port");
    }
    let count = unsafe { read(fd, data.as_mut_ptr(), data.len()) };
    unsafe {
        close(fd);
    }
    if count != 12 || data[0] != b'D' {
        return Err("voice-frame");
    }
    let mut digits = [0; 11];
    digits.copy_from_slice(&data[1..12]);
    to_mobile(&digits, 1)?;
    Ok(digits)
}

pub struct Session {
    #[cfg(daily)]
    sms: crate::sms::Session,
    #[cfg(daily)]
    outgoing: bool,
    #[cfg(daily)]
    dial: outgoing::Dial,
    #[cfg(daily)]
    desired_route: audio_policy::Route,
    #[cfg(daily)]
    active_route: audio_policy::Route,
    #[cfg(daily)]
    speaker_wait: Option<i64>,
    #[cfg(daily)]
    volume: u8,
    #[cfg(daily)]
    ui_respawn: ui_policy::Respawn,
    #[cfg(all(phone, not(inbound)))]
    target: [u8; 11],
    #[cfg(phone)]
    client: crate::mobile::Client,
    #[cfg(phone)]
    audio: crate::handset::Handset,
    #[cfg(phone)]
    waiting: bool,
    #[cfg(phone)]
    closing: bool,
    #[cfg(phone)]
    audio_on: bool,
    #[cfg(inbound)]
    line: incoming::Line,
    #[cfg(inbound)]
    offer: Option<incoming::Instance>,
    #[cfg(inbound)]
    // Exclude any Get All Call Info transaction already in flight at pickup.
    answer_after: Option<u16>,
    #[cfg(inbound)]
    pickup: crate::pickup::Pickup,
    #[cfg(inbound)]
    meter: crate::handset::acoustic::Meter,
    #[cfg(inbound)]
    repeat_at: Option<i64>,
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
            #[cfg(daily)]
            sms: crate::sms::Session::new(),
            #[cfg(daily)]
            outgoing: false,
            #[cfg(daily)]
            dial: outgoing::Dial::new(),
            #[cfg(daily)]
            desired_route: audio_policy::Route::Earpiece,
            #[cfg(daily)]
            active_route: audio_policy::Route::Earpiece,
            #[cfg(daily)]
            speaker_wait: None,
            #[cfg(daily)]
            volume: 4,
            #[cfg(daily)]
            ui_respawn: ui_policy::Respawn::new(),
            #[cfg(all(phone, not(inbound)))]
            target: [0; 11],
            #[cfg(phone)]
            #[cfg(not(daily))]
            client: crate::mobile::Client::new(),
            #[cfg(daily)]
            client: crate::mobile::Client::call_client(),
            #[cfg(phone)]
            audio: crate::handset::Handset::new(),
            #[cfg(phone)]
            waiting: false,
            #[cfg(phone)]
            closing: false,
            #[cfg(phone)]
            audio_on: false,
            #[cfg(inbound)]
            line: incoming::Line::new(),
            #[cfg(inbound)]
            offer: None,
            #[cfg(inbound)]
            answer_after: None,
            #[cfg(inbound)]
            pickup: crate::pickup::Pickup::new(),
            #[cfg(inbound)]
            meter: crate::handset::acoustic::Meter::new(),
            #[cfg(inbound)]
            repeat_at: None,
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

    fn is_outgoing(&self) -> bool {
        #[cfg(daily)]
        {
            self.outgoing
        }
        #[cfg(not(daily))]
        {
            !cfg!(inbound)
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
        // Only one VOICE exchange is outstanding. Continue polling past
        // the first 65535 replies on a resident phone, skipping reserved 0.
        self.txn = crate::timing::next_transaction(self.txn).ok_or("voice-txn")?;
        #[cfg(daily)]
        let mut dial_buf = Buffer([0u8; 31]);
        let bytes: &[u8] = match step {
            Step::Notify => &numbered(NOTIFY, self.txn),
            Step::Idle | Step::Observe | Step::Release => &numbered(LIST, self.txn),
            #[cfg(inbound)]
            Step::Answer => &self
                .line
                .command(
                    self.offer.ok_or("offer")?,
                    incoming::Action::Answer,
                    self.txn,
                )
                .ok_or("answer")?,
            #[cfg(daily)]
            Step::Dial => {
                let n = self.dial.take_frame(self.txn, &mut dial_buf.0)?;
                &dial_buf.0[..n]
            }
            #[cfg(all(phone, not(inbound)))]
            Step::Dial => &to_mobile(&self.target, self.txn)?,
            #[cfg(not(phone))]
            Step::Dial => &numbered(DIAL, self.txn),
            Step::Hangup => &control(0x21, self.id.ok_or("voice-id")?, self.txn),
        };
        io.send(Channel::Status, self.peer.ok_or("voice-peer")?, bytes)?;
        self.step = step;
        self.deadline = now + 5000;
        #[cfg(any(not(inbound), daily))]
        if step == Step::Dial {
            self.deadline = now + 15_000;
        }
        match step {
            #[cfg(inbound)]
            Step::Answer => io.report(format_args!("VOICE answer=sent\n")),
            #[cfg(any(not(inbound), daily))]
            Step::Dial => io.report(format_args!("VOICE dial=sent\n")),
            Step::Hangup => io.report(format_args!("VOICE hangup=sent\n")),
            _ => Ok(()),
        }
    }

    pub fn abort(&mut self, io: &mut impl Io, _: &Inventory) {
        #[cfg(daily)]
        {
            self.dial.clear();
            self.ui_respawn.cancel();
            self.desired_route = audio_policy::Route::Earpiece;
            self.active_route = audio_policy::Route::Earpiece;
            self.speaker_wait = None;
            self.sms.close(io);
        }
        #[cfg(phone)]
        {
            #[cfg(inbound)]
            let _ = self.meter.close();
            let _ = self.audio.close();
            #[cfg(daily)]
            unsafe {
                crate::handset::hardware_voice_speaker(0);
            }
            self.client.close();
        }
        #[cfg(inbound)]
        {
            self.pickup.close();
            if !self.is_outgoing() && !self.line.answered() {
                return;
            }
        }
        if self.id.is_some() && self.step == Step::Observe {
            let _ = self.send(io, Step::Hangup, 0);
        }
    }

    fn released(&mut self, io: &mut impl Io) -> Result<bool> {
        #[cfg(inbound)]
        self.pickup.close();
        self.id = None;
        #[cfg(phone)]
        {
            #[cfg(inbound)]
            self.meter.close()?;
            let restored = self.audio.close();
            #[cfg(daily)]
            unsafe {
                crate::handset::hardware_voice_speaker(0);
            }
            if self.audio_on && restored.is_ok() {
                io.report(format_args!("PHONE audio=closed\n"))?;
            }
            let ended = self.client.notify(b"X");
            if !cfg!(daily) {
                self.client.close();
            }
            restored?;
            ended?;
        }
        if !cfg!(daily) {
            io.close(Channel::Status);
        }
        if let Some(reason) = self.reason {
            io.report(format_args!("VOICE end={reason}\n"))?;
        }
        io.report(format_args!("VOICE idle=after\n"))?;
        #[cfg(daily)]
        {
            self.active = false;
            self.outgoing = false;
            self.dial.clear();
            self.desired_route = audio_policy::Route::Earpiece;
            self.active_route = audio_policy::Route::Earpiece;
            self.speaker_wait = None;
            self.offer = None;
            self.line.clear();
            self.answer_after = None;
            self.closing = false;
            self.audio_on = false;
            self.last = None;
            self.reason = None;
            self.step = Step::Observe;
            self.deadline = 0;
            self.due = 0;
            self.end_at = crate::timing::LIVE_END;
            return Ok(false);
        }
        #[cfg(not(daily))]
        Ok(true)
    }

    pub fn poll(&mut self, io: &mut impl Io, _inv: &Inventory, now: i64) -> Result<bool> {
        #[cfg(phone)]
        if self.waiting || (cfg!(daily) || self.id.is_some()) && self.step == Step::Observe {
            #[cfg(inbound)]
            self.meter.poll(io)?;
            #[cfg(inbound)]
            if let Some(reason) = self.client.ui_exit() {
                self.pickup.exited = true;
                #[cfg(daily)]
                self.ui_respawn
                    .on_exit(self.waiting, now, crate::timing::LIVE_END);
                io.report(format_args!("PHONE ui-exit={reason}\n"))?;
            }
            #[cfg(daily)]
            if self.ui_respawn.take_due(now) {
                self.client.restart_ui()?;
                io.report(format_args!("PHONE stage=ui-restart\n"))?;
            }
            #[cfg(daily)]
            self.sms
                .poll(io, &self.client, now, crate::timing::LIVE_END)?;
            #[cfg(daily)]
            if self.audio_on {
                self.sync_daily_audio(io, now)?;
            }
            loop {
                #[cfg(not(daily))]
                let Some(event) = self.client.command()? else {
                    break;
                };
                #[cfg(daily)]
                let event = {
                    let mut packet = Buffer([0; 180]);
                    let n = self.client.packet(&mut packet.0)?;
                    match &packet.0[..n] {
                        [] => break,
                        [b's', command @ ..] => {
                            self.sms.command(
                                io,
                                &self.client,
                                _inv,
                                now,
                                crate::timing::LIVE_END,
                                command,
                            )?;
                            continue;
                        }
                        [b'a', mode] => {
                            if let Some(route) = audio_policy::route_from_flag(*mode) {
                                self.desired_route = route;
                                if audio_policy::should_claim_speaker(
                                    self.audio_on,
                                    self.active_route,
                                    self.desired_route,
                                ) {
                                    unsafe { crate::handset::hardware_voice_speaker(1) };
                                } else {
                                    self.speaker_wait = None;
                                    unsafe { crate::handset::hardware_voice_speaker(0) };
                                }
                            }
                            continue;
                        }
                        [b'd', digits @ ..] => {
                            if self.waiting
                                || self.step != Step::Observe
                                || self.id.is_some()
                                || self.offer.is_some()
                                || self.dial.pending()
                                || now >= crate::timing::LIVE_END.saturating_sub(15_000)
                                || self.dial.queue(digits).is_err()
                            {
                                self.client.notify(b"N")?;
                                continue;
                            }
                            if self.deadline == 0 {
                                io.report(format_args!("PHONE stage=create\n"))?;
                                self.send(io, Step::Dial, now)?;
                                return Ok(false);
                            }
                            continue;
                        }
                        [event] => *event,
                        _ => return Err("phone-frame"),
                    }
                };
                let stage = match event {
                    #[cfg(inbound)]
                    b'V' if self.active && self.pickup.probe != measurement::Probe::Off => {
                        if self.pickup.probe == measurement::Probe::PlaybackOnly {
                            self.audio.check_uplink()?;
                        }
                        "cue"
                    }
                    #[cfg(inbound)]
                    b'F' if self.active && self.pickup.probe != measurement::Probe::Off => {
                        "cue-failed"
                    }
                    #[cfg(inbound)]
                    b'K' if self.offer.is_some() => {
                        self.pickup.invoked = true;
                        "ui-answer"
                    }
                    b'B' => "bus",
                    b'M' => "manager",
                    b'T' => {
                        self.client.start_ui()?;
                        "account"
                    }
                    b'U' => "ui",
                    #[cfg(daily)]
                    b'u' => "ui-ready",
                    b'P' => "interface",
                    b'Q' => "request",
                    #[cfg(inbound)]
                    b'L' if self.waiting => {
                        self.waiting = false;
                        self.end_at =
                            crate::timing::session_end(if cfg!(daily) { 200_000 } else { 174_000 });
                        self.send(io, Step::Observe, now)?;
                        "listen"
                    }
                    #[cfg(inbound)]
                    b'A' if self.offer.is_some() && !self.active && self.answer_after.is_none() => {
                        self.answer_after = Some(self.txn);
                        "answer"
                    }
                    #[cfg(not(inbound))]
                    b'D' if self.waiting => {
                        self.waiting = false;
                        io.report(format_args!("PHONE stage=create\n"))?;
                        self.send(io, Step::Dial, now)?;
                        return Ok(false);
                    }
                    #[cfg(inbound)]
                    b'H' if self.pickup.deferred
                        && (self.answer_after.is_none() || self.pickup.direct) =>
                    {
                        // A disappearing handler is not a manual reject. Leave
                        // the unsolicited call ringing for its owner to end.
                        io.report(format_args!("PHONE stage=detached\n"))?;
                        continue;
                    }
                    b'H' if self.id.is_some() => {
                        #[cfg(daily)]
                        if self.step != Step::Observe {
                            continue;
                        }
                        self.closing = true;
                        self.end_at = now;
                        #[cfg(daily)]
                        if self.deadline == 0 {
                            self.due = now;
                        }
                        "release"
                    }
                    #[cfg(daily)]
                    b'H' => {
                        if self.dial.pending() {
                            self.dial.clear();
                            self.client.notify(b"N")?;
                        } else if self.step == Step::Dial {
                            self.closing = true;
                        }
                        continue;
                    }
                    n @ 1..=31 => {
                        io.report(format_args!("PHONE diagnostic={n}\n"))?;
                        continue;
                    }
                    n if n >= 128 => {
                        io.report(format_args!("PHONE error={}\n", n - 128))?;
                        return Err("phone-client");
                    }
                    _ => return Err("phone-command"),
                };
                io.report(format_args!("PHONE stage={stage}\n"))?;
            }
            #[cfg(inbound)]
            if self.pickup.fallback
                && self.pickup.invoked
                && self.pickup.exited
                && self.offer.is_some()
                && self.answer_after.is_none()
                && !self.active
                && now < self.end_at
            {
                // Only the explicit, per-offer acoustic fallback allows this.
                // Still require the live QMI instance check below before Answer.
                self.pickup.direct = true;
                self.answer_after = Some(self.txn);
                io.report(format_args!("PHONE stage=direct-answer\n"))?;
            }
            if self.waiting {
                return if now >= self.deadline {
                    Err("phone-timeout")
                } else {
                    Ok(false)
                };
            }
        }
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
            #[cfg(inbound)]
            Step::Answer => 0x22,
            #[cfg(any(not(inbound), daily))]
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
            #[cfg(daily)]
            if self.step == Step::Dial {
                self.deadline = 0;
                self.step = Step::Observe;
                self.due = now + 400;
                self.closing = false;
                self.client.notify(b"N")?;
                return Ok(false);
            }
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
                #[cfg(phone)]
                {
                    self.client.start()?;
                    #[cfg(not(inbound))]
                    {
                        self.target = destination()?;
                        self.client.notify(&self.target)?;
                    }
                    self.waiting = true;
                    self.deadline = now + crate::timing::PHONE_READY_MS;
                }
                #[cfg(not(phone))]
                self.send(io, Step::Dial, now)?;
            }
            #[cfg(inbound)]
            Step::Answer => {
                if info.is_some_and(|v| v != self.id.as_slice()) {
                    return Err("answer-id");
                }
                io.report(format_args!("VOICE answer=accepted\n"))?;
                self.send(io, Step::Observe, now)?;
            }
            #[cfg(any(not(inbound), daily))]
            Step::Dial => {
                let Some(&[id]) = info else {
                    return Err("voice-id");
                };
                self.id = Some(id);
                #[cfg(daily)]
                {
                    self.outgoing = true;
                }
                self.step = Step::Observe;
                // Leave time for a network fallback and the confirmed release
                // before the IMS PDN is torn down.
                self.end_at = if cfg!(daily) {
                    #[cfg(daily)]
                    {
                        if self.closing {
                            now
                        } else {
                            crate::timing::LIVE_END
                        }
                    }
                    #[cfg(not(daily))]
                    {
                        (now + 45_000).min(174_000)
                    }
                } else {
                    (now + 45_000).min(174_000)
                };
                io.report(format_args!("VOICE dial=accepted\n"))?;
                #[cfg(phone)]
                self.client.notify(b"O")?;
                self.send(io, Step::Observe, now)?;
            }
            Step::Observe | Step::Release => {
                if let Some(id) = self.id {
                    self.reason = self.reason.or_else(|| end_reason(fields[0x18]?, id));
                }
                #[cfg(inbound)]
                if self.step == Step::Observe && !self.is_outgoing() {
                    // A fresh call list after the UI action must still name the same
                    // single incoming offer. Never answer waiting or reused calls.
                    match self.line.observe(info)? {
                        Some(incoming::Event::Coming(instance)) => {
                            #[cfg(daily)]
                            if self.dial.pending() {
                                self.dial.clear();
                                self.client.notify(b"N")?;
                            }
                            let call = calls(info)?.find(|c| c.state == 2).ok_or("offer")?;
                            self.id = Some(call.id);
                            self.offer = Some(instance);
                            if !cfg!(daily) {
                                self.pickup.offer(io)?;
                            }
                            if !self.pickup.deferred {
                                self.client.notify(b"I")?;
                            }
                        }
                        Some(incoming::Event::Ended(_)) => {
                            // State 8 still occupies a modem slot. A remote hangup
                            // must progress to ended/absent before declaring idle.
                            if let Some(live) = calls(info)?.find(|c| c.state != 9) {
                                if Some(live.id) != self.id || live.state != 8 {
                                    self.id = None;
                                    return Err("voice-unowned");
                                }
                                self.pickup.close();
                                self.meter.close()?;
                                self.step = Step::Release;
                                self.end_at = now + 8000;
                            } else {
                                return self.released(io);
                            }
                        }
                        Some(incoming::Event::Active(_)) if self.answer_after.is_none() => {
                            return Err("answer-unowned");
                        }
                        _ => (),
                    }
                    if self.id.is_none() {
                        #[cfg(daily)]
                        if self.dial.pending() {
                            if now < crate::timing::LIVE_END.saturating_sub(15_000) {
                                io.report(format_args!("PHONE stage=create\n"))?;
                                self.send(io, Step::Dial, now)?;
                                return Ok(false);
                            }
                            self.dial.clear();
                            self.client.notify(b"N")?;
                        }
                        if now >= self.end_at {
                            #[cfg(daily)]
                            self.sms.close(io);
                            self.client.close();
                            io.close(Channel::Status);
                            io.report(format_args!("PHONE stage=no-offer\n"))?;
                            return Ok(true);
                        }
                        self.due = now + 400;
                        return Ok(false);
                    }
                }
                let Some(call) = calls(info)?.find(|c| Some(c.id) == self.id) else {
                    return self.released(io);
                };
                if call.direction != if self.is_outgoing() { 1 } else { 2 }
                    || !matches!(call.kind, 0 | 2)
                    || call.multiparty
                {
                    self.id = None;
                    return Err("voice-unowned");
                }
                if self.last != Some(call) {
                    self.last = Some(call);
                    #[cfg(phone)]
                    if self.step == Step::Observe {
                        if call.state == 5 {
                            self.client.notify(b"R")?;
                        }
                        if call.state == 3 {
                            self.client.notify(b"C")?;
                        }
                        if matches!(call.state, 3 | 5) && !self.audio_on {
                            #[cfg(daily)]
                            let open_result = {
                                let vol = audio_policy::clamp_volume(unsafe {
                                    crate::handset::hardware_volume()
                                });
                                let res = self
                                    .audio
                                    .open_route(audio_policy::Route::Earpiece, vol);
                                if res.is_ok() {
                                    self.active_route = audio_policy::Route::Earpiece;
                                    self.volume = vol;
                                }
                                res
                            };
                            #[cfg(not(daily))]
                            let open_result = self.audio.open();
                            match open_result {
                                Ok(()) => {
                                    self.audio_on = true;
                                    io.report(format_args!("PHONE audio=duplex\n"))?;
                                }
                                Err(e) => {
                                    io.report(format_args!(
                                        "PHONE audio=failed step={} cause={e}\n",
                                        self.audio.step
                                    ))?;
                                    self.audio.close()?;
                                    self.end_at = now;
                                }
                            }
                        }
                    }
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
                    #[cfg(inbound)]
                    if !self.is_outgoing()
                        && call.state == 2
                        && self.answer_after.is_none()
                        && now < self.end_at
                        && self.pickup.requested()?
                    {
                        self.client
                            .notify(if self.pickup.deferred { b"J" } else { b"Y" })?;
                        io.report(format_args!("PHONE stage=pickup\n"))?;
                    }
                    #[cfg(inbound)]
                    if !self.is_outgoing()
                        && call.state == 2
                        && self.answer_after.is_some_and(|before| before != self.txn)
                        && !self.line.answered()
                        && now < self.end_at
                        && (!self.pickup.direct || (call.kind == 2 && call.mode == 4))
                    {
                        self.send(io, Step::Answer, now)?;
                        return Ok(false);
                    }
                    if call.state == 3 && !self.active {
                        self.active = true;
                        #[cfg(inbound)]
                        if self.pickup.probe != measurement::Probe::Off && self.audio_on {
                            let probe = self.pickup.probe;
                            self.client.notify(b"Z")?;
                            if probe.measures() {
                                self.meter
                                    .start(io, probe.repeats().then_some(&self.audio))?;
                            } else {
                                io.report(format_args!("PHONE probe=playback\n"))?;
                            }
                            if probe.repeats() {
                                self.repeat_at = Some(now + measurement::REPEAT_MS as i64);
                            }
                        }
                        if !cfg!(daily) {
                            self.end_at = self.end_at.min(
                                now + if cfg!(inbound) {
                                    75_000
                                } else if cfg!(phone) {
                                    12_000
                                } else {
                                    3000
                                },
                            );
                        }
                    }
                    // Never replay the cue on a timer alone. Require a fresh
                    // active call-list response for the same connection.
                    #[cfg(inbound)]
                    if call.state == 3
                        && !self.closing
                        && now < self.end_at
                        && self.repeat_at.is_some_and(|at| now >= at)
                    {
                        self.repeat_at = None;
                        self.client.notify(b"z")?;
                    }
                    #[cfg(phone)]
                    if self.active
                        && now >= self.end_at.saturating_sub(3000)
                        && now < self.end_at
                        && !self.closing
                    {
                        self.closing = true;
                        #[cfg(inbound)]
                        if !self.pickup.exited {
                            self.client.notify(b"E")?;
                        }
                        #[cfg(not(inbound))]
                        self.client.notify(b"E")?;
                    }
                    if now >= self.end_at {
                        #[cfg(inbound)]
                        if !self.is_outgoing() && !self.line.answered() && !self.closing {
                            self.pickup.close();
                            return Err("offer-expired");
                        }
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

    #[cfg(daily)]
    fn sync_daily_audio(&mut self, io: &mut impl Io, now: i64) -> Result<()> {
        use audio_policy::{Route, SPEAKER_WAIT_MS, clamp_volume};
        let vol = clamp_volume(unsafe { crate::handset::hardware_volume() });
        if self.desired_route != self.active_route {
            match self.desired_route {
                Route::Speaker => {
                    unsafe { crate::handset::hardware_voice_speaker(1) };
                    if unsafe { crate::handset::hardware_speaker_busy() } != 0 {
                        let deadline = *self.speaker_wait.get_or_insert(now + SPEAKER_WAIT_MS);
                        if now < deadline {
                            return Ok(());
                        }
                        self.speaker_wait = None;
                        unsafe { crate::handset::hardware_voice_speaker(0) };
                        self.desired_route = Route::Earpiece;
                        io.report(format_args!("PHONE audio=speaker-busy\n"))?;
                        return Ok(());
                    }
                    self.speaker_wait = None;
                    let _ = self.audio.close();
                    match self.audio.open_route(Route::Speaker, vol) {
                        Ok(()) => {
                            self.active_route = Route::Speaker;
                            self.volume = vol;
                            io.report(format_args!("PHONE audio=speaker\n"))?;
                        }
                        Err(e) => {
                            io.report(format_args!(
                                "PHONE audio=speaker-failed step={} cause={e}\n",
                                self.audio.step
                            ))?;
                            let _ = self.audio.close();
                            unsafe { crate::handset::hardware_voice_speaker(0) };
                            self.desired_route = Route::Earpiece;
                            self.active_route = Route::Earpiece;
                            if self.audio.open_route(Route::Earpiece, vol).is_ok() {
                                self.volume = vol;
                            } else {
                                self.audio_on = false;
                                self.end_at = now;
                            }
                        }
                    }
                    return Ok(());
                }
                Route::Earpiece => {
                    self.speaker_wait = None;
                    let _ = self.audio.close();
                    unsafe { crate::handset::hardware_voice_speaker(0) };
                    if self.audio.open_route(Route::Earpiece, vol).is_ok() {
                        self.active_route = Route::Earpiece;
                        self.volume = vol;
                        io.report(format_args!("PHONE audio=earpiece\n"))?;
                    } else {
                        let _ = self.audio.close();
                        self.audio_on = false;
                        self.end_at = now;
                    }
                    return Ok(());
                }
            }
        }
        if self.desired_route == self.active_route
            && !audio_policy::should_claim_speaker(
                self.audio_on,
                self.active_route,
                self.desired_route,
            )
        {
            self.speaker_wait = None;
            unsafe { crate::handset::hardware_voice_speaker(0) };
        }
        if vol != self.volume {
            if self.audio.set_volume(vol)? {
                self.volume = vol;
                io.report(format_args!("PHONE volume={vol}\n"))?;
            }
        }
        Ok(())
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
        pub const fn new() -> Self {
            Self {
                next: 0,
                current: None,
            }
        }
        pub fn answered(&self) -> bool {
            self.current.as_ref().is_some_and(|c| c.answered)
        }
        #[cfg(any(daily, test))]
        pub fn clear(&mut self) {
            self.current = None;
        }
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

// 7.3.9 q6asm_dai_open constrains both period and buffer to 480-frame
// multiples, including capture. Use 20 ms blocks and half-open time windows.
#[cfg(any(test, inbound))]
pub mod measurement {
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Probe {
        Off,
        Single,
        Repeat,
        PlaybackOnly,
    }

    impl Probe {
        pub fn from_reply(key: u8, deferred: bool) -> Option<Self> {
            match key {
                b'A' => Some(Self::Off),
                b'P' => Some(Self::Single),
                b'F' if deferred => Some(Self::Single),
                b'R' => Some(Self::Repeat),
                b'C' => Some(Self::PlaybackOnly),
                _ => None,
            }
        }
        pub fn repeats(self) -> bool {
            matches!(self, Self::Repeat | Self::PlaybackOnly)
        }
        pub fn measures(self) -> bool {
            matches!(self, Self::Single | Self::Repeat)
        }
    }

    pub const RATE: usize = 48_000;
    const MS: usize = 20;
    pub const FRAMES: usize = RATE * MS / 1000;
    pub const BLOCKS: usize = 18_800 / MS;
    pub fn slot(block: usize) -> Option<usize> {
        match block * MS {
            850..3540 => Some(0),
            4370..6850 => Some(1),
            8750..13250 => Some(2),
            16100..18800 => Some(3),
            _ => None,
        }
    }
    pub const REPEAT_MS: usize = 19_000;
    pub const EXTENDED: usize = (REPEAT_MS + 6_200) / MS;
    pub const REPEAT_FLAG: i32 = 8;
    pub fn extended_slot(block: usize) -> Option<usize> {
        match (block * MS).checked_sub(REPEAT_MS) {
            None => slot(block),
            Some(850..4000) => Some(4),
            Some(4600..6200) => Some(5),
            _ => None,
        }
    }
    pub fn repeated(sums: [u64; 6], counts: [u64; 6]) -> i32 {
        let first = result(
            [sums[0], sums[1], sums[2], sums[3]],
            [counts[0], counts[1], counts[2], counts[3]],
        );
        if first > 3 {
            return first;
        }
        if counts[4] == 0 || counts[5] == 0 {
            return 6;
        }
        let late = exceeds(
            sums[4],
            counts[4],
            [(sums[3], counts[3]), (sums[5], counts[5])],
        );
        REPEAT_FLAG | first | (i32::from(late) << 2)
    }
    // Compare per-sample means without rounding quiet audio to zero.
    fn exceeds(sum: u64, count: u64, quiet: [(u64, u64); 2]) -> bool {
        sum > count && quiet.into_iter().all(|(s, n)| sum * n > 2 * s * count)
    }
    pub fn result(sums: [u64; 4], counts: [u64; 4]) -> i32 {
        if counts.contains(&0) {
            return 6;
        }
        if sums == [0; 4] {
            return 7;
        }
        let quiet = [(sums[1], counts[1]), (sums[3], counts[3])];
        i32::from(exceeds(sums[0], counts[0], quiet))
            | (i32::from(exceeds(sums[2], counts[2], quiet)) << 1)
    }
}

#[cfg(test)]
mod incoming_tests {
    #[test]
    fn top_mic_windows_and_noise_floor() {
        use super::measurement::*;
        assert_eq!(FRAMES % 480, 0);
        assert_eq!(FRAMES * BLOCKS, RATE * 188 / 10);
        assert_eq!(slot(50), Some(0));
        assert_eq!(slot(250), Some(1));
        assert_eq!(slot(400), None);
        assert_eq!(slot(450), Some(2));
        assert_eq!(slot(700), None);
        assert_eq!(slot(900), Some(3));
        assert_eq!(result([0; 4], [1; 4]), 7);
        assert_eq!(result([1; 4], [0; 4]), 6);
        for bits in 0..4 {
            let mut sums = [0; 4];
            let mut counts = [0; 4];
            for i in (0..BLOCKS).filter_map(slot) {
                sums[i] += [10 + (bits & 1), 3, 10 + (bits >> 1), 5][i];
                counts[i] += 1;
            }
            assert_eq!(result(sums, counts), bits as i32);
        }
    }

    #[test]
    fn playback_only_never_requests_a_measurement() {
        use super::measurement::Probe;
        for deferred in [false, true] {
            for key in 0..=255 {
                let probe = Probe::from_reply(key, deferred);
                assert_eq!(
                    probe.is_some_and(Probe::measures),
                    matches!(key, b'P' | b'R') || (key == b'F' && deferred)
                );
                assert_eq!(
                    probe.is_some_and(Probe::repeats),
                    matches!(key, b'R' | b'C')
                );
                assert_eq!(probe == Some(Probe::Off), key == b'A');
                assert_eq!(probe == Some(Probe::PlaybackOnly), key == b'C');
            }
        }
    }
    #[test]
    fn second_cue_uses_its_own_quiet_windows() {
        use super::measurement::*;
        assert_eq!(extended_slot(REPEAT_MS / 20), None);
        assert_eq!(extended_slot(20_000 / 20), Some(4));
        assert_eq!(extended_slot(24_000 / 20), Some(5));
        assert_eq!(extended_slot(EXTENDED), None);
        for flags in 0..8 {
            let mut sums = [0; 6];
            let mut counts = [0; 6];
            for i in (0..EXTENDED).filter_map(extended_slot) {
                sums[i] += [
                    10 + (flags & 1),
                    3,
                    10 + (flags >> 1 & 1),
                    5,
                    14 + (flags >> 2 & 1),
                    7,
                ][i];
                counts[i] += 1;
            }
            assert_eq!(repeated(sums, counts), REPEAT_FLAG | flags as i32);
            counts[5] = 0;
            assert_eq!(repeated(sums, counts), 6);
        }
        assert_eq!(repeated([0; 6], [1; 6]), 7);
    }

    use super::incoming::{Action::*, Event::*, Line};
    #[test]
    fn daily_audio_policy_and_ui_respawn_bounds() {
        use super::audio_policy::*;
        use super::ui_policy::*;
        assert_eq!(clamp_volume(-3), 0);
        assert_eq!(clamp_volume(0), 0);
        assert_eq!(clamp_volume(3), 3);
        assert_eq!(clamp_volume(5), 5);
        assert_eq!(clamp_volume(99), 5);
        assert_eq!(
            (0..=5).map(earpiece_gain).collect::<Vec<_>>(),
            vec![64, 74, 78, 81, 84, 88]
        );
        assert_eq!(earpiece_gain(9), 88);
        assert_eq!(speaker_volume_step(3, 0), None);
        assert_eq!(speaker_volume_step(3, -1), None);
        assert_eq!(speaker_volume_step(0, 10), Some(0));
        assert_eq!(speaker_volume_step(5, 10), Some(10));
        assert_eq!(speaker_volume_step(3, 10), Some(6));
        assert_eq!(route_from_flag(0), Some(Route::Earpiece));
        assert_eq!(route_from_flag(1), Some(Route::Speaker));
        assert_eq!(route_from_flag(2), None);
        // Rapid enable -> cancel before switch completes must release speaker claim.
        assert!(!should_claim_speaker(false, Route::Earpiece, Route::Speaker));
        assert!(should_claim_speaker(true, Route::Earpiece, Route::Speaker));
        assert!(!should_claim_speaker(true, Route::Earpiece, Route::Earpiece));
        assert!(should_claim_speaker(true, Route::Speaker, Route::Earpiece));
        assert!(should_claim_speaker(true, Route::Speaker, Route::Speaker));
        assert!(SPEAKER_WAIT_MS > 0);

        let mut respawn = Respawn::new();
        respawn.on_exit(true, 10_000, 100_000);
        assert!(!respawn.take_due(20_000));
        respawn.on_exit(false, 90_000, 100_000);
        assert!(!respawn.take_due(95_000));
        respawn.on_exit(false, 10_000, 100_000);
        respawn.cancel();
        assert!(!respawn.take_due(20_000));
        for n in 0..MAX_UI_RESTARTS {
            let t = 10_000 + i64::from(n) * 2_000;
            respawn.on_exit(false, t, 200_000);
            assert!(!respawn.take_due(t + UI_RESTART_COOLDOWN_MS - 1));
            assert!(respawn.take_due(t + UI_RESTART_COOLDOWN_MS));
        }
        // Sixth exit inside the 60 s crash-loop window is suppressed.
        respawn.on_exit(false, 30_000, 200_000);
        assert!(!respawn.take_due(40_000));
        // After the sliding window expires, recovery works again (no lifetime cap).
        let later = 11_000 + UI_RESTART_WINDOW_MS;
        respawn.on_exit(false, later, 200_000);
        assert!(respawn.take_due(later + UI_RESTART_COOLDOWN_MS));
    }

    #[test]
    fn daily_dial_packet_and_queue_erase_digits() {
        let mut out = [0u8; 31];
        let n = super::dial_packet(b"10086", 0x1234, &mut out).unwrap();
        assert_eq!(n, 15);
        assert_eq!(&out[..n], b"\0\x34\x12\x20\0\x08\0\x01\x05\010086");
        let n = super::dial_packet(b"+8610086", 1, &mut out).unwrap();
        assert_eq!(n, 18);
        assert_eq!(&out[..n], b"\0\x01\x00\x20\0\x0b\0\x01\x08\0+8610086");
        assert_eq!(super::dial_packet(b"10086", 0, &mut out), Err("voice-target"));
        for good in [
            b"10086".as_slice(),
            b"+8610086",
            b"13800138000",
            b"114",
            b"12345678901234567890",
            b"+12345678901234567890",
        ] {
            assert!(super::valid_dial_number(good), "{good:?}");
        }
        for bad in [
            b"".as_slice(),
            b"+",
            b"++10086",
            b"10086#",
            b"*10086",
            b"10086a",
            b"100 86",
            b"123456789012345678901",
            b"+123456789012345678901",
        ] {
            assert!(!super::valid_dial_number(bad), "{bad:?}");
            assert_eq!(super::dial_packet(bad, 1, &mut out), Err("voice-target"));
        }
        let mut dial = super::outgoing::Dial::new();
        assert!(!dial.pending());
        assert_eq!(dial.take_frame(1, &mut out), Err("voice-target"));
        assert!(dial.queue(b"10086#").is_err());
        assert!(!dial.pending());
        dial.queue(b"10086").unwrap();
        assert!(dial.pending());
        assert_eq!(dial.queue(b"10010"), Err("voice-target"));
        let n = dial.take_frame(7, &mut out).unwrap();
        assert!(!dial.pending());
        assert_eq!(&out[..n], b"\0\x07\x00\x20\0\x08\0\x01\x05\010086");
        assert_eq!(dial.take_frame(8, &mut out), Err("voice-target"));
        dial.queue(b"10010").unwrap();
        dial.clear();
        assert!(!dial.pending());
        assert_eq!(dial.take_frame(9, &mut out), Err("voice-target"));
    }

    #[test]
    fn paired_target_is_exact() {
        let number = b"13000000000";
        let frame = super::to_mobile(number, 0x1234).unwrap();
        assert_eq!(frame[..10], [0, 0x34, 0x12, 0x20, 0, 14, 0, 1, 11, 0]);
        assert_eq!(&frame[10..], number);
        for bad in [
            b"10086".as_slice(),
            b"112",
            b"12345678901",
            b"1300000000#",
            b"130000000000",
        ] {
            assert!(super::to_mobile(bad, 1).is_err());
        }
    }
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

    #[test]
    fn clear_drops_stale_offer_without_spurious_ended_event() {
        let mut line = Line::default();
        let Some(Coming(first)) = line.observe(Some(OFFER)).unwrap() else {
            panic!()
        };
        assert_eq!(first.slot(), 1);
        line.clear();
        assert_eq!(line.observe(None), Ok(None));
        assert_eq!(line.command(first, Answer, 1), None);
        assert_eq!(line.command(first, Release, 2), None);
        let Some(Coming(second)) = line.observe(Some(OFFER)).unwrap() else {
            panic!()
        };
        assert_ne!(second, first);
        assert_eq!(second.slot(), 2);
    }
}
