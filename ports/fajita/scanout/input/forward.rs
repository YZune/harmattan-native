// SPDX-License-Identifier: GPL-2.0-or-later
//! One display-thread contact stream for PR1.3 mtev and isolated XTest
//! probes. A failed send cancels attribution but still needs a final UP.
#![forbid(unsafe_code)]

use super::contacts::Contacts;
use super::lock::Lock;
use super::touch::{Action, DOWN, IGNORED, MOVE, Touch, UP, landscape};
use crate::governor::LaunchMetrics;
use core::ffi::c_long;

#[repr(C)]
#[derive(Default)]
pub struct ForwardState {
    pub origin: u64,
    released: i64,
    pressed: i32,
    failed: i32,
    edge: i32,
}

/// Synchronous bindings only. The same contact snapshot reaches both mtev
/// writes on a margin crossing. No callback retains a borrow past its return.
#[repr(C)]
pub struct ForwardOps {
    send: extern "C" fn(Option<&Contacts>, Action) -> i32,
    now: extern "C" fn() -> c_long,
    flush: extern "C" fn(),
    target: Option<extern "C" fn(i32, i32, &mut u64) -> i32>,
    activity: Option<extern "C" fn(i32, i32) -> i32>,
    button: Option<extern "C" fn(i32) -> i32>,
    log_down: Option<extern "C" fn(u64, i32)>,
}

struct Report<'a> {
    action: Action,
    follow_up: Option<Action>,
    contacts: Option<&'a Contacts>,
    touch: &'a mut Touch,
    guard: Option<&'a mut Lock>,
    front: u64,
    ops: &'a ForwardOps,
}

impl ForwardState {
    pub fn report(
        &mut self,
        mut input: Option<&mut Contacts>,
        touch: &mut Touch,
        enabled: bool,
        mut guard: Option<&mut Lock>,
        can_leave: bool,
        front: u64,
        metrics: Option<&mut LaunchMetrics>,
        ops: &ForwardOps,
    ) -> i32 {
        // The final report can clear ignore before returning a synthetic UP.
        let ignored = input.as_ref().is_some_and(|c| c.ignored());
        let action = match (input.as_deref_mut(), guard.as_deref_mut()) {
            (Some(c), Some(g)) => g.report(c, touch, enabled, can_leave),
            (Some(c), None) => c.single(touch, enabled, false),
            (None, Some(g)) => g.cancel(touch),
            (None, None) => touch.cancel(),
        };
        let mut report = Report {
            action,
            follow_up: touch.follow_up(action),
            contacts: input.as_deref(),
            touch,
            guard,
            front,
            ops,
        };
        let errors = self.forward(&mut report);
        if let Some(m) = metrics {
            if self.failed != 0 || report.touch.state == IGNORED || (action.kind == UP && ignored) {
                m.touch_cancel();
            } else if self.pressed != 0 {
                // NONE keeps the previous position. An edge DOWN also reports
                // the real point so a drag cannot be attributed as a tap.
                let position = matches!(action.kind, DOWN | MOVE);
                m.touch_pos((ops.now)(), true, position, action.x, action.y);
                if let Some(next) = report.follow_up {
                    m.touch_pos((ops.now)(), true, true, next.x, next.y);
                }
            } else {
                m.touch_pos((ops.now)(), false, false, 0, 0);
            }
        }
        if action.kind == UP {
            self.failed = 0;
        }
        errors
    }

