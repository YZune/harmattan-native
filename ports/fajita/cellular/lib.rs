// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 CSD bindings. Offline replay and the paired, live CMNET service
//! have different entry points. Neither receives the subscriber identity.
#![cfg_attr(not(test), no_std)]
#![cfg_attr(any(mobile, phone), allow(dead_code))]

use core::ffi::CStr;

#[cfg(not(test))]
mod bus;
#[cfg(any(test, all(phone,daily)))]
mod text;
#[cfg(any(mobile, all(phone, daily, pr13_overlay)))]
#[path = "../baseband/timing.rs"]
mod timing;
#[cfg(any(test, all(phone, daily, pr13_overlay)))]
#[path = "../upstart/session_address.rs"]
mod session_address;
#[cfg(not(any(test, mobile, phone)))]
mod replay;

type Text = &'static CStr;

// Both the PR1.3 launcher and the daily phone client can request activation.
// Let the session bus serialize them. Once acquired, never silently attach
// to a replacement service or issue a second activation in this session.
#[cfg(any(test, all(phone, daily)))]
fn activation_owner(
    current: i32,
    start: impl FnOnce() -> Option<u32>,
    lookup: impl FnOnce() -> Option<i32>,
) -> Option<i32> {
    if current == 0 && !matches!(start(), Some(1 | 2)) {
        return None;
    }
    lookup().filter(|&pid| pid > 1 && (current == 0 || current == pid))
}

// The complete retail root can activate ring through AccountManager before
// the phone bridge arrives. Pin its executable once, then retain its bus PID.
#[cfg(any(test, all(phone, daily, pr13_overlay)))]
fn ring_owner(
    current: i32,
    owner: Option<i32>,
    verify: impl FnOnce(i32) -> bool,
) -> Result<i32, i32> {
    let pid = owner.ok_or(if current == 0 { 61 } else { 35 })?;
    if current == 0 && !verify(pid) {
        return Err(62);
    }
    Ok(pid)
}

#[cfg(any(test, all(phone, daily, pr13_overlay)))]
const RING_PROGRAM: Text = c"/usr/lib/telepathy/telepathy-ring";

// Accept ordinary phone numbers with an optional leading '+' and 1..=20
// ASCII digits. Keep MMI/USSD strings (*, #) and control bytes closed.
#[cfg(any(test, all(phone, daily)))]
pub(crate) fn dial_number(raw: &[u8]) -> bool {
    let digits = raw.strip_prefix(b"+").unwrap_or(raw);
    (1..=20).contains(&digits.len()) && digits.iter().all(u8::is_ascii_digit)
}

// OHM libohm_media.so emits PrivacyOverride(boolean): true = public
// (speakerphone), false = default/private (earpiece). Ignore unknown values.
#[cfg(any(test, all(phone, daily)))]
pub(crate) fn privacy_speaker(mode: u32) -> Option<bool> {
    match mode {
        1 => Some(true),
        0 => Some(false),
        _ => None,
    }
}

#[cfg(any(test, all(phone, daily)))]
pub(crate) fn call_status_cause(state: u32) -> (u32, u32) {
    if state == 9 { (1, 3) } else { (0, 0) }
}

#[cfg(any(test, all(phone, daily, pr13_overlay)))]
fn ring_activation(args: [&CStr; 3], bus: &CStr, address: &CStr) -> bool {
    args == [c"/bin/telephony", c"--activate-ring", RING_PROGRAM]
        && bus == c"session"
        && session_address::session_address(address.to_bytes())
}

#[cfg(any(test, all(phone, daily, pr13_overlay)))]
fn ring_timeout(deadline: i64, now: i64) -> Option<i32> {
    let us = i32::try_from(deadline.checked_sub(now)?).ok()?;
    (us > 0).then(|| 1 + (us - 1) / 1000)
}

