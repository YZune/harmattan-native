// SPDX-License-Identifier: GPL-2.0-or-later
//! Client pack and unpack rows. Only the gaps between rows count toward
//! record length. Never read or overwrite padding in application memory.
use super::packet::MAX_DATA;

pub const PACK: u32 = 0x0d05;
pub const UNPACK: u32 = 0x0cf5;

pub struct PixelStore {
    pack: u32,
    unpack: u32,
}

impl Default for PixelStore {
    fn default() -> Self {
        Self { pack: 4, unpack: 4 }
    }
}

impl PixelStore {
    // The generated call still forwards invalid changes to Mesa so that
    // glGetError observes them in order. Keep the last accepted stride.
    pub fn set(&mut self, name: u32, value: u32) {
        if fgl_alignment(value) {
            match name {
                PACK => self.pack = value,
                UNPACK => self.unpack = value,
                _ => {}
            }
        }
    }

    pub fn alignment(&self, name: u32) -> u32 {
        match name {
            PACK => self.pack,
            UNPACK => self.unpack,
            _ => 4,
        }
    }
}

#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Rows {
    pub row: u32,
    pub stride: u32,
    pub bytes: i32,
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_alignment(n: u32) -> bool {
    matches!(n, 1 | 2 | 4 | 8)
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_rows(
    width: u32,
    height: u32,
    format: u32,
    kind: u32,
    alignment: u32,
) -> Rows {
    const INVALID: Rows = Rows {
        row: 0,
        stride: 0,
        bytes: -1,
    };
    if width > 4096 || height > 4096 || !fgl_alignment(alignment) {
        return INVALID;
    }
    let pixel = match (kind, format) {
        (0x1401, 0x1908 | 0x80e1) => 4,
        (0x1401, 0x1907) => 3,
        (0x1401, 0x190a) | (0x8033 | 0x8034 | 0x8363, _) => 2,
        (0x1401, 0x1906 | 0x1909) => 1,
        _ => return INVALID,
    };
    let row = pixel * width;
    let stride = row.next_multiple_of(alignment);
    let bytes = if height == 0 {
        0
    } else {
        stride * (height - 1) + row
    };
    Rows {
        row,
        stride,
        bytes: bytes as i32,
    }
}

/// # Safety
/// For a nonempty plan from fgl_rows, src and dst cover the declared byte span,
/// do not overlap, and are readable and writable respectively.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_copy_pixels(dst: *mut u8, src: *const u8, rows: Rows) {
    if rows.bytes <= 0 {
        return;
    }
    let bytes = rows.bytes as usize;
    let width = rows.row as usize;
    let stride = rows.stride as usize;
    if width == stride {
        // SAFETY: all bytes in this range are pixel data.
        unsafe { src.copy_to_nonoverlapping(dst, bytes) };
    } else if width > 0 && width < stride && width <= bytes {
        for i in (0..=bytes - width).step_by(stride) {
            // SAFETY: the last copied row ends within the supplied span.
            unsafe { src.add(i).copy_to_nonoverlapping(dst.add(i), width) };
        }
    }
}

/// # Safety
/// src and dst are disjoint, tightly packed X and GLES rows of the
/// specified size. Both are valid for width * height 32-bit pixels.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_texture(
    dst: *mut u32,
    src: *const u32,
    width: u32,
    height: u32,
    opaque: bool,
) -> bool {
    let rows = fgl_rows(width, height, 0x1908, 0x1401, 4);
    if !(1..=MAX_DATA as i32).contains(&rows.bytes) || src.is_null() || dst.is_null() {
        return false;
    }
    let mask = if opaque { 0xff000000 } else { 0 };
    for i in 0..(rows.bytes as usize / 4) {
        // SAFETY: both ranges contain this pixel. X scanline order is unchanged.
        unsafe {
            let v = src.add(i).read_unaligned();
            let rgba = mask | (v & 0xff00ff00) | (v & 255) << 16 | (v >> 16) & 255;
            dst.add(i).write_unaligned(rgba);
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packing_adds_only_intermediate_padding() {
        for alignment in [1, 2, 4, 8] {
            for width in 0..=32 {
                let plan = fgl_rows(width, 3, 0x1907, 0x1401, alignment);
                assert_eq!(plan.row, width * 3);
                assert_eq!(plan.stride % alignment, 0);
                assert_eq!(plan.bytes as u32, 2 * plan.stride + plan.row);
                assert_eq!(fgl_rows(width, 0, 0x1907, 0x1401, alignment).bytes, 0);
            }
        }
        for bad in [0, 3, 16, u32::MAX] {
            assert_eq!(fgl_rows(3, 2, 0x1907, 0x1401, bad).bytes, -1);
        }
        assert_eq!(fgl_rows(4096, 4096, 0x1908, 0x1401, 8).bytes, 67108864);
        assert_eq!(fgl_rows(4097, 1, 0x1908, 0x1401, 4).bytes, -1);
    }
}
