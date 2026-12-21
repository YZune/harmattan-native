// SPDX-License-Identifier: GPL-2.0-or-later
//! Monotonic scanout deadlines and ordered retirement of completed writes.
#![forbid(unsafe_code)]

const HZ: i64 = 60;
const TICK: i64 = 1000; // one refresh in sixtieths of a millisecond

// Keep the fractional phase between polls. The caller supplies lead times
// in ms. A zero single-page lead disables the early poll.
pub fn deadline(
    phase: &mut i64,
    now: i64,
    last_us: i64,
    pending: u32,
    full_lead: i32,
    single_lead: i32,
) -> i64 {
    if *phase == 0 || now * HZ > *phase + 4 * HZ {
        *phase = now * HZ;
    }
    *phase += TICK;
    if last_us > 0 {
        // The read supplies the second flip following the last completion.
        let target = last_us * HZ / 1000 + 2 * TICK;
        if pending == 2 {
            let delay = target - i64::from(full_lead) * HZ - *phase;
            *phase += delay.clamp(0, 4 * HZ);
        } else if pending == 1 && single_lead > 0 && (0..16667).contains(&(now * 1000 - last_us)) {
            // Advance by at most 2 ms, without pulling a poll inside 15 ms.
            let advance = *phase - (target - i64::from(single_lead) * HZ);
            let available = *phase - (now + 15) * HZ;
            *phase -= advance.min(available).clamp(0, 2 * HZ);
        }
    }
    (*phase + HZ - 1) / HZ
}

#[derive(Default)]
#[repr(C)]
pub struct Times {
    started: i64,
    scaling: i64,
    submitted: i64,
    waited: i64,
    writing: i64,
    finished: i64,
}

#[derive(Default)]
#[repr(C)]
pub struct Totals {
    source_us: i64,
    scale_us: i64,
    write_us: i64,
    check_us: i64,
    wait_us: i64,
    block_us: i64,
    written: i64,
    checks: i32,
    age_us: i64,
    live: u32,
    overlap: u32,
    max_age: i64,
}

const _: () = {
    assert!(size_of::<Times>() == 48 && align_of::<Times>() == 8);
    assert!(size_of::<Totals>() == 88 && align_of::<Totals>() == 8);
};

impl Totals {
    // The producer retires in order. A readback or CPU repaint establishes
    // a new completion time but contributes no live sample. CPU scaling is
    // charged separately at the call site, even if its write fails.
    pub fn record(
        &mut self,
        last: &mut i64,
        t: &Times,
        bytes: i64,
        checked: bool,
        gpu: bool,
    ) -> i64 {
        if gpu {
            self.wait_us += t.waited;
            self.scale_us += t.submitted - t.scaling + t.waited;
        }
        let mut age = 0;
        if t.started != 0 && !checked {
            age = t.finished - t.started;
            self.age_us += age;
            self.live += 1;
            self.overlap += u32::from(t.started < *last);
            self.max_age = self.max_age.max(age);
        }
        *last = t.finished;
        self.write_us += t.finished - t.writing;
        self.written += bytes;
        age
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_fractional_ticks_and_resets_only_after_four_ms() {
        let mut phase = 0;
        let mut now = 4000;
        for _ in 0..60 {
            now = deadline(&mut phase, now, 0, 0, 8, 0);
        }
        assert_eq!((now, phase), (5000, 5000 * HZ));
        assert_eq!(deadline(&mut phase, 5004, 0, 0, 8, 0), 5017);
        assert_eq!(deadline(&mut phase, 5021, 0, 0, 8, 0), 5038);
        assert_eq!(phase, 5021 * HZ + TICK);
    }

    #[test]
    fn single_pending_page_requires_a_recent_completion_and_a_lead() {
        for (gap, lead, due) in [
            (16666, 16, 5015),
            (16667, 16, 5017),
            (-1, 16, 5017),
            (8000, 0, 5017),
        ] {
            let mut phase = 0;
            assert_eq!(deadline(&mut phase, 5000, 5000000 - gap, 1, 4, lead), due);
        }
    }

    #[test]
    fn checked_and_cpu_frames_update_completion_but_do_not_skew_live_age() {
        let mut totals = Totals::default();
        let mut last = 0;
        let mut t = Times {
            started: 1,
            scaling: 2,
            submitted: 4,
            waited: 3,
            writing: 9,
            finished: 16,
        };
        assert_eq!(totals.record(&mut last, &t, 100, true, true), 0);
        assert_eq!((totals.live, totals.age_us, last), (0, 0, 16));
        t.started = 15;
        t.scaling = 16;
        t.submitted = 18;
        t.writing = 21;
        t.finished = 27;
        assert_eq!(totals.record(&mut last, &t, 20, false, true), 12);
        let cpu = Times {
            writing: 32,
            finished: 43,
            ..Times::default()
        };
        assert_eq!(totals.record(&mut last, &cpu, 100, false, false), 0);
        assert_eq!((last, totals.age_us, totals.max_age), (43, 12, 12));
        assert_eq!((totals.live, totals.overlap, totals.written), (1, 1, 220));
        assert_eq!(
            (totals.wait_us, totals.scale_us, totals.write_us),
            (6, 10, 24)
        );
    }
}
