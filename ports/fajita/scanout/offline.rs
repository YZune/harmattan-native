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

fn launcher_icon(frame: &Frame, x: i32, y: i32) -> u32 {
    region(
        frame,
        (x - 40) as usize,
        (y - 40) as usize,
        80,
        80,
        core::convert::identity,
    )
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
    let matches = |centre: i32| launcher_icon(frame, x, centre) == icon;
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

// Free with Magic stays in row eight. The optional games determine
// whether that row or the next one is at the bottom of the viewport.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_game_y(frame: &Frame, x: i32, y: i32, pitch: i32) -> i32 {
    launcher_row(frame, x, y, pitch, 0xdca9_b24b)
}

// The existing resident Power cell at the end of the nine-row retail
// grid. The checksum is the same icon as the paired six-row replay.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_power_target(frame: &Frame, x: i32, y: i32) -> bool {
    (40..=WIDTH - 40).contains(&x)
        && (76..=HEIGHT - 40).contains(&y)
        && launcher_icon(frame, x, y) == 0x5d2e_d5dd
}

// The upward return must have reached the original top clamp. Exclude
// the status bar, scrollbar and live Calendar tile from this comparison.
fn clock_target(frame: &Frame, x: i32, y: i32, top: u32, icon: u32) -> bool {
    (40..=WIDTH - 40).contains(&x)
        && (76..=HEIGHT - 40).contains(&y)
        && launcher_icon(frame, x, y) == icon
        && region(frame, 0, 36, 468, 172, core::convert::identity) == top
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_clock_target(frame: &Frame, x: i32, y: i32) -> bool {
    // Blanco icon-l-clock.png premultiplied on black by Qt.
    clock_target(frame, x, y, 0xde26_aa71, 0x6ed6_124a)
}

// Only send the scripted brightness swipe on a verified Settings body.
// MainPage loads Offline, Internet and Network above Brightness. Match
// the entire initial body below the status bar, left of the scrollbar.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_settings_root(frame: &Frame) -> bool {
    region(frame, 0, 36, 468, 818, core::convert::identity) == 0xae46_c280
}

