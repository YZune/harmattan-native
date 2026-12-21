// SPDX-License-Identifier: GPL-2.0-or-later
//! ARM32 packet placement. Padding belongs to the batch, never the payload.
use super::draw::VECTOR;
use core::ptr;

pub const BATCH: u32 = 8 * 1024 * 1024;
pub const HEADER: u32 = 48;
pub const MAX_DATA: u32 = BATCH - HEADER;

#[derive(Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Record {
    pub offset: u32,
    pub end: u32,
}

pub fn record(used: u32, bytes: u32) -> Option<Record> {
    if used > BATCH || !used.is_multiple_of(4) || bytes > MAX_DATA {
        return None;
    }
    let size = HEADER + bytes.next_multiple_of(4);
    let offset = if size <= BATCH - used { used } else { 0 };
    Some(Record {
        offset,
        end: offset + size,
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn fgl_record(used: u32, bytes: u32) -> Record {
    record(used, bytes).unwrap_or_default()
}

// A vector has one to sixteen words per item. Shader binaries add a
// byte payload after the shader identifiers.
#[unsafe(no_mangle)]
pub extern "C" fn fgl_payload(count: u32, words: u32, tail: u32) -> i32 {
    if count > VECTOR || !(1..=16).contains(&words) || tail > MAX_DATA {
        return -1;
    }
    let total = count * words * 4 + tail;
    if total <= MAX_DATA { total as i32 } else { -1 }
}

/// # Safety
/// src contains a NUL or at least limit readable bytes. Return the
/// bounded size including the terminator, or zero for an oversized name.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_string_bytes(src: *const u8, limit: u32) -> u32 {
    if src.is_null() {
        return 0;
    }
    for i in 0..limit.min(VECTOR) {
        // SAFETY: stop at the terminator, before reading any later byte.
        if unsafe { src.add(i as usize).read() } == 0 {
            return i + 1;
        }
    }
    0
}

/// # Safety
/// The entry point supplies count pointers, optional signed lengths and
/// VECTOR writable bytes. Each input covers its explicit length or ends
/// in a NUL. Inputs and output do not overlap.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_shader_source(
    count: u32,
    strings: *const *const u8,
    lengths: *const i32,
    out: *mut u8,
) -> u32 {
    if count > 512 || (count != 0 && strings.is_null()) {
        return 0;
    }
    let mut size = 0;
    for i in 0..count as usize {
        // SAFETY: i is a valid index in both caller-supplied arrays.
        let src = unsafe { strings.add(i).read() };
        let len = if lengths.is_null() {
            -1
        } else {
            unsafe { lengths.add(i).read() }
        };
        if src.is_null() && len != 0 {
            return 0;
        }
        let available = VECTOR as usize - size;
        let n = if len < 0 {
            // SAFETY: negative lengths specify NUL-terminated strings.
            let bytes = unsafe { fgl_string_bytes(src, available as u32) };
            if bytes == 0 {
                return 0;
            }
            bytes as usize - 1
        } else {
            len as usize
        };
        if n >= available {
            return 0;
        }
        if n > 0 {
            // SAFETY: the range fits, leaving one byte for the terminator.
            unsafe { ptr::copy_nonoverlapping(src, out.add(size), n) };
            size += n;
        }
    }
    // SAFETY: size is strictly less than VECTOR, including for an empty list.
    unsafe { out.add(size).write(0) };
    size as u32 + 1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn placement_uses_the_padded_size_and_never_splits_a_record() {
        for n in 0..=128 {
            let size = HEADER + ((n + 3) & !3);
            for used in [0, 4, BATCH - size, BATCH - size + 4, BATCH] {
                let offset = if used + size <= BATCH { used } else { 0 };
                assert_eq!(
                    record(used, n),
                    Some(Record {
                        offset,
                        end: offset + size
                    })
                );
            }
        }
        for (used, n) in [(1, 0), (BATCH + 4, 0), (0, MAX_DATA + 1), (4, u32::MAX)] {
            assert_eq!(fgl_record(used, n), Record::default());
        }
    }

    #[test]
    fn count_width_and_binary_tail_are_checked_before_addition() {
        assert_eq!(fgl_payload(0, 1, MAX_DATA), MAX_DATA as i32);
        for width in 1..=16 {
            let bytes = VECTOR * width * 4;
            assert_eq!(fgl_payload(VECTOR, width, 0), bytes as i32);
            assert_eq!(
                fgl_payload(VECTOR, width, MAX_DATA - bytes),
                MAX_DATA as i32
            );
            assert_eq!(fgl_payload(VECTOR, width, MAX_DATA - bytes + 1), -1);
        }
        for (count, width, tail) in [(VECTOR + 1, 1, 0), (1, 17, 0), (0, 0, 0), (0, 1, u32::MAX)] {
            assert_eq!(fgl_payload(count, width, tail), -1);
        }
    }
}
