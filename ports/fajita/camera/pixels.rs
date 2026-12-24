// SPDX-License-Identifier: GPL-2.0-only
//! IMX519 RGGB. The live sensor bins 2×2, the shutter uses the full array.
//! The JPEG branch reconstructs RGB at every sensor site before UYVY packing.
pub const WIDTH: usize = 4656;
pub const HEIGHT: usize = 3496;
pub const PHOTO: usize = WIDTH * HEIGHT * 2;
const OUTPUT_WIDTH: usize = 848;
const OUTPUT_ROW: usize = OUTPUT_WIDTH * 2;
const OUTPUT_HEIGHT: usize = 480;
pub const SIZE: usize = OUTPUT_ROW * OUTPUT_HEIGHT;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Preview,
    Native,
}
impl Mode {
    pub fn size(self) -> (usize, usize) {
        match self {
            Self::Preview => (WIDTH / 2, HEIGHT / 2),
            Self::Native => (WIDTH, HEIGHT),
        }
    }
}

// Compare neighbouring green samples in the central 768x576 of the
// binned RAW frame, before white balance, tone mapping and resampling.
// Each pair is on the same Bayer phase. Ignore RAW10 packing bytes.
#[derive(Clone, Copy, Debug)]
pub struct Detail {
    pub mean: u32,
    pub texture: u32,
    pub sharpness: u32,
}
impl Detail {
    pub fn usable(self) -> bool {
        (10..=210).contains(&self.mean)
            && self.texture >= 36
            && self.texture * 100 >= self.mean * self.mean
    }
}

pub fn detail(data: &[u8], stride: usize) -> Detail {
    let (w, h) = Mode::Preview.size();
    assert!(stride >= w * 5 / 4 && data.len() >= stride * h);
    let (mut sum, mut squares, mut edges) = (0u64, 0u64, 0u64);
    const N: u64 = 96 * 72;
    let left = (w / 2 - 384) & !3;
    let top = (h / 2 - 288) & !1;
    for y in (top..top + 576).step_by(8) {
        let line = &data[y * stride + left / 4 * 5..];
        for x in (0..960).step_by(10) {
            let green = |k: usize| {
                (line[k + 1] as u64
                    + line[k + 3] as u64
                    + line[k + stride] as u64
                    + line[k + stride + 2] as u64
                    + 2)
                    / 4
            };
            let a = green(x).saturating_sub(16);
            sum += a;
            squares += a * a;
            for b in [green(x + 5), green(x + stride * 4)] {
                let d = a.abs_diff(b.saturating_sub(16)).saturating_sub(3).min(96);
                edges += d * d;
            }
        }
    }
    Detail {
        mean: (sum / N) as u32,
        texture: ((squares * N - sum * sum) / (N * N)) as u32,
        sharpness: (edges * 1_000_000 / (squares + N * 64)) as u32,
    }
}

// One contrast search at a time. Decisions are made only on new settled
// preview exposures. With the lens parked, require persistent scene change
// before moving again. Flat frames cannot establish a focus lock.
#[derive(Default)]
pub struct Search {
    points: Vec<u16>,
    fine: bool,
    best: Option<(u16, Detail)>,
    reference: Option<Detail>,
    stable: u8,
    last_mean: u32,
    next: u64,
}

