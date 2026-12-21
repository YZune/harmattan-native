// SPDX-License-Identifier: GPL-2.0-or-later
//! Decode only the worker's completed reply. No application output is
//! written until the full record and the caller's capacity agree.
use super::draw::VECTOR;

pub const CAPACITY: u32 = 854 * 480 * 4;
const EXACT: u32 = 0;
const WORDS: u32 = 1;
const ACTIVE: u32 = 2;
const LOG: u32 = 3;
const STRING: u32 = 4;
const OPTIONAL_WORD: u32 = 5;

#[repr(C)]
#[derive(Default, Debug, PartialEq, Eq)]
pub struct Reply {
    pub status: u32, // 0 invalid, 1 GL failure without data, 2 complete
    pub bytes: u32,
    pub size: i32,
    pub kind: u32,
}

pub fn decode(mode: u32, max: u32, failure: u32, data: &[u8]) -> Option<Reply> {
    let n = u32::try_from(data.len()).ok()?;
    if n > CAPACITY {
        return None;
    }
    if n == 0 && (failure != 0 || mode == OPTIONAL_WORD) {
        return Some(Reply {
            status: 1,
            ..Reply::default()
        });
    }
    let mut reply = Reply {
        status: 2,
        bytes: n,
        ..Reply::default()
    };
    match mode {
        EXACT if n == max => {}
        WORDS if n.is_multiple_of(4) && n / 4 <= max && max <= VECTOR => {}
        ACTIVE if (13..=4108).contains(&n) && max <= 4096 && data.last() == Some(&0) => {
            let word = |i| u32::from_le_bytes(data[i..i + 4].try_into().unwrap());
            let len = word(0);
            if len != n - 13 || len > max.saturating_sub(1) {
                return None;
            }
            reply.bytes = len;
            reply.size = word(4) as i32;
            reply.kind = word(8);
        }
        LOG if max <= VECTOR && n <= max.saturating_sub(1) => {}
        STRING if n <= VECTOR && data.last() == Some(&0) => {}
        OPTIONAL_WORD if n == 4 => {}
        _ => return None,
    }
    Some(reply)
}

/// # Safety
/// The client owns the shared mapping until its next submit. For a
/// nonempty reply within capacity, data contains length readable bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn fgl_reply(
    mode: u32,
    max: u32,
    failure: u32,
    length: u32,
    data: *const u8,
) -> Reply {
    let bytes = if length == 0 {
        &[]
    } else if length <= CAPACITY && !data.is_null() {
        // SAFETY: bounded reply in an acknowledged batch, borrowed only here.
        unsafe { core::slice::from_raw_parts(data, length as usize) }
    } else {
        return Reply::default();
    };
    decode(mode, max, failure, bytes).unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn failed_replies_leave_every_output_untouched() {
        for mode in [EXACT, WORDS, ACTIVE, LOG, STRING, OPTIONAL_WORD] {
            assert_eq!(
                decode(mode, 4, 0x0505, &[]),
                Some(Reply {
                    status: 1,
                    ..Reply::default()
                })
            );
        }
        assert!(decode(EXACT, 4, 0, &[]).is_none());
        assert_eq!(decode(OPTIONAL_WORD, 4, 0, &[]).unwrap().status, 1);
        assert_eq!(decode(WORDS, 4, 0, &[]).unwrap().status, 2);
    }

    #[test]
    fn words_and_logs_use_different_units_and_terminators() {
        for n in 0..=24 {
            let bytes = &[0u8; 24][..n];
            assert_eq!(
                decode(WORDS, 4, 0, bytes).is_some(),
                n <= 16 && n.is_multiple_of(4)
            );
            assert_eq!(decode(LOG, 12, 0, bytes).is_some(), n < 12);
            assert_eq!(decode(EXACT, 12, 0, bytes).is_some(), n == 12);
        }
        assert!(decode(LOG, 0, 0, &[]).is_some());
        assert!(decode(STRING, 0, 0, b"x").is_none());
        assert!(decode(STRING, 0, 0, b"x\0").is_some());
    }

    #[test]
    fn active_name_needs_a_complete_header_and_an_in_bounds_nul() {
        let mut buf = [0u8; 4108];
        buf[4..8].copy_from_slice(&77i32.to_le_bytes());
        buf[8..12].copy_from_slice(&0x8b52u32.to_le_bytes());
        for len in [0u32, 1, 31, 4095] {
            buf[..4].copy_from_slice(&len.to_le_bytes());
            let end = 13 + len as usize;
            for n in 0..end {
                assert!(decode(ACTIVE, 4096, 0, &buf[..n]).is_none());
            }
            let reply = decode(ACTIVE, len + 1, 0, &buf[..end]).unwrap();
            assert_eq!((reply.bytes, reply.size, reply.kind), (len, 77, 0x8b52));
            assert_eq!(decode(ACTIVE, len, 0, &buf[..end]).is_some(), len == 0);
            buf[end - 1] = 1;
            assert!(decode(ACTIVE, 4096, 0, &buf[..end]).is_none());
            buf[end - 1] = 0;
        }
        buf[..4].fill(255);
        assert!(decode(ACTIVE, 4096, 0, &buf).is_none());
    }
}
