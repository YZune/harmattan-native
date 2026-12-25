// SPDX-License-Identifier: GPL-2.0-only
//! Inspect the original Camera's output in a fresh RAM MyDocs. Do not
//! export the file, its metadata or its name.
use std::fs::{self, File};
use std::io::Read;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

fn jpeg(data: &[u8]) -> Option<(u16, u16, &[u8])> {
    if !data.starts_with(&[0xff, 0xd8]) || !data.ends_with(&[0xff, 0xd9]) {
        return None;
    }
    let mut rest = data.get(2..data.len().checked_sub(2)?)?;
    let mut size = None;
    while let [0xff, marker, h, l, ..] = rest {
        let length = u16::from_be_bytes([*h, *l]) as usize;
        if length < 2 {
            return None;
        }
        let segment = rest.get(4..2 + length)?;
        rest = &rest[2 + length..];
        match marker {
            0xc0 | 0xc2 if segment.len() >= 6 && segment[0] == 8 => {
                let w = u16::from_be_bytes([segment[3], segment[4]]);
                let h = u16::from_be_bytes([segment[1], segment[2]]);
                if w == 0 || h == 0 || size.is_some() {
                    return None;
                }
                size = Some((w, h));
            }
            0xda if !rest.is_empty() => return size.map(|(w, h)| (w, h, rest)),
            _ => {}
        }
    }
    None
}

fn inspect(
    root: &Path,
    depth: u8,
    previous: Option<&Path>,
) -> Option<(PathBuf, usize, u16, u16, Vec<u8>)> {
    for entry in fs::read_dir(root).ok()?.take(64).flatten() {
        let kind = entry.file_type().ok()?;
        if kind.is_dir() && depth > 0 {
            if let Some(found) = inspect(&entry.path(), depth - 1, previous) {
                return Some(found);
            }
        }
        if !kind.is_file() {
            continue;
        }
        let path = entry.path();
        if Some(path.as_path()) == previous {
            continue;
        }
        let Some(name) = path.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        let lower = name.to_ascii_lowercase();
        if lower.starts_with('.') || !lower.ends_with(".jpg") || lower.ends_with("_preview.jpg") {
            continue;
        }
        let Ok(file) = File::options().read(true).custom_flags(0x20800).open(&path) else {
            continue;
        };
        let mut data = Vec::new();
        let n = file.take(16 << 20).read_to_end(&mut data).ok()?;
        if let Some((w, h, scan)) = jpeg(&data) {
            return Some((path, n, w, h, scan.to_vec()));
        }
    }
    None
}