impl Search {
    pub fn busy(&self) -> bool {
        !self.points.is_empty()
    }
    pub fn interrupt(&mut self, now: u64) -> Option<u16> {
        self.points.clear();
        self.stable = 0;
        self.next = now + 500_000;
        self.best.take().map(|(pos, d)| {
            // When a sweep itself loses contrast, avoid starting it
            // again immediately on returning to the same subject.
            self.reference = Some(d);
            pos
        })
    }
    pub fn sample(&mut self, now: u64, pos: u16, d: Detail) -> Option<u16> {
        if now < self.next {
            return None;
        }
        let steady = self.last_mean.abs_diff(d.mean) <= d.mean / 4 + 2;
        self.last_mean = d.mean;
        if !d.usable() || !steady {
            self.stable = 0;
            self.reference = None;
            return if self.busy() {
                self.interrupt(now)
            } else {
                None
            };
        }
        if !self.busy() {
            if self.reference.is_some_and(|r| {
                d.sharpness.abs_diff(r.sharpness) <= r.sharpness / 3 + 120
                    && d.texture.abs_diff(r.texture) <= r.texture / 2 + 12
            }) {
                self.stable = 0;
                return None;
            }
            self.stable += 1;
            if self.stable < 4 {
                return None;
            }
            self.stable = 0;
            self.fine = false;
            self.best = Some((pos, d));
            self.points.extend((64..=960).step_by(128));
            if pos < 512 {
                self.points.reverse();
            }
        } else {
            // The caller only samples after the commanded target has
            // settled. An I/O error cancels the entire search.
            debug_assert_eq!(self.points.last(), Some(&pos));
            self.points.pop();
            if self.best.is_none_or(|(_, b)| d.sharpness > b.sharpness) {
                self.best = Some((pos, d));
            }
            if self.points.is_empty() {
                let (best, score) = self.best.unwrap();
                if !self.fine {
                    self.fine = true;
                    for delta in [-64i32, -32, 32, 64] {
                        let p = best as i32 + delta;
                        if (0..=1024).contains(&p) {
                            self.points.push(p as u16);
                        }
                    }
                    if pos < best {
                        self.points.reverse();
                    }
                } else {
                    self.reference = Some(score);
                    self.best = None;
                    self.next = now + 1_200_000;
                    return Some(best);
                }
            }
        }
        self.points.last().copied()
    }
}

// PR1.3 negotiates a landscape viewfinder and post-capture preview.
// Fill both with the same centered rectangle. Only the small outputs
// use this crop. Keep the full sensor area in the JPEG branch.
fn viewport(mode: Mode) -> (usize, usize) {
    let (w, h) = mode.size();
    let rows = ((w * OUTPUT_HEIGHT + OUTPUT_WIDTH / 2) / OUTPUT_WIDTH) & !1;
    (((h - rows) / 2) & !1, rows)
}

// Sample the same field and Bayer phase in both modes. Include neither
// DMA row padding nor the low-bit packing byte in the channel estimates.
#[derive(Clone, Copy)]
pub struct Meter {
    sums: [u32; 3],
    mean: u32,
    signal: bool,
}
pub fn meter(mode: Mode, data: &[u8], stride: usize) -> Meter {
    let (width, height) = mode.size();
    assert!(stride >= width * 5 / 4 && data.len() >= stride * height);
    let (top, rows) = viewport(mode);
    let step = if mode == Mode::Native { 32 } else { 16 };
    let mut sums = [0u32; 3];
    let mut count = 0;
    let mut signal = false;
    for y in (top..top + rows).step_by(step) {
        for x in (0..width * 5 / 4).step_by(step * 5 / 4) {
            let p = y * stride + x;
            let r = data[p];
            let g = ((data[p + 1] as u16 + data[p + stride] as u16 + 1) / 2) as u8;
            let b = data[p + stride + 1];
            signal |= (r | g | b) != 0;
            for (sum, v) in sums.iter_mut().zip([r, g, b]) {
                *sum += v.saturating_sub(16) as u32;
            }
            count += 1;
        }
    }
    Meter {
        sums,
        mean: sums[1] / count,
        signal,
    }
}

#[derive(Default)]
pub struct Preview {
    previous: u32,
    pub skipped: u32,
}
impl Preview {
    // The IMX519 optical black pedestal is 64 (16 in the high byte).
    // A zero-filled DMA frame is different from a real covered lens.
    // Confirm a sudden blackout with one more frame, then let AE adapt.
    pub fn accept(&mut self, m: Meter) -> bool {
        if !m.signal {
            self.skipped += 1;
            return false;
        }
        let dip = self.previous >= 12 && m.mean <= 1;
        self.previous = m.mean;
        self.skipped += dip as u32;
        !dip
    }
}

