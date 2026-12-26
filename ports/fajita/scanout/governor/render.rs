// SPDX-License-Identifier: GPL-2.0-or-later
//! The display reader shares a frequency domain with the X server. Request
//! headroom for a burst without changing policy, affinity or the ceiling.
#![forbid(unsafe_code)]

const HOLD_MS: i64 = 160;
const CAPACITY: u32 = 768;
const KEEP_ALL: u64 = 0x18;
const UTIL_MIN: u64 = 0x20;

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct RenderAttr {
    size: u32,
    policy: u32,
    flags: u64,
    nice: i32,
    priority: u32,
    runtime: u64,
    deadline: u64,
    period: u64,
    minimum: u32,
    maximum: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct RenderHint {
    until: i64,
    started: u32,
    stopped: u32,
    unavailable: i32,
}

impl RenderHint {
    pub fn activity(
        &mut self,
        now: i64,
        active: bool,
        get: impl FnOnce(&mut RenderAttr) -> i32,
        set: impl FnOnce(&RenderAttr) -> i32,
    ) {
        if self.unavailable != 0 {
            return;
        }
        if active {
            self.until = now.saturating_add(HOLD_MS);
        }
        self.apply(active || now < self.until, get, set);
    }

    pub fn apply(
        &mut self,
        want: bool,
        get: impl FnOnce(&mut RenderAttr) -> i32,
        set: impl FnOnce(&RenderAttr) -> i32,
    ) {
        if self.unavailable != 0 || want == (self.started != self.stopped) {
            return;
        }
        // Re-read even on release. Never overwrite an inherited minimum or
        // compete with an intervening change made by another scheduler.
        let mut attr = RenderAttr::default();
        let expected = if want { 0 } else { CAPACITY };
        if get(&mut attr) != 0
            || attr.size as usize != size_of::<RenderAttr>()
            || attr.policy != 0
            || attr.flags != 0
            || attr.minimum != expected
            || attr.maximum < CAPACITY
        {
            self.unavailable = 1;
            return;
        }
        attr.flags = KEEP_ALL | UTIL_MIN;
        attr.minimum = if want { CAPACITY } else { u32::MAX }; // Kernel default
        if set(&attr) != 0 {
            self.unavailable = 1;
        } else if want {
            self.started = self.started.wrapping_add(1);
        } else {
            self.stopped = self.stopped.wrapping_add(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn normal(attr: &mut RenderAttr) -> i32 {
        attr.size = size_of::<RenderAttr>() as u32;
        attr.maximum = CAPACITY;
        0
    }

    #[test]
    fn bursts_extend_the_deadline_without_rewriting() {
        let mut hint = RenderHint::default();
        hint.activity(10, false, |_| unreachable!(), |_| unreachable!());
        hint.activity(20, true, normal, |a| {
            assert_eq!((a.minimum, a.flags), (768, 0x38));
            0
        });
        hint.activity(100, true, |_| unreachable!(), |_| unreachable!());
        hint.activity(259, false, |_| unreachable!(), |_| unreachable!());
        hint.activity(
            260,
            false,
            |a| {
                a.minimum = CAPACITY;
                normal(a)
            },
            |a| {
                assert_eq!(a.minimum, u32::MAX);
                0
            },
        );
        assert_eq!((hint.started, hint.stopped, hint.unavailable), (1, 1, 0));
    }

    #[test]
    fn release_never_clobbers_an_external_change_or_retries_a_failed_set() {
        for minimum in [0, 512, CAPACITY] {
            let mut hint = RenderHint::default();
            hint.activity(i64::MAX - 1, true, normal, |_| 0);
            assert_eq!(hint.until, i64::MAX);
            hint.apply(
                false,
                |a| {
                    a.minimum = minimum;
                    normal(a)
                },
                |_| {
                    assert_eq!(minimum, CAPACITY);
                    -1
                },
            );
            assert_eq!((hint.started, hint.stopped, hint.unavailable), (1, 0, 1));
            hint.apply(false, |_| unreachable!(), |_| unreachable!());
            hint.activity(i64::MAX, true, |_| unreachable!(), |_| unreachable!());
        }
    }
}
