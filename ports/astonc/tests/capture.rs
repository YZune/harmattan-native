// SPDX-License-Identifier: GPL-2.0-only
//! Only the sensor-free replay can retain a sequence of original XRGB
//! frames. Copy after the active page passed its pixel check. Defer USB
//! output and encoding until the gesture and its animation have finished.
#![forbid(unsafe_code)]

use crate::xroot::{BYTES, windows::Swap};

// A 700 ms stroke plus the release animation can exceed 64 flips on
// FD740. Keep consecutive pages, including both stationary endpoints.
const LIMIT: usize = if cfg!(adreno) { 96 } else { 64 };
const CHUNK: usize = 480 * 4;
const _: () = assert!(BYTES == CHUNK * 854);

// Each little-endian u16 is a count of XRGB words (low 14 bits)
// followed by literal words, one repeated word, or no data for an
// unchanged span of the preceding page. No transforms on pixel values.
const RUN: u16 = 0x4000;
const COPY: u16 = 0x8000;
const MAX: usize = 0x3fff;

fn encode(frame: &[u8], previous: &[u8]) -> Vec<u8> {
    let (pixels, rest) = frame.as_chunks::<4>();
    let (old, _) = previous.as_chunks::<4>();
    assert!(rest.is_empty() && (old.is_empty() || old.len() == pixels.len()));
    let mut out = Vec::new();
    let mut pos = 0;
    let mut literals = 0;
    while pos < pixels.len() {
        let end = (pos + MAX).min(pixels.len());
        let mut next = pos + 1;
        let unchanged = old.get(pos) == Some(&pixels[pos]);
        while next < end && pixels[next] == if unchanged { old[next] } else { pixels[pos] } {
            next += 1;
        }
        // Avoid spending a second span header on a single literal.
        if next == pos + 1 {
            pos = next;
            if pos < pixels.len() && pos - literals < MAX {
                continue;
            }
        }
        if pos > literals {
            out.extend_from_slice(&((pos - literals) as u16).to_le_bytes());
            out.extend_from_slice(&frame[4 * literals..4 * pos]);
        }
        if next > pos {
            let op = if unchanged { COPY } else { RUN };
            out.extend_from_slice(&(op | (next - pos) as u16).to_le_bytes());
            if !unchanged {
                out.extend_from_slice(&pixels[pos]);
            }
        }
        literals = next;
        pos = next;
    }
    out
}

pub struct Meter {
    last: std::time::Instant,
    pub stages: [u32; 5],
}

impl Meter {
    pub fn new() -> Self {
        Self {
            last: std::time::Instant::now(),
            stages: [0; 5],
        }
    }
    // X read, comparison and setup, rotation and scaling, flip, readback.
    pub fn mark(&mut self, stage: usize) {
        let now = std::time::Instant::now();
        self.stages[stage] = now.duration_since(self.last).as_micros() as u32;
        self.last = now;
    }
}

pub struct Page {
    pub stages: [u32; 5],
    pub number: u32,
    pub at: u64,
    pub hash: u64,
    pub swap: Swap,
    pub moving: bool,
}

#[derive(Default)]
pub struct Capture(Vec<(Page, Vec<u8>)>);

impl Capture {
    pub fn record(&mut self, page: Page, root: &[u8]) -> Result<(), (u8, i32)> {
        if let Some((prev, _)) = self.0.last() {
            if page.number == prev.number {
                return Ok(());
            }
            if page.number != prev.number + 1 || page.at <= prev.at {
                return Err((11, 1));
            }
        }
        if self.0.len() >= LIMIT || root.len() != BYTES || page.at == 0 {
            return Err((11, 2));
        }
        let same = self.0.last().is_some_and(|(p, _)| p.hash == page.hash)
            && self
                .0
                .iter()
                .rev()
                .find(|(_, b)| !b.is_empty())
                .is_some_and(|(_, b)| b == root);
        self.0
            .push((page, if same { Vec::new() } else { root.to_vec() }));
        Ok(())
    }

