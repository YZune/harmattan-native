// SPDX-License-Identifier: GPL-2.0-or-later
//! Damage in the cached source image, half-open panel rows and shader groups.
use crate::geometry::{H, HEIGHT, TOP, VIEW, WIDTH, source_y};
use crate::queue::Rows;

type Line = [u8; WIDTH as usize * 4];
type Shadow = [Line; HEIGHT as usize];
const EMPTY: Rows = Rows { begin: 0, end: 0 };
const FULL: Rows = Rows { begin: 0, end: H };

#[unsafe(no_mangle)]
pub extern "C" fn include_ink(damage: Rows, ink: Rows) -> Rows {
    damage.cover(ink)
}

#[unsafe(no_mangle)]
pub extern "C" fn row_groups(range: Rows) -> Rows {
    if range.begin >= range.end {
        return EMPTY;
    }
    // scale.comp emits eight output rows per workgroup.
    Rows {
        begin: range.begin / 8,
        end: (range.end + 7) / 8,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn row_boundary(y: i32) -> i32 {
    let (mut lo, mut hi) = (TOP, TOP + VIEW);
    while lo < hi {
        let mid = (lo + hi) / 2;
        if source_y(mid) < y {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    lo
}

// Reduce wide XORs even on unaligned X rows. A bytewise musl memcmp
// otherwise dominates a frame whose first and last changes are close.
fn same(a: &Line, b: &Line) -> bool {
    const { assert!(size_of::<Line>() % 8 == 0) }
    let words = a.as_chunks::<8>().0.iter().zip(b.as_chunks::<8>().0);
    words.fold(0, |d, (&x, &y)| {
        d | (u64::from_ne_bytes(x) ^ u64::from_ne_bytes(y))
    }) == 0
}

fn changed<'a>(
    previous: &Shadow,
    line: impl Fn(usize) -> &'a Line,
    repaint: i32,
) -> (usize, usize, Rows) {
    let (mut first, mut end) = (0, previous.len());
    if repaint == 0 {
        while first < end && same(&previous[first], line(first)) {
            first += 1;
        }
        if first == end {
            return (0, 0, EMPTY);
        }
        while end > first + 1 && same(&previous[end - 1], line(end - 1)) {
            end -= 1;
        }
    }
    let rows = if repaint != 0 {
        FULL
    } else {
        Rows {
            begin: row_boundary(first as i32),
            end: row_boundary(end as i32),
        }
    };
    (first, end, rows)
}

// Comparing two mapped inputs does not require a second write of the
// changed span. Neither input is mutated or retained by Rust.
#[unsafe(no_mangle)]
pub extern "C" fn packed_damage(previous: &Shadow, image: &Shadow, repaint: i32) -> Rows {
    changed(previous, |i| &image[i], repaint).2
}

/// # Safety
/// C lends an exclusive packed shadow and disjoint readable source lines.
/// The source may be padded or a single repeated scanline (pitch zero).
#[unsafe(no_mangle)]
pub unsafe extern "C" fn update_rows(
    previous: &mut Shadow,
    image: *const u8,
    pitch: i32,
    repaint: i32,
) -> Rows {
    // The bridge validates XImage pitch before borrowing its pixels.
    assert!(pitch == 0 || pitch >= size_of::<Line>() as i32);
    let pitch = pitch as usize;
    // SAFETY: Only index actual rows, never borrow uninitialised X padding.
    let line = |i: usize| unsafe { &*image.add(i * pitch).cast::<Line>() };
    let (first, end, rows) = changed(previous, line, repaint);
    if first == end {
        return rows;
    }
    if pitch == size_of::<Line>() {
        // SAFETY: Packed source, fully readable and disjoint from the shadow.
        let source = unsafe { &*image.cast::<Shadow>() };
        previous[first..end].copy_from_slice(&source[first..end]);
    } else {
        for (i, dest) in previous[first..end].iter_mut().enumerate() {
            *dest = *line(first + i);
        }
    }
    rows
}
