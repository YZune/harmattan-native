// SPDX-License-Identifier: GPL-2.0-or-later
//! Observe MCE notifications and the sysuid window on the display thread.
//! Neither a disappearing window nor a swipe alone unlocks the desktop.
#![forbid(unsafe_code)]

use super::contacts::Contacts;
use super::standby::Taps;
use super::touch::{Action, IGNORED, Touch};

// Private service bytes from screen.h. C handles controls and delay values.
const SCREEN_ON: u8 = 2;
const SCREEN_OFF: u8 = 3;
const SCREEN_READY: u8 = 4;
const SCREEN_DIMMED: u8 = 5;
const SCREEN_AWAKE: u8 = 6;
const SCREEN_LOW: u8 = 8;
const SCREEN_BRIGHT: u8 = 9;

// Once the final display report is complete, the peer can still be
// dispatching MCE messages or waiting for the board settings socket.
// Accept only recurring notifications. Nothing here changes lock state.
pub fn drain(
    mut now: impl FnMut() -> i64,
    mut read: impl FnMut(i32) -> i32,
    delay: impl Fn(i32) -> bool,
) -> bool {
    let mut previous = now();
    let Some(deadline) = previous.checked_add(500) else {
        return false;
    };
    loop {
        let event = read((deadline - previous) as i32);
        let stamp = now();
        if stamp < previous || stamp >= deadline {
            return false;
        }
        previous = stamp;
        match u8::try_from(event) {
            Ok(0) => return true,
            Ok(
                SCREEN_ON | SCREEN_OFF | SCREEN_DIMMED | SCREEN_AWAKE | SCREEN_LOW | SCREEN_BRIGHT,
            ) => (),
            Ok(_) if delay(event) => (),
            _ => return false,
        }
    }
}

const UNLOCKED: u32 = 0;
const OPENING: u32 = 1;
const LOCKED: u32 = 2;
const CLOSING: u32 = 3;

#[derive(Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Update {
    Wait,
    Visible,
    Standby,
    Desktop,
    UnmappedTimeout,
    SurfaceTimeout,
    StandbyTimeout,
}

#[cfg_attr(test, derive(Default))]
#[repr(C)]
pub struct Lock {
    window: u64,
    changed: i64,
    unmapped: i64,
    pub taps: Taps,
    phase: u32,
    service: i32,
    delay: i32,
    first: i32,
    dim: i32,
    standby: i32,
    switching: i32,
    opens: u32,
    closes: u32,
    callback: i32,
}

impl Lock {
    pub fn cancel(&mut self, touch: &mut Touch) -> Action {
        self.taps = Taps::default();
        touch.cancel()
    }

    pub fn locking(&self) -> bool {
        self.phase != UNLOCKED
    }

    pub fn in_standby(&self) -> bool {
        self.standby != 0
    }

    pub fn swipe_origin(&self, front: u64) -> u64 {
        if self.locking() { self.window } else { front }
    }

    pub fn returned_to(&self, origin: u64) -> bool {
        self.callback == 0 && self.ready() && origin == self.window
    }

    pub fn ready(&self) -> bool {
        self.phase == LOCKED && self.window != 0 && self.switching == 0
    }

    // Process events in socket order. Reconcile with the X11 snapshot
    // only once per tick so that a superseded request cannot take effect.
    pub fn notify(&mut self, event: u8, now: i64, wake: &mut i32) {
        match event {
            SCREEN_READY => self.service = 1,
            SCREEN_LOW | SCREEN_BRIGHT => {
                self.dim = i32::from(event == SCREEN_LOW);
                *wake = i32::from(event == SCREEN_BRIGHT);
            }
            SCREEN_ON | SCREEN_OFF => {
                self.phase = if event == SCREEN_ON { OPENING } else { CLOSING };
                self.callback = 0;
                self.switching = 0;
                self.changed = now;
                self.taps = Taps::default();
            }
            SCREEN_DIMMED | SCREEN_AWAKE => {
                self.switching = event.into();
                self.changed = now;
            }
            _ => {}
        }
    }

