// SPDX-License-Identifier: GPL-2.0-or-later
//! Only the isolated PR1.3 replay can answer the original flight-mode dialog.
//! Match glyph contours and both complete button interiors at 1x.
//! Leave the animated backdrop and the charging banner out of the comparison.
use crate::geometry::{HEIGHT, WIDTH};

type Frame = [[[u8; 4]; WIDTH as usize]; HEIGHT as usize];

// Retail group-desktop, start-desktop, base-boot-done, group-ext-apps
// and init-done append the two /proc/uptime columns and an event name.
// INIT_DONE is appended *after* initctl emit. Ignore unrelated log lines.
fn uptime_ms(value: &str) -> Option<i64> {
    let (seconds, fraction) = value.split_once('.')?;
    if fraction.len() != 2
        || !seconds
            .bytes()
            .chain(fraction.bytes())
            .all(|b| b.is_ascii_digit())
    {
        return None;
    }
    seconds
        .parse::<i64>()
        .ok()?
        .checked_mul(1000)?
        .checked_add(fraction.parse::<i64>().ok()? * 10)
}

fn init_ms(log: &[u8], now: i64) -> Option<i64> {
    // Minimum sleeps in the retail first-boot jobs, in milliseconds.
    let events = [
        ("XSESSION_DEFAULT_STARTING", 0),
        ("DESKTOP_READY", 5000),
        ("GROUP_DESKTOP_DONE", 7000),
        ("DESKTOP_VISIBLE", 0),
        ("BASE_BOOT_DONE", 0),
        ("EXT_APPS_STARTED", 3000),
        ("INIT_DONE", 0),
    ];
    if !log.ends_with(b"\n") || log.contains(&0) {
        return None;
    }
    let mut next = 0;
    let mut previous = 0;
    for line in core::str::from_utf8(log).ok()?.lines() {
        let Some((index, (_, delay))) = events
            .iter()
            .enumerate()
            .find(|(_, (name, _))| line.split_ascii_whitespace().any(|token| token == *name))
        else {
            continue;
        };
        let mut fields = line.split(' ');
        let stamp = uptime_ms(fields.next()?)?;
        uptime_ms(fields.next()?)?;
        if index != next
            || fields.next()? != events[index].0
            || fields.next().is_some()
            || stamp <= 0
            || stamp > now
            || stamp - previous < *delay
        {
            return None;
        }
        previous = stamp;
        next += 1;
    }
    (next == events.len()).then_some(previous)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_init_ms(log: &[u8; 16384], len: usize, now: i64) -> i64 {
    log.get(..len)
        .and_then(|bytes| init_ms(bytes, now))
        .unwrap_or(0)
}

fn ink(word: u32) -> u32 {
    // Antialiased Chinese edges differed by one shade between captures.
    // Require the same bright glyphs at every position, across all RGB channels.
    if word & 0x808080 == 0x808080 {
        0xffffff
    } else {
        0
    }
}

fn region(frame: &Frame, x: usize, y: usize, w: usize, h: usize, map: fn(u32) -> u32) -> u32 {
    frame[y..y + h]
        .iter()
        .flat_map(|row| &row[x..x + w])
        .fold(2166136261, |hash, pixel| {
            (hash ^ map(u32::from_le_bytes(*pixel) & 0xffffff)).wrapping_mul(16777619)
        })
}

// The retail desktop files of the three optional games can add one row
// below Guide. Inspect the already displayed frame at the two possible
// bottom clamps. Never tap a neighbouring app if Home is still scrolling.
fn launcher_row(frame: &Frame, x: i32, y: i32, pitch: i32, icon: u32) -> i32 {
    if !(40..=WIDTH - 40).contains(&x)
        || !(76..=HEIGHT - 40).contains(&y)
        || !(1..=HEIGHT - 40 - y).contains(&pitch)
    {
        return 0;
    }
    let matches = |centre: i32| {
        region(
            frame,
            (x - 40) as usize,
            (centre - 40) as usize,
            80,
            80,
            core::convert::identity,
        ) == icon
    };
    match (matches(y), matches(y + pitch)) {
        (true, false) => y,
        (false, true) => y + pitch,
        _ => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_launcher_y(
    frame: &Frame,
    x: i32,
    y: i32,
    pitch: i32,
    guide: bool,
) -> i32 {
    // FNV over the original 80x80 Blanco icons composited on black.
    let icon = if guide { 0xcde4_4e17 } else { 0x8388_8aa1 };
    launcher_row(frame, x, y, pitch, icon)
}

// An idle panel poll can make a scripted press late. Measure its hold
// from the actual FIFO write. Never move the next press or image deadline.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_ringer_release(sent_us: i64, press_ms: i32, release_ms: i32) -> i64 {
    let hold_ms = (i64::from(release_ms) - i64::from(press_ms)).max(0);
    sent_us.saturating_add(hold_ms * 1000)
}

// Cap only the sleep before the next poll. An overdue release is always
// ready, even if the bridge could not service it at the intended time.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_ringer_wait(release_us: i64, now_us: i64, budget_ms: i64) -> i64 {
    let left = release_us.saturating_sub(now_us).max(0);
    budget_ms.min(left / 1000 + i64::from(left % 1000 != 0))
}

fn matches(title: u32, buttons: u32) -> bool {
    title == 0x158d_aa07 && buttons == 0x0933_f801
}

#[derive(Default)]
#[repr(C)]
pub struct Startup {
    next: i64,
    owner: u64,
    answered_at: i64,
}

impl Startup {
    // Positive PID requests one No tap, -1 fails closed, -2 releases the
    // ordinary Home replay only after the genuine SIM error banner appears.
    fn poll(
        &mut self,
        ms: i64,
        mut dialog: impl FnMut() -> u64,
        banner: impl FnOnce() -> bool,
    ) -> i64 {
        let answered = self.answered_at > 0;
        if (!answered && ms >= 4500) || (answered && ms - self.answered_at >= 6000) {
            return -1;
        }
        if ms < self.next {
            return 0;
        }
        self.next = ms + 80;
        if answered {
            return if banner() { -2 } else { 0 };
        }
        let pid = dialog();
        if (2..=i32::MAX as u64).contains(&pid) && pid == self.owner {
            self.answered_at = ms;
            return pid as i64;
        }
        self.owner = pid;
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn offline_step(
    startup: &mut Startup,
    ms: i64,
    frame: &Frame,
    owner: extern "C" fn() -> u64,
) -> i64 {
    startup.poll(
        ms,
        || {
            if matches(
                region(frame, 20, 312, 440, 84, ink),
                region(frame, 85, 444, 310, 105, core::convert::identity),
            ) {
                owner()
            } else {
                0
            }
        },
        || region(frame, 20, 47, 135, 56, ink) == 0xd998_01db,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ringer_holds_the_scripted_interval_from_a_late_press() {
        let sent = 116_909_785;
        let due = scanout_ringer_release(sent, 19000, 19100);
        assert_eq!(due, sent + 100_000);
        // The original absolute schedule attempted release after 45.7 ms.
        let early = sent + 45_705;
        assert_eq!(scanout_ringer_wait(due, early, 70), 55);
        assert_eq!(scanout_ringer_wait(due, early, 12), 12);
        assert_eq!(scanout_ringer_wait(due, due - 1, 1), 1);
        assert_eq!(scanout_ringer_wait(due, due, 1), 0);
        assert_eq!(scanout_ringer_wait(due, due + 300_000, 1), 0);
        let later = scanout_ringer_release(sent + 1_100_000, 20100, 20200);
        assert_eq!(later, sent + 1_200_000);
        assert_eq!(scanout_ringer_wait(later, later + 1, 70), 0);
    }

    #[test]
    fn launcher_needs_one_complete_visible_icon() {
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        assert_eq!(scanout_launcher_y(frame, 183, 480, 148, true), 0);
        assert_eq!(scanout_launcher_y(frame, 69, 332, 148, false), 0);
        frame[440][143] = [1; 4];
        frame[519][222] = [2; 4];
        let icon = region(frame, 143, 440, 80, 80, core::convert::identity);
        assert_eq!(launcher_row(frame, 183, 480, 148, icon), 480);
        frame[588][143] = [1; 4];
        assert_eq!(launcher_row(frame, 183, 480, 148, icon), 480);
        frame[667][222] = [2; 4];
        assert_eq!(launcher_row(frame, 183, 480, 148, icon), 0);
        frame[519][222] = [3; 4];
        assert_eq!(launcher_row(frame, 183, 480, 148, icon), 628);
        for (x, y, pitch) in [(39, 480, 148), (183, 75, 148), (183, 480, i32::MAX)] {
            assert_eq!(launcher_row(frame, x, y, pitch, icon), 0);
        }
    }

    #[test]
    fn init_requires_the_ordered_first_boot_log_and_retail_sleeps() {
        let log = "4.00 2.00 XSESSION_DEFAULT_STARTING\n9.00 2.00 DESKTOP_READY\n\
                   16.00 2.00 GROUP_DESKTOP_DONE\n17.10 2.00 DESKTOP_VISIBLE\n\
                   17.11 2.00 BASE_BOOT_DONE\n20.11 2.00 EXT_APPS_STARTED\n\
                   20.12 2.00 INIT_DONE\n-----\n";
        assert_eq!(init_ms(log.as_bytes(), 20120), Some(20120));
        assert_eq!(init_ms(log.as_bytes(), 20119), None);
        for (from, to) in [
            ("9.00", "8.99"),
            ("16.00", "15.99"),
            ("20.11", "20.10"),
            ("20.12", "20.1"),
            ("20.12", "92233720368547759.99"),
            ("20.12", "19.99"),
            ("2.00 INIT_DONE", "bad INIT_DONE"),
            ("DESKTOP_VISIBLE", "unrelated"),
            ("-----", "20.12 2.00 INIT_DONE"),
            ("INIT_DONE", "INIT_DONE extra"),
            ("INIT_DONE\n-----\n", "INIT_DONE"),
        ] {
            assert_eq!(init_ms(log.replace(from, to).as_bytes(), 20120), None);
        }
    }

    #[test]
    fn single_response_needs_two_stable_samples_and_real_banner() {
        let mut s = Startup::default();
        for (ms, pid) in [
            (0, 1),
            (80, 1),
            (160, 4),
            (240, 0),
            (320, 4),
            (400, 5),
            (470, 5),
        ] {
            assert_eq!(s.poll(ms, || pid, || panic!()), 0);
        }
        assert_eq!(s.poll(480, || 5, || panic!()), 5);
        assert_eq!(s.poll(600, || panic!(), || false), 0);
        assert_eq!(s.poll(700, || panic!(), || true), -2);
        assert_eq!(s.poll(6480, || panic!(), || true), -1);
        assert_eq!(Startup::default().poll(4500, || 5, || true), -1);
    }

    #[test]
    fn both_dialog_regions_must_match() {
        assert_eq!(ink(0xfafafa), ink(0xfbfbfb));
        assert_eq!(ink(0x222222), ink(0x232323));
        assert_ne!(ink(0xfafafa), ink(0x222222));
        assert!(matches(0x158d_aa07, 0x0933_f801));
        assert!(!matches(0x158d_aa06, 0x0933_f801));
        assert!(!matches(0x158d_aa07, 0x0933_f800));
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        extern "C" fn owner() -> u64 {
            5
        }
        let mut state = Startup::default();
        for ms in [0, 100] {
            assert_eq!(offline_step(&mut state, ms, frame, owner), 0);
        }
        frame[312][20] = [0x33, 0x22, 0x11, 0x99];
        assert_eq!(
            region(frame, 20, 312, 1, 1, core::convert::identity),
            (2166136261u32 ^ 0x112233).wrapping_mul(16777619)
        );
    }
}