pub struct Isp {
    lut: [[i32; 1024]; 3],
    level: u32,
    balance: [f32; 3],
    reference: u32,
}
impl Isp {
    pub fn new() -> Self {
        Self {
            lut: [[0; 1024]; 3],
            level: 600,
            reference: 0,
            balance: [1.8, 1., 1.7],
        }
    }
    // Beyond one 1150-line exposure at 2x analogue gain, the available
    // light is insufficient to reach the metering target without high gain.
    pub fn dark(&self) -> bool {
        self.level > 2300
    }

    pub fn adjust(&mut self, reading: Meter) -> (u32, u32) {
        let Meter { mean, sums, .. } = reading;
        self.reference = mean;
        if !(41..=61).contains(&mean) {
            // Apply most of the correction now, within one stop of the
            // current exposure. The next meter waits for sensor latency.
            let target = (self.level * 50 / (mean + 1)).clamp(20, 18400);
            let step = target.clamp(self.level / 2, self.level * 2);
            self.level = (self.level + 3 * step + 2) / 4;
        }
        for c in 0..3 {
            if mean > 6 && sums[c] > 0 {
                let gain = (sums[1] as f32 / sums[c] as f32).clamp(0.8, 3.2);
                self.balance[c] += (gain - self.balance[c]) * 0.12;
            }
        }
        self.curve(1., self.level);
        self.exposure()
    }

    fn curve(&mut self, boost: f32, level: u32) {
        // A square root has unbounded slope at zero. At high analogue
        // gain it turns tiny variations around the RAW pedestal into
        // visible colored speckles, especially in full 10-bit stills.
        // Phase in a linear toe above 4x, reaching a slope of 4.5 at 16x.
        // Preserve the original curve above the crossover and in flash.
        let noise = (level.saturating_sub(4 * 1150) as f32 / (12. * 1150.)).min(1.);
        for c in 0..3 {
            for (i, v) in self.lut[c].iter_mut().enumerate() {
                let linear = (i.saturating_sub(64) as f32 * self.balance[c] / 959.).min(1.);
                // Lift midtones with a soft shoulder, keeping black and white fixed.
                let mapped = linear * boost / (1. + (boost - 1.) * linear);
                let gamma = mapped.sqrt();
                let toe = (4.5 * mapped).min(gamma);
                *v = ((gamma + noise * (toe - gamma)) * 255.) as i32;
            }
        }
    }

    // Equal integration times do not guarantee equal levels between
    // binning and full-array readout. Meter the selected still itself,
    // without feeding flash or the still curve back into live AE/AWB.
    fn still(&self, m: Meter, lit: bool) -> Self {
        let mut still = Self {
            balance: self.balance,
            ..Self::new()
        };
        let target = if lit {
            42
        } else {
            self.reference.clamp(18, 55)
        };
        let boost = if m.mean >= 3 && m.mean < target {
            let ratio = (target * (239 - m.mean)) as f32 / (m.mean * (239 - target)) as f32;
            ratio.min(4.)
        } else {
            1.
        };
        #[cfg(probe)]
        println!(
            "DRIVER camera preview_g={} native_g={} boost_milli={}",
            self.reference,
            m.mean,
            (boost * 1000.) as u32
        );
        still.curve(boost, if lit { 0 } else { self.level });
        still
    }

