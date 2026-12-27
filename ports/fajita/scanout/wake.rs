// SPDX-License-Identifier: GPL-2.0-or-later
//! Wake a producer waiting for both a slot and a new contact. All calls
//! hold the queue mutex except final shutdown after the writer has joined.
#![forbid(unsafe_code)]

use crate::queue::Queue;

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Channel {
    pub read: i32,
    pub write: i32,
}

#[repr(u32)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
enum Phase {
    #[default]
    New,
    Idle,
    Armed,
    Sent,
    Failed,
    Closed,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct WaitTotals {
    pub polls: u32,
    pub notifications: u32,
    pub interrupted: u32,
    pub failed: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct InputWait {
    pipe: Channel,
    phase: Phase,
    totals: WaitTotals,
}

const _: () = {
    assert!(size_of::<InputWait>() == 28 && align_of::<InputWait>() == 4);
    assert!(size_of::<Channel>() == 8);
};

impl InputWait {
    pub fn arm(&mut self, q: &Queue, open: impl FnOnce() -> Channel) -> i32 {
        // A completed job is ready to retire. Never wait on it again.
        if !q.full() {
            return -1;
        }
        if self.phase == Phase::New {
            self.pipe = open();
            self.phase = if self.pipe.read >= 0 && self.pipe.write >= 0 {
                Phase::Idle
            } else {
                Phase::Failed
            };
        }
        if self.phase != Phase::Idle {
            return -1;
        }
        self.totals.polls = self.totals.polls.saturating_add(1);
        self.phase = Phase::Armed;
        self.pipe.read
    }

    pub fn notify(&mut self, send: impl FnOnce(i32) -> bool) {
        if self.phase == Phase::Armed {
            self.phase = if send(self.pipe.write) {
                Phase::Sent
            } else {
                Phase::Failed
            };
        }
    }

    pub fn finish(
        &mut self,
        input: bool,
        poll_error: bool,
        receive: impl FnOnce(i32) -> bool,
    ) -> bool {
        // A flip may finish between the input wakeup and reacquiring the
        // lock. Always drain that notification, even when input won.
        self.phase = match self.phase {
            Phase::Sent if !receive(self.pipe.read) => Phase::Failed,
            Phase::Sent => {
                self.totals.notifications = self.totals.notifications.saturating_add(1);
                Phase::Idle
            }
            Phase::Armed => Phase::Idle,
            other => other,
        };
        if poll_error {
            self.phase = Phase::Failed;
        }
        if input {
            self.totals.interrupted = self.totals.interrupted.saturating_add(1);
        }
        input
    }

    pub fn close(&mut self, mut release: impl FnMut(i32)) -> WaitTotals {
        if self.phase == Phase::Failed {
            self.totals.failed = 1;
        }
        if !matches!(self.phase, Phase::New | Phase::Closed) {
            for fd in [self.pipe.read, self.pipe.write] {
                if fd >= 0 {
                    release(fd);
                }
            }
        }
        self.phase = Phase::Closed;
        self.totals
    }
}

// Return to the ordinary condition wait within one refresh even if a
// notification fails. A scheduled observation can require an earlier wake.
pub fn timeout(deadline_us: i64) -> i32 {
    let frame = crate::timing::REFRESH_MS;
    if deadline_us < 0 {
        frame
    } else {
        (deadline_us / 1000).min(i64::from(frame)) as i32
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::vec::Vec;

    #[test]
    fn never_sleep_past_an_earlier_observation() {
        for (us, ms) in [
            (-1, 17),
            (0, 0),
            (999, 0),
            (1000, 1),
            (1999, 1),
            (2000, 2),
            (i64::MAX, 17),
        ] {
            assert_eq!(timeout(us), ms);
        }
    }

    fn full() -> Queue {
        let mut q = Queue::default();
        for _ in 0..2 {
            let index = q.reserve().unwrap();
            assert!(q.submit(index, true));
        }
        q
    }

    fn channel() -> Channel {
        Channel { read: 3, write: 5 }
    }

    #[test]
    fn input_can_win_or_race_two_completions_without_a_stale_wakeup() {
        let mut w = InputWait::default();
        let mut q = full();
        assert_eq!(w.arm(&Queue::default(), || unreachable!()), -1);
        for i in 0..128 {
            assert_eq!(
                w.arm(&q, || {
                    assert_eq!(i, 0);
                    channel()
                }),
                3
            );
            if i % 3 != 0 {
                w.notify(|fd| fd == 5);
                w.notify(|_| unreachable!());
            }
            let mut reads = 0;
            let input = i % 3 != 1;
            assert_eq!(
                w.finish(input, false, |fd| {
                    reads += 1;
                    fd == 3
                }),
                input
            );
            assert_eq!(reads, i32::from(i % 3 != 0));
            w.notify(|_| unreachable!());
        }
        let slot = q.claim().unwrap();
        assert!(q.complete(slot, true, true));
        assert_eq!(w.arm(&q, || unreachable!()), -1);
        let mut closed = Vec::new();
        let info = w.close(|fd| closed.push(fd));
        assert_eq!(
            (
                info.polls,
                info.notifications,
                info.interrupted,
                info.failed
            ),
            (128, 85, 85, 0)
        );
        w.close(|_| unreachable!());
        assert_eq!(closed, [3, 5]);
    }

    #[test]
    fn failed_notification_reverts_to_the_existing_condition_wait() {
        let q = full();
        for failure in 0..4 {
            let mut w = InputWait::default();
            if failure == 0 {
                assert_eq!(
                    w.arm(&q, || Channel {
                        read: -1,
                        write: -1
                    }),
                    -1
                );
            } else {
                assert_eq!(w.arm(&q, channel), 3);
                w.notify(|_| failure != 1);
                assert!(!w.finish(false, failure == 3, |_| failure == 3));
            }
            assert_eq!(w.phase, Phase::Failed);
            assert_eq!(w.arm(&q, || unreachable!()), -1);
            let mut closed = Vec::new();
            assert_eq!(w.close(|fd| closed.push(fd)).failed, 1);
            assert_eq!(closed.len(), if failure == 0 { 0 } else { 2 });
        }
    }
}