pub fn watch() -> std::io::Result<()> {
    let mut previous = None;
    let mut first = None;
    for _ in 0..280 {
        if let Some((path, n, w, h, scan)) =
            inspect(Path::new("/home/user/MyDocs/DCIM"), 1, previous.as_deref())
        {
            println!("DRIVER camera jpeg={n} width={w} height={h}");
            previous = Some(path);
            // Compare compressed scans in RAM, excluding names and EXIF.
            if let Some(first_scan) = first.as_ref() {
                println!("DRIVER camera scan_changed={}", (scan != *first_scan) as u8);
                return Ok(());
            }
            first = Some(scan);
        }
        std::thread::sleep(std::time::Duration::from_millis(500));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::jpeg;
    #[test]
    fn require_complete_scan_and_dimensions() {
        let photo = [
            0xff, 0xd8, 0xff, 0xe1, 0, 4, 0, 1, 0xff, 0xc0, 0, 11, 8, 2, 28, 3, 192, 1, 1, 17, 0,
            0xff, 0xda, 0, 8, 1, 1, 0, 0, 63, 0, 1, 2, 3, 4, 0xff, 0xd9,
        ];
        assert_eq!(jpeg(&photo), Some((960, 540, &[1, 2, 3, 4][..])));
        for end in 0..photo.len() {
            assert_eq!(jpeg(&photo[..end]), None);
        }
        for i in [0, 4, 8, 12, 21, 23, 35] {
            let mut invalid = photo;
            invalid[i] ^= 0xff;
            assert_eq!(jpeg(&invalid), None);
        }
    }
}

// Both VFE completions and gst_util_get_timestamp on PR1.3 use
// CLOCK_MONOTONIC. End each interval at the shutter, before STREAMOFF.
#[derive(Default)]
struct Rate {
    frames: u64,
    first: u64,
    last: u64,
    gap: u64,
}
impl Rate {
    fn add(&mut self, at: u64) {
        if at <= self.last {
            return;
        }
        if self.frames == 0 {
            self.first = at;
        } else {
            self.gap = self.gap.max(at - self.last);
        }
        self.last = at;
        self.frames += 1;
    }
    fn milli_fps(&self) -> u64 {
        (self.frames.saturating_sub(1) * 1_000_000_000)
            .checked_div(self.last - self.first)
            .unwrap_or(0)
    }
}
#[derive(Default)]
pub struct Live {
    raw: Rate,
    vf: Rate,
    sink: Rate,
    shutter: u64,
    launch: u64,
    request: u64,
    bright: u32,
    low: u32,
    last: u32,
    dips: u32,
}
impl Live {
    pub fn start(&mut self, bytes: &[u8], at: u64) {
        let us = |b: &[u8]| u64::from_le_bytes(b.try_into().unwrap()) / 1000;
        self.launch = us(&bytes[..8]);
        self.request = at;
        let factory = us(&bytes[8..]);
        println!(
            "DRIVER camera load_to_factory_us={} factory_to_pull_us={}",
            factory.saturating_sub(self.launch),
            at.saturating_sub(factory)
        );
    }
    pub fn luma(&mut self, y: u32) {
        self.bright = self.bright.max(y);
        self.low = if self.low == 0 { y } else { self.low.min(y) };
        if self.last >= 40 && y <= 22 {
            self.dips += 1;
        }
        self.last = y;
    }
    pub fn sensor(&mut self, at: u64) {
        self.raw.add(at);
    }
    pub fn view(&mut self, data: &[u8]) {
        let us = |bytes: &[u8]| u64::from_le_bytes(bytes.try_into().unwrap()) / 1000;
        let at = us(&data[..8]);
        if self.raw.first > self.shutter && at >= self.raw.first {
            self.vf.add(at);
        }
        if self.vf.first != 0 {
            // A batch can wrap the ring. Count every arrival exactly once.
            let mut arrivals = [0; 8];
            for (time, bytes) in arrivals.iter_mut().zip(data[8..].chunks_exact(8)) {
                *time = us(bytes);
            }
            arrivals.sort_unstable();
            for arrival in arrivals {
                if arrival >= self.vf.first {
                    self.sink.add(arrival);
                }
            }
        }
    }
    pub fn shutter(&mut self, at: u64) {
        self.report();
        *self = Self {
            shutter: at,
            ..Self::default()
        };
    }
    pub fn report(&self) {
        let raw = &self.raw;
        let vf = &self.vf;
        println!(
            "DRIVER camera live={} span_us={} fps_milli={} gap_us={}",
            vf.frames,
            vf.last - vf.first,
            vf.milli_fps(),
            vf.gap
        );
        println!(
            "DRIVER camera sensor_frames={} fps_milli={} gap_us={}",
            raw.frames,
            raw.milli_fps(),
            raw.gap
        );
        let sink = &self.sink;
        if self.launch > 0 {
            println!(
                "DRIVER camera pull_to_raw_us={} pull_to_sink_us={} load_to_sink_us={}",
                raw.first.saturating_sub(self.request),
                sink.first.saturating_sub(self.request),
                sink.first.saturating_sub(self.launch)
            );
        }
        println!(
            "DRIVER camera min_y={} max_y={} dips={}",
            self.low, self.bright, self.dips
        );
        println!(
            "DRIVER camera sink={} span_us={} fps_milli={} gap_us={}",
            sink.frames,
            sink.last - sink.first,
            sink.milli_fps(),
            sink.gap
        );
        if self.shutter != 0 {
            println!(
                "DRIVER camera resume_us={} raw_us={} sink_us={}",
                vf.first.saturating_sub(self.shutter),
                raw.first.saturating_sub(self.shutter),
                sink.first.saturating_sub(self.shutter)
            );
        }
    }
}
#[test]
fn count_intervals_and_exclude_stale_frames() {
    fn batch(at: u64, earlier: u64, later: u64) -> [u8; 72] {
        let mut data = [0; 72];
        data[..8].copy_from_slice(&(at * 1000).to_le_bytes());
        data[8..16].copy_from_slice(&(later * 1000).to_le_bytes());
        data[64..].copy_from_slice(&(earlier * 1000).to_le_bytes());
        data
    }
    let mut live = Live::default();
    live.sensor(1);
    live.view(&batch(2, 0, 0));
    live.view(&batch(2, 0, 0));
    assert_eq!(live.vf.milli_fps(), 0);
    live.view(&batch(33335, 3, 33336));
    assert_eq!(live.vf.milli_fps(), 30000);
    assert_eq!(live.sink.milli_fps(), 30000);
    live.shutter(40000);
    live.view(&batch(50000, 0, 50001));
    live.sensor(60000);
    live.view(&batch(59999, 0, 60000));
    assert_eq!(live.vf.frames, 0);
    live.view(&batch(65000, 45000, 65001));
    assert_eq!(live.vf.frames, 1);
    assert_eq!(live.sink.frames, 1);
}