    pub fn capture(&self, data: &[u8], stride: usize, lit: bool, photo: &mut [u8], out: &mut [u8]) {
        let still = self.still(meter(Mode::Native, data, stride), lit);
        still.photo(data, stride, photo);
        review(photo, out);
    }
    // Preserve up to half the metered ambient exposure at the short
    // flash integration. Leave headroom for reflected light and limit
    // analogue gain to 4x. Neither pulse length nor LED current changes.
    pub fn flash_exposure(&self) -> (u32, u32) {
        let lines = self.level.min(135);
        let target = (self.level / 2).clamp(lines, 4 * lines);
        (lines, 1024 - 1024 * lines / target)
    }
    pub fn exposure(&self) -> (u32, u32) {
        let lines = self.level.min(1150);
        (lines, 1024 - 1024 * lines / self.level)
    }

    pub fn convert(&self, data: &[u8], stride: usize, dst: &mut [u8]) {
        let (width, height) = Mode::Preview.size();
        assert!(stride >= width * 5 / 4 && data.len() >= stride * height);
        assert_eq!(dst.len(), SIZE);
        let (origin, rows) = viewport(Mode::Preview);
        for (y, out) in dst.chunks_exact_mut(OUTPUT_ROW).enumerate() {
            let top = origin + (((2 * y + 1) * rows / (2 * OUTPUT_HEIGHT)) & !1);
            let row = &data[top * stride..];
            for (x, p) in out.chunks_exact_mut(4).enumerate() {
                let rgb = |x: usize| {
                    let col = ((2 * x + 1) * width / (2 * OUTPUT_WIDTH)) & !1;
                    let k = col / 4 * 5 + (col & 2);
                    (
                        self.lut[0][row[k] as usize * 4],
                        self.lut[1][(row[k + 1] as usize + row[k + stride] as usize) * 2],
                        self.lut[2][row[k + stride + 1] as usize * 4],
                    )
                };
                pack(p, rgb(x * 2), rgb(x * 2 + 1));
            }
        }
    }

    fn photo(&self, data: &[u8], stride: usize, dst: &mut [u8]) {
        assert!(stride >= WIDTH * 5 / 4 && data.len() >= stride * HEIGHT);
        assert_eq!(dst.len(), PHOTO);
        // Three line buffers per band avoid repeatedly touching uncached DMA.
        std::thread::scope(|scope| {
            const ROWS: usize = HEIGHT / 4;
            for (band, out) in dst.chunks_mut(ROWS * WIDTH * 2).enumerate() {
                scope.spawn(move || {
                    let mut above = vec![0u16; WIDTH + 2];
                    let mut here = above.clone();
                    let mut below = above.clone();
                    let unpack = |y: usize, line: &mut [u16]| {
                        let row = &data[y * stride..y * stride + WIDTH * 5 / 4];
                        for (a, v) in row.chunks_exact(5).zip(line[1..=WIDTH].chunks_exact_mut(4)) {
                            for i in 0..4 {
                                v[i] = (a[i] as u16) * 4 + ((a[4] >> (i * 2)) & 3) as u16;
                            }
                        }
                        // Mirroring preserves the Bayer phase at the border.
                        line[0] = line[2];
                        line[WIDTH + 1] = line[WIDTH - 1];
                    };
                    let start = band * ROWS;
                    unpack(start.abs_diff(1), &mut above);
                    unpack(start, &mut here);
                    for (n, out) in out.chunks_exact_mut(WIDTH * 2).enumerate() {
                        let y = start + n;
                        unpack(if y + 1 == HEIGHT { y - 1 } else { y + 1 }, &mut below);
                        self.demosaic(y, &above, &here, &below, out);
                        std::mem::swap(&mut above, &mut here);
                        std::mem::swap(&mut here, &mut below);
                    }
                });
            }
        });
    }