// Require a quiet active page before a Settings scroll, its following
// tap or the Motion Clock tap. Restart the interval on every page flip.
#[repr(C)]
#[derive(Default)]
pub struct SettledRow {
    since: i64,
    update: i32,
    y: i32,
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_row_ready(
    state: &mut SettledRow,
    late_ms: i64,
    update: i32,
    y: i32,
) -> i32 {
    if !(0..=900).contains(&late_ms) {
        return -1;
    }
    if y == 0 || state.y != y || state.update != update {
        state.since = late_ms;
        state.update = update;
        state.y = y;
        return 0;
    }
    i32::from(late_ms - state.since >= 250)
}

fn settings_row(frame: &Frame, page: (usize, u32), line: u32, label: u32) -> i32 {
    let (height, expected) = page;
    if region(frame, 0, 36, 468, height, core::convert::identity) != expected {
        return 0;
    }
    let mut found = 0;
    for y in 96 + 18..=HEIGHT as usize - 18 {
        // The centre line only short-circuits misses. Require one exact
        // full label, including the icon on the main page.
        if region(frame, 0, y, 256, 1, core::convert::identity) == line
            && region(frame, 0, y - 18, 256, 36, core::convert::identity) == label
        {
            if found != 0 {
                return 0;
            }
            found = y as i32;
        }
    }
    found
}

// MainPage scrolls its heading offscreen. Check the entire body after
// the brightness change at the required clamp, including the exposed
// partial rows. The two drags share the Wallpaper anchor.
fn settings_page(page: i32, y: i32, drag: i32) -> Option<(usize, u32)> {
    Some(match (page, y, drag) {
        (4, 430, -500) | (4, 251 | 350 | 430, 0) => (818, 0xd2ae_3e8f), // top
        (4, 430, 500) | (4, 510 | 592 | 670 | 750, 0) => (818, 0x509d_9866), // bottom
        (6, _, 0) => (60, 0x013d_a75a),                                 // Phone
        (14, _, 0) => (60, 0xabd4_3c23),                                // Time and language
        (20, _, 0) => (60, 0xb9b7_e109),                                // Applications
        (22, _, 0) => (60, 0x0dca_4efd),                                // Notifications
        _ => return None,
    })
}

// Key each tap by the existing replay's reference frame and portrait y.
#[unsafe(no_mangle)]
pub extern "C" fn scanout_settings_y(frame: &Frame, page: i32, y: i32, drag: i32) -> i32 {
    let Some(expected) = settings_page(page, y, drag) else {
        return 0;
    };
    let (line, label) = match (page, y) {
        (4, 251) => (0x5d64_3f16, 0x1912_b87f),  // Phone
        (4, 350) => (0x9e60_b584, 0x0250_246c),  // Sound
        (4, 430) => (0x5831_7e9d, 0xf12f_e1f8),  // Wallpaper
        (4, 510) => (0xb201_beea, 0xa98a_de75),  // Time and language
        (4, 592) => (0xf576_c994, 0xec07_59e1),  // Applications
        (4, 670) => (0xd596_5261, 0xe4b8_4fec),  // Notifications
        (4, 750) => (0xbbf7_2c71, 0x7324_b411),  // About
        (6, 136) => (0x5e8b_0caf, 0xe084_7fbb),  // Battery
        (6, 214) => (0x2d97_40c3, 0x0788_37ad),  // Display
        (14, 136) => (0x1920_991c, 0x86f2_2384), // Date and time
        (14, 215) => (0xfec5_4bb3, 0xe781_c0c8), // Region
        (14, 296) => (0xcb0f_af05, 0x2caa_e1fd), // Input
        (20, 136) => (0xbac4_825f, 0x0fbd_0d0a), // Calendar
        (22, 135) => (0xce39_a240, 0x6c5d_6680), // Privacy
        (22, 216) => (0x07e7_d478, 0x1e0f_0bcc), // Events
        _ => return 0,
    };
    settings_row(frame, expected, line, label)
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
    fn a_scroll_requires_one_stationary_target_and_a_quiet_display() {
        let mut state = SettledRow::default();
        for (when, page, target) in [
            (0, 3, 750),
            (150, 4, 750),
            (370, 4, 749),
            (600, 4, 0),
            (650, 4, 750),
            (899, 4, 750),
        ] {
            assert_eq!(scanout_row_ready(&mut state, when, page, target), 0);
        }
        assert_eq!(scanout_row_ready(&mut state, 900, 4, 750), 1);
        assert_eq!(scanout_row_ready(&mut state, 901, 4, 750), -1);
        assert_eq!(scanout_row_ready(&mut state, -1, 4, 750), -1);
    }

    #[test]
    fn settings_list_drags_require_opposite_ends_of_the_same_page() {
        let top = settings_page(4, 430, -500).unwrap();
        let bottom = settings_page(4, 430, 500).unwrap();
        assert_eq!((top.0, bottom.0), (818, 818));
        assert_ne!(top, bottom);
        for y in [251, 350, 430] {
            assert_eq!(settings_page(4, y, 0), Some(top));
        }
        for y in [510, 592, 670, 750] {
            assert_eq!(settings_page(4, y, 0), Some(bottom));
        }
        for (page, y, dy) in [(4, 350, 500), (4, 430, 1), (4, 251, -500), (6, 136, 500)] {
            assert_eq!(settings_page(page, y, dy), None);
        }
    }

    #[test]
    fn settings_needs_one_complete_visible_label_under_its_heading() {
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        let title = region(frame, 0, 36, 468, 60, core::convert::identity);
        frame[492][1] = [1; 4];
        frame[510][2] = [2; 4];
        let line = region(frame, 0, 510, 256, 1, core::convert::identity);
        let label = region(frame, 0, 492, 256, 36, core::convert::identity);
        assert_eq!(settings_row(frame, (60, title), line, label), 510);
        assert_eq!(settings_row(frame, (60, title ^ 1), line, label), 0);
        frame[527][255] = [3; 4];
        assert_eq!(settings_row(frame, (60, title), line, label), 0);
        frame[812][1] = [1; 4];
        frame[830][2] = [2; 4];
        assert_eq!(settings_row(frame, (60, title), line, label), 830);
        frame[527][255] = [0; 4];
        assert_eq!(settings_row(frame, (60, title), line, label), 0);
        assert_eq!(scanout_settings_y(frame, 4, 215, 0), 0);
        assert_eq!(scanout_settings_y(frame, 6, 214, 0), 0);
    }

    #[test]
    fn clock_needs_the_top_row_and_the_complete_icon_at_the_tap() {
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        frame[36][0] = [1; 4];
        frame[287][450] = [2; 4];
        let top = region(frame, 0, 36, 468, 172, core::convert::identity);
        let icon = launcher_icon(frame, 411, 248);
        assert!(!scanout_clock_target(frame, 411, 248));
        assert!(clock_target(frame, 411, 248, top, icon));
        assert!(!clock_target(frame, 411, 247, top, icon));
        assert!(!clock_target(frame, 39, 248, top, icon));
        assert!(!clock_target(frame, 411, i32::MAX, top, icon));
        frame[287][450] = [0; 4];
        assert!(!clock_target(frame, 411, 248, top, icon));
        frame[287][450] = [2; 4];
        frame[207][467] = [1; 4];
        assert!(!clock_target(frame, 411, 248, top, icon));
    }

    #[test]
    fn launcher_needs_one_complete_visible_icon() {
        let mut pixels = vec![[[0u8; 4]; WIDTH as usize]; HEIGHT as usize];
        let frame: &mut Frame = pixels.as_mut_slice().try_into().unwrap();
        assert_eq!(scanout_launcher_y(frame, 183, 480, 148, true), 0);
        assert_eq!(scanout_launcher_y(frame, 69, 332, 148, false), 0);
        assert_eq!(scanout_game_y(frame, 411, 628, 148), 0);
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