    fn forward(&mut self, r: &mut Report<'_>) -> i32 {
        let a = r.action;
        let ops = r.ops;
        if !matches!(a.kind, DOWN | MOVE | UP) {
            return 0;
        }
        let mut errors = 0;
        if let Some(g) = r.guard.as_deref_mut() {
            if g.in_standby() && self.pressed == 0 {
                return i32::from(
                    g.taps.contact(a, r.touch, (ops.now)())
                        && ops.activity.is_some_and(|activity| activity(1, 0) == 0),
                );
            }
            if a.kind == DOWN {
                let (x, y) = landscape(a.x, a.y);
                let mut child = 0;
                let hit = ops.target.map_or(-1, |lookup| lookup(x, y, &mut child));
                if hit < 0 {
                    return 0;
                }
                self.origin = 0;
                self.released = 0;
                if !g.press(r.touch, child, hit != 0) {
                    return 0;
                }
                self.edge = i32::from(hit != 0);
                if hit != 0 {
                    self.origin = g.swipe_origin(r.front);
                }
            } else if self.pressed == 0 {
                return 0;
            }
            // MCE observes activity independently of mtev delivery.
            if matches!(a.kind, DOWN | UP)
                && ops
                    .activity
                    .is_some_and(|activity| activity(0, i32::from(a.kind == DOWN)) == 0)
            {
                errors += 1;
            }
        }
        if a.kind == DOWN {
            self.pressed = 1;
            self.failed = 0;
        }
        // XTest must still attempt its button event after a motion error.
        // mtev must still attempt the actual point after a clipped DOWN.
        let sent = (ops.send)(r.contacts, a) != 0;
        let button_failed = matches!(a.kind, DOWN | UP)
            && ops
                .button
                .is_some_and(|button| button(i32::from(a.kind == DOWN)) == 0);
        if !sent || button_failed {
            self.failed = 1;
            errors += i32::from(r.guard.is_some());
        }
        if let Some(next) = r.follow_up
            && (ops.send)(r.contacts, next) == 0
        {
            self.failed = 1;
            errors += 1;
        }
        if a.kind == UP {
            if self.edge != 0 && self.origin != 0 {
                self.released = (ops.now)();
                if let Some(log) = ops.log_down
                    && r.guard.as_ref().is_some_and(|g| !g.locking())
                    && let Some(dy) = r.touch.down_delta(a)
                {
                    log(self.origin, dy);
                }
            }
            self.edge = 0;
            self.pressed = 0;
        }
        (ops.flush)();
        errors
    }

