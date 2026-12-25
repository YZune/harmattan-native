// SPDX-License-Identifier: GPL-2.0-only
//! PMI8998 flash-class strobes. No torch mode or PMIC register access.
use std::fs;
use std::io::{Error, Result};
use std::path::Path;
use std::time::{Duration, Instant};

const TIMEOUT_US: u64 = 130_000;
// A full IMX519 rolling readout takes ~98 ms. Require illumination
// to begin before the first row integrates and last through the final row.
pub const FIRST_US: u64 = 102_000;
pub const LAST_US: u64 = 115_000;

// Completion spacing varies with the sensor clock. Aim for the second
// boundary after a settled frame, allowing for both sysfs writes.
pub fn start_us(last: u64, period: u64) -> Result<u64> {
    if !(80_000..=102_000).contains(&period) {
        return Err(Error::other("period"));
    }
    Ok(last + 2 * period - 109_000)
}
const COOLDOWN: Duration = Duration::from_millis(1500);
const CHANNELS: [(&str, u32); 2] = [("white:flash", 75_000), ("yellow:flash", 50_000)];

pub fn monotonic_us() -> Result<u64> {
    unsafe extern "C" {
        fn clock_gettime(clock: i32, stamp: *mut i64) -> i32;
    }
    let mut stamp = [0i64; 2];
    let monotonic = if cfg!(target_os = "macos") { 6 } else { 1 };
    if unsafe { clock_gettime(monotonic, stamp.as_mut_ptr()) } != 0 {
        return Err(Error::last_os_error());
    }
    Ok(stamp[0] as u64 * 1_000_000 + stamp[1] as u64 / 1000)
}

#[derive(Clone, Copy)]
pub struct Pulse<'a> {
    root: &'a Path,
}
fn expect(root: &Path, attr: &str, want: &str) -> Result<()> {
    if fs::read_to_string(root.join(attr))?.trim() != want {
        return Err(Error::other(attr.to_owned()));
    }
    Ok(())
}
fn write_checked(root: &Path, attr: &str, value: &str) -> Result<()> {
    fs::write(root.join(attr), value)?;
    expect(root, attr, value)
}

pub struct Active<'a> {
    start: u64,
    leds: Pulse<'a>,
    count: usize,
}
impl Active<'_> {
    pub fn finish(&mut self) -> Result<()> {
        self.stop()?;
        let elapsed = monotonic_us()?.saturating_sub(self.start);
        if elapsed >= TIMEOUT_US {
            return Err(Error::other("timeout"));
        }
        println!("DRIVER flash pulse_us={elapsed} white_ua=75000 yellow_ua=50000 off=1 fault=0");
        Ok(())
    }

    fn stop(&mut self) -> Result<()> {
        let mut result = Ok(());
        for (name, _) in CHANNELS[..self.count].iter().rev() {
            let led = self.leds.root.join(name);
            if let Err(e) = write_checked(&led, "flash_strobe", "0")
                .and_then(|_| expect(&led, "flash_fault", ""))
            {
                result = Err(e);
            }
        }
        if result.is_ok() {
            self.count = 0;
        }
        result
    }
}
impl Drop for Active<'_> {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}

impl Pulse<'_> {
    fn prepare(&self) -> Result<()> {
        for (name, _) in CHANNELS {
            let led = self.root.join(name);
            for (attr, value) in [
                ("brightness", "0"),
                ("flash_strobe", "0"),
                ("flash_fault", ""),
                ("max_flash_brightness", "1500000"),
                ("max_flash_timeout", "1280000"),
            ] {
                expect(&led, attr, value)?;
            }
        }
        for (name, ua) in CHANNELS {
            let led = self.root.join(name);
            write_checked(&led, "flash_timeout", &TIMEOUT_US.to_string())?;
            write_checked(&led, "flash_brightness", &ua.to_string())?;
        }
        Ok(())
    }

    pub fn run<T>(
        &self,
        target: Option<u64>,
        read: impl FnOnce(u64, &mut Active<'_>) -> Result<T>,
    ) -> Result<T> {
        self.prepare()?;
        if let Some(at) = target {
            let wait = at
                .checked_sub(monotonic_us()?)
                .ok_or_else(|| Error::other("late sync"))?;
            std::thread::sleep(Duration::from_micros(wait));
        }
        let start = monotonic_us()?;
        let mut active = Active {
            start,
            leds: *self,
            count: 0,
        };
        for (name, _) in CHANNELS {
            // Even a readback failure after a successful write must disarm.
            active.count += 1;
            write_checked(&self.root.join(name), "flash_strobe", "1")?;
        }
        let on = monotonic_us()?;
        if on.saturating_sub(start) > 10_000 {
            return Err(Error::other("late enable"));
        }
        // The sensor callback can quench immediately after dequeue.
        // Drop also disarms on errors before a frame is available.
        let value = read(on, &mut active)?;
        if active.count != 0 {
            return Err(Error::other("unfinished exposure"));
        }
        Ok(value)
    }
}