    pub fn send(&self, tag: &str, mut write: impl FnMut(&str, &[u8]) -> bool) -> bool {
        let mut previous: &[u8] = &[];
        for (i, (page, root)) in self.0.iter().enumerate() {
            let data = if root.is_empty() {
                Vec::new()
            } else {
                let data = encode(root, previous);
                previous = root;
                data
            };
            let s = page.swap;
            let [read, ready, paint, flip, verify] = page.stages;
            let head = format!(
                "ASTONC-PAGE {tag} {i} {} {} {:016x} {} {} {} {} {} {} {} {read} {ready} {paint} {flip} {verify} {}",
                page.number,
                page.at,
                page.hash,
                s.number,
                s.us,
                s.dx,
                s.grid,
                s.sum,
                page.moving as u8,
                root.is_empty() as u8,
                data.len(),
            );
            if !write(&head, &[]) {
                return false;
            }
            for (j, bytes) in data.chunks(CHUNK).enumerate() {
                if !write(&format!("ASTONC-X {tag} {i} {j} "), bytes) {
                    return false;
                }
            }
        }
        !self.0.is_empty()
    }
}

#[test]
fn never_truncate_a_replay_to_make_it_fit() {
    let mut capture = Capture::default();
    let frame = vec![0; BYTES];
    let page = |number| Page {
        number,
        at: number as u64,
        stages: [0; 5],
        hash: 1,
        swap: Swap::default(),
        moving: false,
    };
    for i in 1..=LIMIT as u32 {
        capture.record(page(i), &frame).unwrap();
    }
    assert_eq!(capture.record(page(LIMIT as u32 + 1), &frame), Err((11, 2)));
    assert_eq!(capture.0.len(), LIMIT);
}

#[test]
fn only_consecutive_pages_can_reuse_identical_bytes() {
    let page = |n, t| Page {
        number: n,
        stages: [0; 5],
        at: t,
        hash: 1234,
        swap: Swap::default(),
        moving: false,
    };
    let mut c = Capture::default();
    let mut frame = vec![3; BYTES];
    assert!(c.record(page(3, 9), &[]).is_err());
    c.record(page(3, 9), &frame).unwrap();
    c.record(page(3, 9), &frame).unwrap();
    c.record(page(4, 12), &frame).unwrap();
    assert!(c.record(page(6, 15), &frame).is_err());
    assert!(c.record(page(5, 12), &frame).is_err());
    frame[207] = 5;
    c.record(page(5, 15), &frame).unwrap();
    let mut sizes = vec![];
    assert!(c.send("run", |head, part| {
        if head.starts_with("ASTONC-PAGE ") {
            sizes.push(0);
        }
        *sizes.last_mut().unwrap() += part.len();
        true
    }));
    assert_eq!(
        sizes,
        [
            6 * (BYTES / 4).div_ceil(MAX),
            0,
            2 + 6 + 2 * (BYTES / 4 - 52).div_ceil(MAX)
        ]
    );
    assert!(!c.send("run", |_, _| false));
}

#[test]
fn span_boundaries_are_in_whole_pixels() {
    let data = [1, 2, 2, 3, 4, 5].map(u32::to_le_bytes);
    let old = [0, 0, 0, 3, 4, 0].map(u32::to_le_bytes);
    assert_eq!(
        encode(data.as_flattened(), old.as_flattened()),
        [
            1, 0, 1, 0, 0, 0, 2, 64, 2, 0, 0, 0, 2, 128, 1, 0, 5, 0, 0, 0
        ]
    );
    let raw: Vec<u8> = (0..=MAX as u32).flat_map(u32::to_le_bytes).collect();
    let packed = encode(&raw, &[]);
    assert_eq!(&packed[..2], &(MAX as u16).to_le_bytes());
    assert_eq!(&packed[2..2 + MAX * 4], &raw[..MAX * 4]);
    assert_eq!(&packed[2 + MAX * 4..], &[1, 0, 255, 63, 0, 0]);
}