#[cfg(any(test, all(phone, daily, pr13_overlay)))]
fn acquired(expected: &CStr, name: &CStr, old: &CStr, new: &CStr) -> Option<bool> {
    if expected != name {
        return Some(false);
    }
    // A release or replacement is terminal, never a reason to activate again.
    (old.to_bytes().is_empty() && new.to_bytes().starts_with(b":")).then_some(true)
}

// The bridge claims Call first and SMS last on one connection. Subscribe
// before taking the initial sample. A wakeup only permits an owner check.
#[cfg(any(test, all(phone, daily, pr13_overlay)))]
fn ring_ready(
    deadline: i64,
    mut now: impl FnMut() -> i64,
    mut sms: bool,
    mut change: impl FnMut(i32) -> Option<bool>,
    mut owners: impl FnMut() -> (Option<i32>, Option<i32>),
    verify: impl FnOnce(i32) -> bool,
) -> bool {
    while !sms {
        let Some(event) = ring_timeout(deadline, now()).and_then(&mut change) else {
            return false;
        };
        sms = event;
    }
    if now() >= deadline {
        return false;
    }
    let (Some(call), Some(messages)) = owners() else {
        return false;
    };
    call > 1
        && call == messages
        && verify(call)
        && owners() == (Some(call), Some(call))
        && now() < deadline
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Card {
    Absent,
    Pin,
    Puk,
    Ready,
}

impl Card {
    // The PR1.3 SIMStatus::Status values observed in both statusComplete
    // and statusChanged are distinct from the wire strings.
    fn qt_status(self) -> i32 {
        match self {
            Self::Absent => 1,
            Self::Pin => 4,
            Self::Puk => 5,
            Self::Ready => 0,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Registration {
    Searching,
    Home,
    Roaming,
    Lost,
    Rejected,
    PowerOff,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Event {
    Card(Card),
    Network(Registration),
    Signal(u8),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct State {
    card: Card,
    network: Option<Registration>,
    bars: u8,
}

impl State {
    const EMPTY: Self = Self {
        card: Card::Absent,
        network: None,
        bars: 0,
    };

    fn sim(self) -> Text {
        match self.card {
            Card::Absent => c"NoSIM",
            Card::Pin => c"PINRequired",
            Card::Puk => c"PUKRequired",
            Card::Ready => c"Ok",
        }
    }

    // These strings have different spelling and case on each PR1.3 interface.
    fn registration(self) -> (Text, Text) {
        match self.network {
            None if self.card == Card::Absent => (c"NoSim", c"no-sim"),
            None => (c"Unknown", c"no-service"),
            Some(Registration::Searching) => (c"Searching", c"no-service"),
            Some(Registration::Home) => (c"Home", c"home"),
            Some(Registration::Roaming) => (c"Roaming", c"roam"),
            Some(Registration::Lost) => (c"NoCoverage", c"no-service"),
            Some(Registration::Rejected) => (c"Rejected", c"forbidden"),
            Some(Registration::PowerOff) => (c"PowerOff", c"offline"),
        }
    }

    fn registered(self) -> bool {
        matches!(
            self.network,
            Some(Registration::Home | Registration::Roaming)
        )
    }

    fn service(self) -> (Text, Text) {
        if self.registered() {
            (c"FullService", c"full-service")
        } else {
            (c"NoCoverage", c"no-coverage")
        }
    }

    // Only synthetic network labels are used by this replay. Never infer
    // packet data, a legacy radio technology or a real IMSI from registration.
    fn operator(self) -> Text {
        match self.network {
            Some(Registration::Home) if cfg!(mobile) => c"China Mobile",
            Some(Registration::Home) => c"CMCC Test",
            Some(Registration::Roaming) => c"Roaming Test",
            _ => c"",
        }
    }

    fn apply(&mut self, event: Event) -> bool {
        match event {
            Event::Card(card) if card != self.card => {
                *self = Self {
                    card,
                    ..Self::EMPTY
                };
            }
            Event::Card(_) => {}
            Event::Network(network) if self.card == Card::Ready => {
                if self.network != Some(network) {
                    self.network = Some(network);
                    self.bars = 0;
                }
            }
            Event::Signal(bars @ 0..=5) if self.registered() => self.bars = bars,
            _ => return false,
        }
        true
    }
}

#[derive(Debug, PartialEq, Eq)]
struct Adapter {
    generation: u32,
    last: u32,
    state: State,
}

impl Adapter {
    const NEW: Self = Self {
        generation: 1,
        last: 0,
        state: State::EMPTY,
    };

    fn restart(&mut self) -> Option<()> {
        *self = Self {
            generation: self.generation.checked_add(1)?,
            ..Self::NEW
        };
        Some(())
    }

    // A stale delivery must not resurrect an old signal level or SIM after a
    // service restart. Only advance the watermark after validation.
    fn accept(&mut self, generation: u32, sequence: u32, event: Event) -> bool {
        if generation != self.generation || sequence <= self.last || !self.state.apply(event) {
            return false;
        }
        self.last = sequence;
        true
    }
}

// The service accepts only the next index into this immutable script.
// The observer independently checks the resulting values via the retail APIs.
#[derive(Clone, Copy)]
enum Step {
    Event(Event),
    Duplicate,
    Restart,
    Stale,
}

const HOLD: usize = 18;
const STEPS: &[Step] = &[
    Step::Event(Event::Card(Card::Pin)),
    Step::Event(Event::Card(Card::Puk)),
    Step::Event(Event::Card(Card::Ready)),
    Step::Event(Event::Network(Registration::Searching)),
    Step::Event(Event::Network(Registration::Home)),
    Step::Event(Event::Signal(4)),
    Step::Event(Event::Signal(2)),
    Step::Event(Event::Network(Registration::Lost)),
    Step::Event(Event::Network(Registration::Rejected)),
    Step::Event(Event::Network(Registration::PowerOff)),
    Step::Event(Event::Network(Registration::Roaming)),
    Step::Event(Event::Signal(5)),
    Step::Duplicate,
    Step::Restart,
    Step::Stale,
    Step::Event(Event::Card(Card::Ready)),
    Step::Event(Event::Network(Registration::Home)),
    Step::Event(Event::Signal(4)),
    Step::Event(Event::Network(Registration::Lost)),
    Step::Event(Event::Card(Card::Absent)),
];

impl Adapter {
    fn advance(&mut self, step: Step) -> bool {
        match step {
            Step::Event(event) => self.accept(self.generation, self.last + 1, event),
            Step::Duplicate => !self.accept(self.generation, self.last, Event::Signal(0)),
            Step::Restart => self.restart().is_some(),
            Step::Stale => !self.accept(self.generation - 1, 99, Event::Card(Card::Ready)),
        }
    }
}

// Expected checkpoints, expressed independently of the adapter transitions.
fn expected(index: usize) -> State {
    use Registration::*;
    let (card, network, bars) = match index {
        0 | 14 | 15 | 20 => (Card::Absent, None, 0),
        1 => (Card::Pin, None, 0),
        2 => (Card::Puk, None, 0),
        3 | 16 => (Card::Ready, None, 0),
        4 => (Card::Ready, Some(Searching), 0),
        5 | 17 => (Card::Ready, Some(Home), 0),
        6 | 18 => (Card::Ready, Some(Home), 4),
        7 => (Card::Ready, Some(Home), 2),
        8 | 19 => (Card::Ready, Some(Lost), 0),
        9 => (Card::Ready, Some(Rejected), 0),
        10 => (Card::Ready, Some(PowerOff), 0),
        11 => (Card::Ready, Some(Roaming), 0),
        12 | 13 => (Card::Ready, Some(Roaming), 5),
        _ => unreachable!(),
    };
    State {
        card,
        network,
        bars,
    }
}

#[cfg(any(test, mobile))]
fn parameter(key: &[u8], value: &[u8]) -> Option<u8> {
    match (key, value) {
        (b"APN", b"cmnet") => Some(b'A'),
        (b"Username" | b"Password" | b"PDPAddress", b"") | (b"PDPType", b"IP") => Some(b'V'),
        _ => None,
    }
}

#[cfg(any(test, mobile))]
fn address(bytes: &[u8; 4]) -> [u8; 16] {
    let mut buf = [0; 16];
    let mut i = 0;
    for &v in bytes {
        if i > 0 {
            buf[i] = b'.';
            i += 1
        }
        if v >= 100 {
            buf[i] = b'0' + v / 100;
            i += 1
        }
        if v >= 10 {
            buf[i] = b'0' + v / 10 % 10;
            i += 1
        }
        buf[i] = b'0' + v % 10;
        i += 1;
    }
    buf[i] = 0;
    buf
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dial_number_accepts_plain_and_international_digits_only() {
        for good in [
            b"10086".as_slice(),
            b"+8610086",
            b"13800138000",
            b"114",
            b"01010086",
            b"12345678901234567890",
            b"+12345678901234567890",
        ] {
            assert!(dial_number(good), "{good:?}");
        }
        for bad in [
            b"".as_slice(),
            b"+",
            b"++10086",
            b"10086+",
            b"10086#",
            b"*10086",
            b"10086a",
            b"100 86",
            b"10086\0",
            b"123456789012345678901",
            b"+123456789012345678901",
        ] {
            assert!(!dial_number(bad), "{bad:?}");
        }
    }

    #[test]
    fn session_activation_joins_either_start_order_and_pins_the_owner() {
        // DBUS_START_REPLY_SUCCESS and DBUS_START_REPLY_ALREADY_RUNNING.
        for reply in [1, 2] {
            let first = activation_owner(0, || Some(reply), || Some(52));
            assert_eq!(first, Some(52));
            assert_eq!(ring_owner(0, first, |_| false), Err(62));
            let pid = ring_owner(0, first, |p| p == 52).unwrap();
            let live = activation_owner(pid, || panic!(), || Some(52));
            assert_eq!(ring_owner(pid, live, |_| panic!()), Ok(52));
            for lost in [None, Some(53)] {
                let owner = activation_owner(pid, || panic!(), || lost);
                assert_eq!(owner, None);
                assert_eq!(ring_owner(pid, owner, |_| panic!()), Err(35));
            }
        }
        for bad in [None, Some(0), Some(3)] {
            let owner = activation_owner(0, || bad, || panic!());
            assert_eq!(owner, None);
            assert_eq!(ring_owner(0, owner, |_| panic!()), Err(61));
        }
        for bad in [None, Some(0), Some(1)] {
            let owner = activation_owner(0, || Some(1), || bad);
            assert_eq!(owner, None);
            assert_eq!(ring_owner(0, owner, |_| panic!()), Err(61));
        }
    }

    #[test]
    fn ring_activation_accepts_only_the_fixed_session_request() {
        let args = [c"/bin/telephony", c"--activate-ring", RING_PROGRAM];
        let session = c"unix:path=/tmp/bus";
        assert!(ring_activation(args, c"session", session));
        let published = c"unix:path=/tmp/bus,guid=0123456789abcdef0123456789abcdef";
        assert!(ring_activation(args, c"session", published));
        assert!(!ring_activation(
            args,
            c"session",
            c"unix:path=/tmp/bus,guid=bad"
        ));
        assert!(!ring_activation(args, c"system", session));
        assert!(!ring_activation(args, c"session", c"unix:path=/tmp/other"));
        for i in 0..3 {
            let mut bad = args;
            bad[i] = c"other";
            assert!(!ring_activation(bad, c"session", session));
        }
    }

    #[test]
    fn only_the_requested_name_acquisition_wakes_ring() {
        let sms = c"com.nokia.csd.SMS";
        assert_eq!(acquired(sms, c"other", c"", c":1.5"), Some(false));
        assert_eq!(acquired(sms, sms, c"", c":1.5"), Some(true));
        for (old, new) in [(c":1.5", c""), (c":1.5", c":1.6"), (c"", c"")] {
            assert_eq!(acquired(sms, sms, old, new), None);
        }
    }

    #[test]
    fn ring_checks_both_names_before_and_after_the_executable() {
        let current = (Some(41), Some(41));
        let ready = |first, last, verified| {
            let mut pairs = [first, last].into_iter();
            let owners = || pairs.next().unwrap();
            ring_ready(
                10,
                || 1,
                true,
                |_| panic!(),
                owners,
                |id| verified && id == 41,
            )
        };
        assert!(ready(current, current, true));
        assert!(!ready(current, current, false));
        for pair in [
            (None, Some(41)),
            (Some(41), None),
            (Some(41), Some(42)),
            (Some(1), Some(1)),
            (Some(42), Some(42)),
        ] {
            assert!(!ready(pair, current, true));
            assert!(!ready(current, pair, true));
        }
    }

    #[test]
    fn no_sim_timeout_or_disconnect_never_starts_ring() {
        let clock = core::cell::Cell::new(1000);
        let now = || clock.get();
        let owners = || (Some(41), Some(41));
        let mut events = [(9, false), (6, true)].into_iter();
        let delayed = |ms| {
            let (left, event) = events.next().unwrap();
            assert_eq!(ms, left);
            clock.set(now() + 3000);
            Some(event)
        };
        assert!(ring_ready(10_000, now, false, delayed, owners, |_| true));
        for event in [None, Some(false), Some(true)] {
            clock.set(9999);
            let timed_out = |ms| {
                assert_eq!(ms, 1);
                clock.set(10_000);
                event
            };
            let missing = || panic!("no matching subscription");
            assert!(!ring_ready(
                10_000,
                now,
                false,
                timed_out,
                missing,
                |_| panic!()
            ));
        }
        assert_eq!(ring_timeout(10_000, 10_000), None);
        assert_eq!(ring_timeout(10_000, 10_001), None);
        assert_eq!(ring_timeout(10_000, 8_999), Some(2));
    }

    #[test]
    fn privacy_override_and_call_status_cause_mapping() {
        assert_eq!(privacy_speaker(1), Some(true));
        assert_eq!(privacy_speaker(0), Some(false));
        for unknown in [2, 100, u32::MAX] {
            assert_eq!(privacy_speaker(unknown), None);
        }
        assert_eq!(call_status_cause(9), (1, 3));
        for state in [0, 1, 2, 4, 5, 8, 10, 15] {
            assert_eq!(call_status_cause(state), (0, 0));
        }
    }

    #[test]
    fn cmnet_properties() {
        assert_eq!(parameter(b"APN", b"cmnet"), Some(b'A'));
        for key in [b"Username".as_slice(), b"Password", b"PDPAddress"] {
            assert_eq!(parameter(key, b""), Some(b'V'));
            assert_eq!(parameter(key, b"value"), None);
        }
        for (key, value) in [
            (b"APN".as_slice(), b"ims".as_slice()),
            (b"APN", b"cmnet\0other"),
            (b"PDPType", b"IPV6"),
            (b"Address", b""),
        ] {
            assert_eq!(parameter(key, value), None)
        }
        assert_eq!(&address(&[255; 4]), b"255.255.255.255\0");
        assert_eq!(&address(&[10, 1, 2, 0])[..9], b"10.1.2.0\0");
    }

    #[test]
    fn replay_holds_home_across_lock_and_ends_empty() {
        let mut adapter = Adapter::NEW;
        assert_eq!(adapter.state, expected(0));
        for (index, &step) in STEPS.iter().enumerate() {
            let old = adapter.state;
            assert!(adapter.advance(step));
            let new = adapter.state;
            assert_eq!(new, expected(index + 1));
            match step {
                Step::Restart => assert_eq!(new, State::EMPTY),
                Step::Duplicate | Step::Stale => assert_eq!(new, old),
                Step::Event(Event::Network(Registration::Rejected)) => {
                    assert_eq!(new.registration().1, c"forbidden")
                }
                Step::Event(Event::Network(Registration::PowerOff)) => {
                    assert_eq!(new.registration().1, c"offline")
                }
                _ => {}
            }
            if index + 1 == HOLD {
                assert_eq!(
                    (new.sim(), new.registration().1, new.bars),
                    (c"Ok", c"home", 4)
                );
            }
        }
        assert_eq!(adapter.generation, 2);
        assert_eq!(adapter.state, State::EMPTY);
    }

    #[test]
    fn separates_sim_network_and_contextkit_dialects() {
        assert_eq!(
            [Card::Absent, Card::Pin, Card::Puk, Card::Ready].map(Card::qt_status),
            [1, 4, 5, 0]
        );
        for (card, status) in [
            (Card::Absent, c"NoSIM"),
            (Card::Pin, c"PINRequired"),
            (Card::Puk, c"PUKRequired"),
            (Card::Ready, c"Ok"),
        ] {
            let mut state = State::EMPTY;
            assert!(state.apply(Event::Card(card)));
            assert_eq!(state.sim(), status);
            if card == Card::Absent {
                assert_eq!(state.registration(), (c"NoSim", c"no-sim"));
            }
            assert_eq!(
                state.apply(Event::Network(Registration::Home)),
                card == Card::Ready
            );
        }
    }

    #[test]
    fn unregistered_cards_never_keep_a_carrier_or_bars() {
        for event in [
            Event::Network(Registration::Searching),
            Event::Network(Registration::Lost),
            Event::Card(Card::Absent),
            Event::Card(Card::Pin),
            Event::Card(Card::Puk),
        ] {
            let mut state = State::EMPTY;
            for e in [
                Event::Card(Card::Ready),
                Event::Network(Registration::Home),
                Event::Signal(5),
            ] {
                assert!(state.apply(e));
            }
            assert_eq!(state.registration(), (c"Home", c"home"));
            assert_eq!(state.service(), (c"FullService", c"full-service"));
            assert_eq!(state.operator(), c"CMCC Test");
            assert!(state.apply(event));
            assert_eq!(state.bars, 0);
            assert_eq!(state.operator(), c"");
            assert_eq!(state.service().1, c"no-coverage");
            assert!(!state.apply(Event::Signal(1)));
        }
    }

    #[test]
    fn duplicate_notifications_do_not_erase_valid_signal() {
        let mut state = State::EMPTY;
        assert!(state.apply(Event::Card(Card::Ready)));
        assert!(state.apply(Event::Network(Registration::Roaming)));
        assert_eq!(state.registration(), (c"Roaming", c"roam"));
        for i in 0..=255 {
            assert_eq!(state.apply(Event::Signal(i)), i <= 5);
        }
        assert!(state.apply(Event::Card(Card::Ready)));
        assert!(state.apply(Event::Network(Registration::Roaming)));
        assert_eq!(state.bars, 5);
        assert!(state.apply(Event::Network(Registration::Home)));
        assert_eq!(state.bars, 0);
    }

    #[test]
    fn out_of_order_delivery_and_old_owner_cannot_revive_state() {
        let mut adapter = Adapter::NEW;
        let ready = Event::Card(Card::Ready);
        let home = Event::Network(Registration::Home);
        assert!(!adapter.accept(1, 8, home));
        assert!(adapter.accept(1, 1, ready));
        assert!(adapter.accept(1, 2, home));
        assert!(adapter.accept(1, 3, Event::Signal(4)));
        assert!(!adapter.accept(1, 2, Event::Card(Card::Absent)));
        assert!(!adapter.accept(1, 3, Event::Signal(0)));
        assert_eq!(adapter.state.bars, 4);
        assert_eq!(adapter.restart(), Some(()));
        assert!(!adapter.accept(1, 100, ready));
        assert_eq!(adapter.state, State::EMPTY);
        assert!(adapter.accept(2, 1, ready));
        assert!(!adapter.accept(1, 101, home));
        assert!(adapter.accept(2, 2, Event::Network(Registration::Lost)));
        assert_eq!(adapter.state.registration(), (c"NoCoverage", c"no-service"));
        adapter.generation = u32::MAX;
        assert_eq!(adapter.restart(), None);
    }
}