    // A returned lock surface after button-up is observable independently
    // of Nokia Swipe's distance and velocity thresholds.
    pub fn restored(&mut self, guard: &Lock, now: i64) -> bool {
        if self.released != 0
            && self.edge == 0
            && guard.returned_to(self.origin)
            && now.saturating_sub(self.released) >= 400
        {
            self.origin = 0;
            self.released = 0;
            return true;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::input::touch::TOP;
    use std::cell::RefCell;

    #[derive(Default)]
    struct Output {
        sent: Vec<Action>,
        buttons: Vec<i32>,
        flushes: usize,
        fail_send: usize,
        fail_button: usize,
        hit: i32,
        now: i64,
    }

    thread_local! {
        static OUTPUT: RefCell<Output> = RefCell::default();
    }

    extern "C" fn send(_: Option<&Contacts>, a: Action) -> i32 {
        OUTPUT.with_borrow_mut(|o| {
            o.sent.push(a);
            i32::from(o.sent.len() != o.fail_send)
        })
    }

    extern "C" fn button(down: i32) -> i32 {
        OUTPUT.with_borrow_mut(|o| {
            o.buttons.push(down);
            i32::from(o.buttons.len() != o.fail_button)
        })
    }

    extern "C" fn target(_: i32, _: i32, child: &mut u64) -> i32 {
        *child = 42;
        OUTPUT.with_borrow(|o| o.hit)
    }

    extern "C" fn now() -> c_long {
        OUTPUT.with_borrow(|o| o.now)
    }

    extern "C" fn flush() {
        OUTPUT.with_borrow_mut(|o| o.flushes += 1);
    }

    fn ops(desktop: bool) -> ForwardOps {
        ForwardOps {
            send,
            now,
            flush,
            target: desktop.then_some(target),
            button: (!desktop).then_some(button),
            activity: None,
            log_down: None,
        }
    }

    #[test]
    fn clipped_down_and_move_failures_are_sticky_until_a_single_release() {
        for fail_send in 0..=4 {
            OUTPUT.set(Output {
                hit: 1,
                fail_send,
                now: 100,
                ..Output::default()
            });
            let mut state = ForwardState::default();
            let mut guard = Lock::default();
            let mut touch = Touch::default();
            let mut c = Contacts::new(1, 0).unwrap();
            let mut m = LaunchMetrics::default();
            let mut errors = 0;
            for (id, y) in [
                (1, 0),
                (1, TOP + 120),
                (1, TOP + 120),
                (1, TOP + 125),
                (-1, TOP + 125),
                (-1, 0),
            ] {
                c.tracking_id(id);
                c.slot[0].x = 123;
                c.slot[0].y = y;
                errors += state.report(
                    Some(&mut c),
                    &mut touch,
                    true,
                    Some(&mut guard),
                    true,
                    91,
                    Some(&mut m),
                    &ops(true),
                );
            }
            OUTPUT.with_borrow(|o| {
                let sent: Vec<_> = o.sent.iter().map(|a| (a.kind, a.y)).collect();
                assert_eq!(
                    sent,
                    [
                        (DOWN, TOP),
                        (MOVE, TOP + 120),
                        (MOVE, TOP + 125),
                        (UP, TOP + 125)
                    ]
                );
                assert_eq!(o.flushes, 3);
            });
            assert_eq!(
                (state.origin, state.released, state.pressed, state.failed),
                (91, 100, 0, 0)
            );
            assert_eq!(errors, i32::from(fail_send != 0));
            assert_eq!(
                (m.has_release, m.resp_pending),
                if fail_send == 0 { (1, 1) } else { (0, 0) }
            );
            if fail_send == 0 {
                assert_eq!(m.release_consumed, 1);
            }
            // A clean press after an error is a fresh stroke.
            OUTPUT.set(Output {
                now: 200,
                ..Output::default()
            });
            c.slot[0].y = TOP + 300;
            for id in [2, -1] {
                c.tracking_id(id);
                state.report(
                    Some(&mut c),
                    &mut touch,
                    true,
                    Some(&mut guard),
                    true,
                    91,
                    Some(&mut m),
                    &ops(true),
                );
            }
            assert_eq!(
                (m.last_release_ms, m.release_consumed, m.resp_pending),
                (200, 0, 1)
            );
        }
    }

    #[test]
    fn probe_buttons_survive_motion_errors_and_any_failed_send_cancels_stats() {
        for (fail_send, fail_button) in [(0, 0), (1, 0), (2, 0), (3, 0), (0, 1), (0, 2)] {
            OUTPUT.set(Output {
                fail_send,
                fail_button,
                ..Output::default()
            });
            let mut state = ForwardState::default();
            let mut touch = Touch::default();
            let mut c = Contacts::new(1, 0).unwrap();
            let mut m = LaunchMetrics::default();
            for (id, x) in [(1, 500), (1, 502), (1, 502), (-1, 502)] {
                c.tracking_id(id);
                c.slot[0].x = x;
                c.slot[0].y = TOP;
                assert_eq!(
                    state.report(
                        Some(&mut c),
                        &mut touch,
                        true,
                        None,
                        false,
                        0,
                        Some(&mut m),
                        &ops(false)
                    ),
                    0
                );
            }
            OUTPUT.with_borrow(|o| {
                assert_eq!(o.buttons, [1, 0]);
                assert_eq!((o.sent.len(), o.flushes), (3, 3));
            });
            let ok = i32::from(fail_send == 0 && fail_button == 0);
            assert_eq!((m.touching, m.has_release, m.resp_pending), (0, ok, ok));
        }
    }

    #[test]
    fn rejected_down_and_explicit_cancel_cannot_create_a_release() {
        for hit in [-1, 0, 1] {
            OUTPUT.set(Output {
                hit,
                ..Output::default()
            });
            let mut state = ForwardState::default();
            let mut guard = Lock::default();
            let mut touch = Touch::default();
            let mut c = Contacts::new(1, 0).unwrap();
            let mut m = LaunchMetrics::default();
            c.tracking_id(1);
            for y in [0, TOP + 2, TOP + 3] {
                c.slot[0].x = 123;
                c.slot[0].y = y;
                state.report(
                    Some(&mut c),
                    &mut touch,
                    true,
                    Some(&mut guard),
                    true,
                    91,
                    Some(&mut m),
                    &ops(true),
                );
            }
            for _ in 0..2 {
                state.report(
                    None,
                    &mut touch,
                    false,
                    Some(&mut guard),
                    true,
                    91,
                    Some(&mut m),
                    &ops(true),
                );
            }
            assert_eq!((m.touching, m.has_release, m.resp_pending), (0, 0, 0));
            OUTPUT.with_borrow(|o| {
                let sent: Vec<_> = o.sent.iter().map(|a| a.kind).collect();
                if hit == 1 {
                    assert_eq!(sent, [DOWN, MOVE, MOVE, UP]);
                } else {
                    assert!(sent.is_empty());
                }
            });
        }
    }
}