// One limiter per worker, including across app pauses and socket reconnects.
#[derive(Default)]
pub struct Flash {
    last: Option<Instant>,
    fault: bool,
}
impl Flash {
    pub fn capture<T>(
        &mut self,
        request: u8,
        dark: bool,
        capture: impl FnOnce(Pulse<'_>) -> Result<T>,
    ) -> Option<T> {
        let now = Instant::now();
        let allowed = !self.fault
            && self
                .last
                .is_none_or(|last| now.duration_since(last) >= COOLDOWN);
        let fire = wants_flash(request, dark) && allowed;
        println!(
            "DRIVER flash mode={} dark={} fire={}",
            request - 2,
            dark as u8,
            fire as u8
        );
        if !fire {
            return None;
        }
        self.last = Some(now);
        match capture(Pulse {
            root: Path::new("/sys/class/leds"),
        }) {
            Ok(frame) => Some(frame),
            Err(e) => {
                self.fault = true;
                println!("DRIVER flash failure={e}");
                None
            }
        }
    }
}

// Preview uses 1. Still requests use 2 + the PR1.3 GstFlashMode value.
// Red-eye falls back to one exposure without a preflash.
fn wants_flash(request: u8, dark: bool) -> bool {
    match request {
        2 | 6 => dark,
        4 | 5 => true,
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn full_array_flash_window() {
        for period in [88_104, 100_000, 102_000] {
            let last = 1_000_000;
            let on = start_us(last, period).unwrap();
            assert!(on > last && on + 4_000 < last + period);
            for latency in [0, 2_000, 6_000] {
                let age = last + 2 * period - on - latency;
                assert!((FIRST_US..=LAST_US).contains(&age));
            }
        }
        for invalid in [0, 33_333, 180_000] {
            assert!(start_us(10, invalid).is_err());
        }
    }
    #[test]
    fn shutter_only_and_single_pulse_modes() {
        for mode in 0..=u8::MAX {
            assert_eq!(wants_flash(mode, false), matches!(mode, 4 | 5));
            assert_eq!(wants_flash(mode, true), matches!(mode, 2 | 4 | 5 | 6));
        }
        let mut limited = Flash {
            last: Some(Instant::now()),
            fault: false,
        };
        assert!(limited.capture::<()>(4, true, |_| panic!()).is_none());
        let mut failed = Flash {
            last: None,
            fault: true,
        };
        assert!(failed.capture::<()>(4, true, |_| panic!()).is_none());
    }

    #[test]
    fn disarm_both_on_error_and_reject_busy_or_unknown_leds() {
        let folder = std::env::temp_dir().join(format!("leds-{}", std::process::id()));
        fs::create_dir(&folder).unwrap();
        let pulse = Pulse { root: &folder };
        for (name, _) in CHANNELS {
            let path = folder.join(name);
            fs::create_dir(&path).unwrap();
            for (key, value) in [
                ("brightness", "0"),
                ("flash_strobe", "0"),
                ("flash_fault", "\n"),
                ("max_flash_brightness", "1500000"),
                ("max_flash_timeout", "1280000"),
            ] {
                fs::write(path.join(key), value).unwrap();
            }
        }
        let result = pulse.run::<()>(None, |_, _| {
            for (name, current) in CHANNELS {
                let led = folder.join(name);
                expect(&led, "flash_timeout", "130000").unwrap();
                expect(&led, "flash_brightness", &current.to_string()).unwrap();
                expect(&led, "flash_strobe", "1").unwrap();
            }
            Err(Error::other("sensor stalled"))
        });
        assert_eq!(result.unwrap_err().to_string(), "sensor stalled");
        for (name, _) in CHANNELS {
            expect(&folder.join(name), "flash_strobe", "0").unwrap();
        }
        let second = folder.join(CHANNELS[1].0);
        for (attr, invalid, original) in [
            ("brightness", "1", "0"),
            ("flash_fault", "timeout", ""),
            ("flash_strobe", "1", "0"),
            ("max_flash_timeout", "0", "1280000"),
        ] {
            fs::write(second.join(attr), invalid).unwrap();
            assert!(pulse.run::<()>(None, |_, _| panic!()).is_err());
            expect(&folder.join(CHANNELS[0].0), "flash_strobe", "0").unwrap();
            fs::write(second.join(attr), original).unwrap();
        }
        // An error on the second channel must not strand the first one.
        let mut guard = Active {
            start: 0,
            leds: pulse,
            count: 2,
        };
        fs::write(folder.join(CHANNELS[0].0).join("flash_strobe"), "1").unwrap();
        fs::remove_file(second.join("flash_strobe")).unwrap();
        fs::create_dir(second.join("flash_strobe")).unwrap();
        assert!(guard.stop().is_err());
        drop(guard);
        expect(&folder.join(CHANNELS[0].0), "flash_strobe", "0").unwrap();
        fs::remove_dir_all(folder).unwrap();
    }
}