    pub fn poll(&mut self, now: i64, desktop_ready: bool, wake: &mut i32) -> Update {
        if self.phase == LOCKED && self.window == 0 {
            if self.unmapped == 0 {
                self.unmapped = now;
            }
            return if now.saturating_sub(self.unmapped) > 1500 {
                Update::UnmappedTimeout
            } else {
                Update::Wait
            };
        }
        self.unmapped = 0;
        if matches!(self.phase, OPENING | CLOSING) {
            let opening = self.phase == OPENING;
            if opening == (self.window != 0) {
                if opening {
                    self.phase = LOCKED;
                    self.opens = self.opens.wrapping_add(1);
                } else {
                    self.phase = UNLOCKED;
                    self.closes = self.closes.wrapping_add(1);
                }
                self.standby = 0;
                *wake = 1;
                return Update::Visible;
            }
            if now.saturating_sub(self.changed) > 4000 {
                return Update::SurfaceTimeout;
            }
        } else if self.switching != 0 {
            if self.window != 0 {
                self.standby = i32::from(self.switching == i32::from(SCREEN_DIMMED));
                self.switching = 0;
                *wake = i32::from(self.standby == 0);
                return Update::Standby;
            }
            if now.saturating_sub(self.changed) > 4000 {
                return Update::StandbyTimeout;
            }
        } else if self.first != 0 && desktop_ready && self.service != 0 {
            // Only the successful send in C consumes this notification.
            return Update::Desktop;
        }
        Update::Wait
    }

    pub fn report(
        &mut self,
        c: &mut Contacts,
        t: &mut Touch,
        enabled: bool,
        can_leave: bool,
    ) -> Action {
        let locking = self.locking();
        let enabled = enabled && (!locking || self.ready());
        let edges = locking || can_leave;
        // A gesture already sent to mtev still needs its final release.
        if self.in_standby() && c.live == 0 {
            if c.breaks_tap() {
                self.taps = Taps::default();
            }
            c.single(t, enabled, edges)
        } else {
            c.panel(t, enabled, edges)
        }
    }