    fn demosaic(&self, y: usize, a: &[u16], c: &[u16], b: &[u16], out: &mut [u8]) {
        for (x, p) in out.chunks_exact_mut(4).enumerate() {
            let i = x * 2 + 1;
            let cross = |j: usize| (a[j] + b[j] + c[j - 1] + c[j + 1] + 2) / 4;
            let diagonal = |j: usize| (a[j - 1] + a[j + 1] + b[j - 1] + b[j + 1] + 2) / 4;
            let h = |j: usize| (c[j - 1] + c[j + 1] + 1) / 2;
            let v = |j: usize| (a[j] + b[j] + 1) / 2;
            let rgb = |r: u16, g: u16, b: u16| {
                (
                    self.lut[0][r as usize],
                    self.lut[1][g as usize],
                    self.lut[2][b as usize],
                )
            };
            let j = i + 1;
            if y % 2 == 0 {
                pack(p, rgb(c[i], cross(i), diagonal(i)), rgb(h(j), c[j], v(j)));
            } else {
                pack(p, rgb(v(i), c[i], h(i)), rgb(diagonal(j), cross(j), c[j]));
            }
        }
    }
}

// Take the review from the actual demosaiced UYVY delivered to the
// stock JPEG filter. Average a 4x4 area at each output pixel. Chroma is
// shared by horizontal pairs, with no extra color or range conversion.
fn review(photo: &[u8], out: &mut [u8]) {
    assert_eq!(photo.len(), PHOTO);
    assert_eq!(out.len(), SIZE);
    let (origin, rows) = viewport(Mode::Native);
    for (y, row) in out.chunks_exact_mut(OUTPUT_ROW).enumerate() {
        let top = origin + ((2 * y + 1) * rows / (2 * OUTPUT_HEIGHT) - 2).clamp(1, rows - 5);
        for (x, p) in row.chunks_exact_mut(4).enumerate() {
            let mut u = 0u32;
            let mut v = 0u32;
            for n in 0..2 {
                let left = (((2 * (2 * x + n) + 1) * WIDTH / (2 * OUTPUT_WIDTH)) & !1) - 2;
                let mut luma = 0u32;
                for r in top..top + 4 {
                    let k = (r * WIDTH + left) * 2;
                    let b = &photo[k..k + 8];
                    u += b[0] as u32 + b[4] as u32;
                    v += b[2] as u32 + b[6] as u32;
                    luma += b[1] as u32 + b[3] as u32 + b[5] as u32 + b[7] as u32;
                }
                p[2 * n + 1] = ((luma + 8) / 16) as u8;
            }
            p[0] = ((u + 8) / 16) as u8;
            p[2] = ((v + 8) / 16) as u8;
        }
    }
}