    // Called only after XTranslateCoordinates. A letterbox contact can
    // start exclusively on an original Nokia Swipe InputOnly window.
    pub fn press(&mut self, t: &mut Touch, child: u64, edge: bool) -> bool {
        if (!edge && !t.started_in_view())
            || (self.locking() && (!self.ready() || (!edge && child != self.window)))
        {
            t.state = IGNORED;
            return false;
        }
        if edge {
            self.taps = Taps::default();
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::input::touch::{DOWN, IDLE, NONE, TOP, UP};

    #[test]
    fn replay_finish_requires_eof_inside_one_deadline() {
        let mut time = [100, 140, 220, 223].into_iter();
        let mut packets = [(500, 8), (460, 30), (380, 0)].into_iter();
        assert!(drain(
            || time.next().unwrap(),
            |left| {
                let (expected, event) = packets.next().unwrap();
                assert_eq!(left, expected);
                event
            },
            |delay| delay == 30,
        ));
        for event in [-1, 1, 4, 7, 10, 256] {
            assert!(!drain(|| 10, |_| event, |_| false));
        }
        for stamps in [[100, 99], [100, 600]] {
            let mut stamps = stamps.into_iter();
            assert!(!drain(|| stamps.next().unwrap(), |_| 0, |_| false));
        }
        let mut stamps = [100, 550, 601].into_iter();
        assert!(!drain(|| stamps.next().unwrap(), |_| 9, |_| false));
    }

    #[test]
    fn request_and_surface_must_agree_before_clients_get_input() {
        let mut g = Lock::default();
        let mut wake = 0;
        g.notify(SCREEN_ON, 1000, &mut wake);
        assert_eq!(g.poll(5000, true, &mut wake), Update::Wait);
        assert_eq!(g.poll(5001, true, &mut wake), Update::SurfaceTimeout);
        assert!(!g.ready());
        g.window = 41;
        assert_eq!(g.poll(5010, true, &mut wake), Update::Visible);
        assert!(g.ready());
        g.window = 0;
        assert_eq!(g.poll(5100, true, &mut wake), Update::Wait);
        assert!(!g.ready());
        assert_eq!(g.poll(6600, true, &mut wake), Update::Wait);
        assert_eq!(g.poll(6601, true, &mut wake), Update::UnmappedTimeout);
        assert_eq!(g.phase, LOCKED);
        g.window = 43;
        assert_eq!(g.poll(6700, true, &mut wake), Update::Wait);
        assert_eq!(g.unmapped, 0);
        g.notify(SCREEN_OFF, 6800, &mut wake);
        assert!(!g.ready());
        assert_eq!(g.poll(10800, true, &mut wake), Update::Wait);
        assert_eq!(g.poll(10801, true, &mut wake), Update::SurfaceTimeout);
        assert_eq!(g.phase, CLOSING);
        g.window = 0;
        assert_eq!(g.poll(10802, true, &mut wake), Update::Visible);
        assert_eq!((g.phase, g.opens, g.closes), (UNLOCKED, 1, 1));
    }

    #[test]
    fn standby_waits_for_the_visible_lock_and_may_be_superseded() {
        let mut g = Lock::default();
        let mut wake = 0;
        g.notify(SCREEN_DIMMED, 1000, &mut wake);
        assert_eq!(g.poll(5000, true, &mut wake), Update::Wait);
        assert_eq!(g.poll(5001, true, &mut wake), Update::StandbyTimeout);
        g.notify(SCREEN_ON, 5200, &mut wake);
        assert_eq!(g.switching, 0);
        g.notify(SCREEN_DIMMED, 5300, &mut wake);
        g.window = 17;
        assert_eq!(g.poll(5300, true, &mut wake), Update::Visible);
        assert_eq!((wake, g.standby), (1, 0));
        assert!(!g.ready());
        assert_eq!(g.poll(5301, true, &mut wake), Update::Standby);
        assert_eq!((wake, g.standby), (0, 1));
        assert!(g.ready());
        g.notify(SCREEN_DIMMED, 5400, &mut wake);
        g.notify(SCREEN_AWAKE, 5400, &mut wake);
        assert_eq!(g.poll(5400, true, &mut wake), Update::Standby);
        assert_eq!((wake, g.standby), (1, 0));
    }

    #[test]
    fn only_an_original_edge_window_can_receive_a_margin_press() {
        let mut g = Lock {
            phase: LOCKED,
            window: 41,
            ..Lock::default()
        };
        for (start, target, edge, allowed) in [
            (TOP, 41, false, true),
            (TOP, 42, false, false),
            (TOP - 1, 41, false, false),
            (TOP - 1, 42, true, true),
        ] {
            let mut t = Touch::default();
            t.track(10, start, true);
            t.track(10, TOP + 2, true);
            assert_eq!(g.press(&mut t, target, edge), allowed);
            assert_eq!(t.state == IGNORED, !allowed);
        }
        g.switching = SCREEN_AWAKE.into();
        assert!(!g.press(&mut Touch::default(), 42, true));
    }

    #[test]
    fn entering_standby_still_releases_the_active_mtev_contacts() {
        let mut g = Lock {
            phase: LOCKED,
            window: 42,
            ..Lock::default()
        };
        let mut t = Touch::default();
        let mut c = Contacts::new(2, 0).unwrap();
        for i in 0..2 {
            assert!(c.select(i));
            c.tracking_id(5 + i);
            c.slot[i as usize].x = 500 + i;
            c.slot[i as usize].y = TOP;
        }
        assert_eq!(g.report(&mut c, &mut t, true, false).kind, DOWN);
        assert_eq!(c.live, 2);
        g.standby = 1;
        for i in 0..2 {
            assert!(c.select(i));
            c.tracking_id(-1);
        }
        assert_eq!(g.report(&mut c, &mut t, true, false).kind, UP);
        assert_eq!((c.live, t.state), (0, IDLE));
        assert_eq!(g.report(&mut c, &mut t, true, false).kind, NONE);
    }
}