#[inline]
fn pack(p: &mut [u8], (r, g, b): (i32, i32, i32), (r2, g2, b2): (i32, i32, i32)) {
    let y = |r: i32, g: i32, b: i32| (16 + ((66 * r + 129 * g + 25 * b + 128) >> 8)) as u8;
    p[1] = y(r, g, b);
    p[3] = y(r2, g2, b2);
    let (r, g, b) = (r + r2, g + g2, b + b2);
    p[0] = (128 + ((-38 * r - 74 * g + 112 * b + 256) >> 9)) as u8;
    p[2] = (128 + ((112 * r - 94 * g - 18 * b + 256) >> 9)) as u8;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn focus_rejects_dark_noise_and_prefers_sharp_edges() {
        let (w, h) = Mode::Preview.size();
        let stride = 2912;
        let mut data = vec![255; stride * h];
        let mut chart = |mean: i32, contrast: i32| {
            for (y, row) in data.chunks_exact_mut(stride).enumerate() {
                for (x, group) in row[..w * 5 / 4].chunks_exact_mut(5).enumerate() {
                    let edge = if (x / 3 + y / 12) % 2 == 0 { 1 } else { -1 };
                    group[..4].fill((16 + mean + edge * contrast) as u8);
                    group[4] = 0xff;
                }
            }
            detail(&data, stride)
        };
        assert!(!chart(2, 2).usable());
        assert!(!chart(48, 0).usable());
        assert!(!chart(230, 9).usable());
        let soft = chart(50, 12);
        let sharp = chart(50, 38);
        assert!(soft.usable() && sharp.usable());
        assert!(sharp.sharpness > soft.sharpness * 3);
    }

    #[test]
    fn sweep_refines_then_holds_and_tracks_changed_subject() {
        let mut search = Search::default();
        let mut pos = 256u16;
        let mut now = 0;
        let mut moves = 0;
        for target in [784, 192] {
            for _ in 0..45 {
                now += 100_000;
                let d = Detail {
                    mean: 42,
                    texture: 250,
                    sharpness: 500 + 100000 / (pos.abs_diff(target) as u32 + 8),
                };
                if let Some(p) = search.sample(now, pos, d) {
                    pos = p;
                    moves += 1;
                }
            }
            assert!(pos.abs_diff(target) <= 16);
            assert!(!search.busy());
        }
        assert!(moves <= 26);
        for _ in 0..100 {
            now += 100_000;
            assert_eq!(
                search.sample(
                    now,
                    pos,
                    Detail {
                        mean: 1,
                        texture: 9,
                        sharpness: 720
                    }
                ),
                None
            );
        }
    }

    #[test]
    fn different_subject_distances_reacquire_from_raw_contrast() {
        let (w, h) = Mode::Preview.size();
        let stride = 2912;
        let mut data = vec![0; stride * h];
        let mut search = Search::default();
        let mut now = 0;
        let mut position = 0u16;
        for target in [768u16, 192] {
            // Central bar chart, fixed exposure and progressively wider
            // transitions as the lens moves away from the focal plane.
            for _ in 0..42 {
                let blur = 1 + position.abs_diff(target) as i32 / 25;
                let mut row = vec![0u8; stride];
                for (j, cell) in row[..w * 5 / 4].chunks_exact_mut(5).enumerate() {
                    for (i, value) in cell[..4].iter_mut().enumerate() {
                        let x = (4 * j + i) as i32 % 88;
                        let ramp = ((x - 44).abs() - 22) * 32 / blur;
                        *value = (76 + ramp.clamp(-32, 32)) as u8;
                    }
                    cell[4] = 0xff;
                }
                for line in data.chunks_exact_mut(stride).skip(576).take(592) {
                    line.copy_from_slice(&row);
                }
                now += 100_000;
                let d = detail(&data, stride);
                if let Some(p) = search.sample(now, position, d) {
                    position = p;
                }
            }
            assert!(position.abs_diff(target) <= 32, "{position} vs {target}");
            assert!(!search.busy());
        }
    }
    #[test]
    fn shutter_recalls_best_measured_position_and_cancels_sweep() {
        let mut search = Search::default();
        let d = Detail {
            mean: 50,
            texture: 240,
            sharpness: 500,
        };
        for i in 0..4 {
            assert_eq!(search.sample(i, 0, d), None);
        }
        assert_eq!(search.sample(4, 0, d), Some(64));
        assert_eq!(
            search.sample(
                5,
                64,
                Detail {
                    sharpness: 900,
                    ..d
                }
            ),
            Some(192)
        );
        assert_eq!(search.sample(6, 192, d), Some(320));
        assert_eq!(search.interrupt(7), Some(64));
        assert!(!search.busy());
        assert_eq!(search.interrupt(8), None);
    }

    #[test]
    fn black_clip_and_gain_limits() {
        let mut isp = Isp::new();
        let (width, height) = Mode::Preview.size();
        let input = vec![0; width * height * 5 / 4];
        let mut out = vec![0; SIZE];
        assert!(!isp.dark());
        for _ in 0..150 {
            let (lines, gain) = isp.adjust(meter(Mode::Preview, &input, width * 5 / 4));
            assert!((20..=1150).contains(&lines) && gain <= 960);
        }
        isp.convert(&input, width * 5 / 4, &mut out);
        assert!(out.chunks_exact(4).all(|p| p == [128, 16, 128, 16]));
        assert!(isp.dark());
        let bright = vec![240; input.len()];
        for _ in 0..30 {
            isp.adjust(meter(Mode::Preview, &bright, width * 5 / 4));
        }
        assert!(!isp.dark());
    }
    #[test]
    fn preview_and_native_review_fill_the_same_rect() {
        // The top and bottom strips outside the viewport are bright.
        // Both the pad and the still review must exclude them, and the
        // JPEG input must retain both. The center has a 4:1 brightness
        // difference across the mode switch before compensation.
        let mut isp = Isp::new();
        isp.balance = [1.; 3];
        let mut out = vec![0; SIZE];
        let mut photo = vec![0; PHOTO];
        for mode in [Mode::Preview, Mode::Native] {
            let (width, height) = mode.size();
            let stride = (width * 5 / 4).next_multiple_of(16);
            let mut data = vec![255; stride * height];
            let (origin, rows) = viewport(mode);
            assert!((width * 480).abs_diff(rows * 848) < 2 * 848);
            for (y, row) in data.chunks_exact_mut(stride).enumerate() {
                for (x, group) in row[..width * 5 / 4].chunks_exact_mut(5).enumerate() {
                    let shade = if !(origin..origin + rows).contains(&y) {
                        255
                    } else if (x * 4 < width / 2) == (y < height / 2) {
                        if mode == Mode::Preview { 56 } else { 26 }
                    } else if mode == Mode::Preview {
                        72
                    } else {
                        30
                    };
                    group[..4].fill(shade);
                    group[4] = 0;
                }
            }
            if mode == Mode::Preview {
                isp.adjust(meter(mode, &data, stride));
                isp.convert(&data, stride, &mut out);
            } else {
                let before = isp.exposure();
                isp.capture(&data, stride, false, &mut photo, &mut out);
                assert_eq!(isp.exposure(), before);
                assert_eq!((photo[1], photo[PHOTO - 1]), (234, 234));
            }
            for (y, row) in out.chunks_exact(OUTPUT_ROW).enumerate() {
                for (x, p) in row.chunks_exact(2).enumerate() {
                    let yval = p[1];
                    assert!((90..=130).contains(&yval), "{x} {y} {yval}");
                    if x.abs_diff(OUTPUT_WIDTH / 2) > 1 && y.abs_diff(OUTPUT_HEIGHT / 2) > 2 {
                        let dark = (x < OUTPUT_WIDTH / 2) == (y < OUTPUT_HEIGHT / 2);
                        assert_eq!(yval < 108, dark, "{x} {y} {yval}");
                    }
                }
            }
        }
    }

    #[test]
    fn skip_empty_dma_confirm_drop_and_follow_real_darkness() {
        let (w, h) = Mode::Preview.size();
        let stride = (w * 5 / 4).next_multiple_of(16);
        let flat = |v| meter(Mode::Preview, &vec![v; stride * h], stride);
        let empty = flat(0);
        let night = flat(16);
        let day = flat(66);
        let mut filter = Preview::default();
        assert!(filter.accept(night));
        assert!(filter.accept(day));
        assert!(!filter.accept(empty));
        assert!(!filter.accept(night));
        assert!(filter.accept(day));
        assert!(!filter.accept(night));
        assert!(filter.accept(night));
        assert_eq!(filter.skipped, 3);
        let mut isp = Isp::new();
        for _ in 0..10 {
            isp.adjust(night);
        }
        assert_eq!(isp.exposure(), (1150, 960));
        for _ in 0..16 {
            isp.adjust(flat(255));
        }
        assert_eq!(isp.exposure(), (20, 0));
    }

    #[test]
    fn exposure_converges_without_pumping_across_a_light_change() {
        let mut isp = Isp::new();
        for target in [15000, 130, 4200, 600] {
            let mut settled = false;
            for _ in 0..14 {
                let old = isp.level;
                let mean = (old * 50 / target).min(239);
                isp.adjust(Meter {
                    mean,
                    sums: [mean; 3],
                    signal: true,
                });
                assert!((old / 2..=old * 2).contains(&isp.level));
                if settled {
                    assert_eq!(isp.level, old);
                }
                settled = (41..=61).contains(&mean);
            }
            assert!(settled);
        }
    }
    #[test]
    fn flash_preserves_ambient_light_with_limited_gain() {
        let mut isp = Isp::new();
        for (level, expected) in [
            (20, (20, 0)),
            (250, (135, 0)),
            (540, (135, 512)),
            (1150, (135, 768)),
            (18400, (135, 768)),
        ] {
            isp.level = level;
            let live = isp.exposure();
            assert_eq!(isp.flash_exposure(), expected);
            assert_eq!(isp.exposure(), live);
        }
    }

    #[test]
    fn high_gain_limits_black_noise_without_lowering_midtones() {
        let mut isp = Isp::new();
        isp.curve(1., 4 * 1150);
        let regular = isp.lut;
        isp.curve(1., 16 * 1150);
        for (low, high) in regular.iter().zip(&isp.lut) {
            assert!(high.is_sorted());
            assert_eq!(&low[112..], &high[112..]);
            assert_eq!(high[64], 0);
            assert!(0 < high[68] && high[68] < low[68]);
        }
        let dark = Meter {
            mean: 0,
            sums: [0; 3],
            signal: true,
        };
        isp.level = 18400;
        assert_eq!(isp.still(dark, false).lut, isp.lut);
        assert_eq!(isp.still(dark, true).lut, regular);
    }

    #[test]
    fn still_tone_limits_and_flash_isolation() {
        let mut isp = Isp::new();
        let read = |mean| Meter {
            mean,
            sums: [mean; 3],
            signal: true,
        };
        isp.adjust(read(50));
        let snapshot = isp.lut;
        for flash in [false, true] {
            for mean in [0, 1, 2, 3, 15, 50, 239] {
                let still = isp.still(read(mean), flash);
                let curve = &still.lut[1];
                assert!(curve.is_sorted());
                assert_eq!((curve[64], curve[1023]), (0, 255));
                if mean < 3 || mean >= 50 {
                    assert_eq!(curve, &snapshot[1]);
                } else {
                    assert!(curve[128] > snapshot[1][128]);
                }
            }
        }
        assert_eq!(isp.lut, snapshot);
    }

    #[test]
    #[should_panic]
    fn reject_binned_photo() {
        let (w, h) = Mode::Preview.size();
        Isp::new().photo(&vec![0; w * h * 5 / 4], w * 5 / 4, &mut vec![0; PHOTO]);
    }

    #[test]
    fn native_sites_low_pairs_padding_and_borders() {
        let mut isp = Isp::new();
        let stride = WIDTH * 5 / 4 + 32;
        let mut input = vec![0; stride * HEIGHT];
        for row in input.chunks_exact_mut(stride) {
            for cell in row[..WIDTH * 5 / 4].chunks_exact_mut(5) {
                cell.copy_from_slice(&[16, 16, 16, 16, 0]);
            }
            row[WIDTH * 5 / 4..].fill(255);
        }
        // A green sample at the right of a red site, and two low
        // bits on another site. A 2x2 collapse would lose this detail.
        input[1] = 255;
        input[4] = 3 << 6;
        input[(HEIGHT - 1) * stride + WIDTH * 5 / 4 - 2] = 255;
        isp.adjust(meter(Mode::Preview, &input, stride));
        let mut out = vec![0; PHOTO];
        isp.photo(&input, stride, &mut out);
        assert!(out[3] > out[1] && out[3] > 120);
        assert!(out[7] > 16 && out[7] < 32);
        assert_eq!(&out[12..16], &[128, 16, 128, 16]);
        assert!(out[PHOTO - 1] > 16);
        assert_eq!(&out[WIDTH * 2 - 4..WIDTH * 2], &[128, 16, 128, 16]);
    }
}
