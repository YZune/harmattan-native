// SPDX-License-Identifier: GPL-2.0-or-later
//! Resolve an application location to a single GLES2 uniform element.
//! Locations belong to the linked program. Never infer a stride or cache them.
#![forbid(unsafe_code)]

use crate::objects::Error;
use alloc::vec::Vec;
use core::ffi::CStr;

const MAX_NAME: usize = 65536;
const MAX_DIMENSIONS: usize = 8;
const MAX_COMBINATIONS: u32 = 4096;

#[repr(C)]
pub struct Active {
    pub length: i32,
    pub size: i32,
    pub kind: u32,
}

fn components(kind: u32) -> Result<u32, Error> {
    match kind {
        0x1406 | 0x1404 | 0x8b56 | 0x8b5e | 0x8b60 => Ok(1), // float, int, bool, samplers
        0x8b50 | 0x8b53 | 0x8b57 => Ok(2),
        0x8b51 | 0x8b54 | 0x8b58 => Ok(3),
        0x8b52 | 0x8b55 | 0x8b59 | 0x8b5a => Ok(4), // vec4 and mat2
        0x8b5b => Ok(9),
        0x8b5c => Ok(16),
        _ => Err(Error::Invalid),
    }
}

fn subscript(out: &mut Vec<u8>, mut index: u32) {
    out.push(b'[');
    let start = out.len();
    loop {
        out.push(b'0' + (index % 10) as u8);
        index /= 10;
        if index == 0 {
            break;
        }
    }
    out[start..].reverse();
    out.push(b']');
}

fn matches(
    name: &CStr,
    size: u32,
    candidate: &mut Vec<u8>,
    fail_candidate: bool,
    mut found: impl FnMut(&CStr) -> bool,
) -> Result<bool, Error> {
    if size == 1 && found(name) {
        return Ok(true);
    }
    let bytes = name.to_bytes();
    let mut offsets = [0; MAX_DIMENSIONS];
    let mut count = 0;
    let mut last = None;
    for (i, token) in bytes.windows(3).enumerate() {
        if token == b"[0]" {
            if count < offsets.len() {
                offsets[count] = i;
                count += 1;
            }
            last = Some(i);
        }
    }
    if size == 1 && last.is_none() {
        return Ok(false);
    }

    // One reusable, fallibly grown buffer per query. Up to eight [0] tokens
    // can grow to [65535], or one implicit subscript can be appended.
    if fail_candidate {
        return Err(Error::NoMemory);
    }
    candidate.clear();
    candidate
        .try_reserve_exact(bytes.len() + MAX_DIMENSIONS * 4 + 1)
        .map_err(|_| Error::NoMemory)?;
    let mut search = |positions: &[usize], combinations: u32| {
        for mut number in 0..combinations {
            candidate.clear();
            let mut start = 0;
            for &pos in positions {
                candidate.extend_from_slice(&bytes[start..pos]);
                if size > 1 {
                    subscript(candidate, number % size);
                    number /= size;
                }
                start = pos + 3;
            }
            candidate.extend_from_slice(&bytes[start..]);
            if positions.is_empty() {
                subscript(candidate, number);
            }
            candidate.push(0);
            if found(CStr::from_bytes_with_nul(candidate).map_err(|_| Error::Invalid)?) {
                return Ok(true);
            }
        }
        Ok(false)
    };
    let Some(last) = last else {
        // Some drivers report the base name without [0].
        return search(&[], size);
    };
    if size > 1 && count > 1 {
        // Structure and member arrays can both be indexed. Keep the original
        // bounded search, falling back to the outer and inner dimensions.
        if let Some(total) = size
            .checked_pow(count as u32)
            .filter(|&n| n <= MAX_COMBINATIONS)
        {
            if search(&offsets[..count], total)? {
                return Ok(true);
            }
            if last == offsets[count - 1] {
                return Ok(false);
            }
            return search(&[last], size);
        }
    }
    if search(&offsets[..1], size)? {
        return Ok(true);
    }
    if size > 1 && last != offsets[0] {
        return search(&[last], size);
    }
    Ok(false)
}

/// Only a match sets a reply length. A missing location still goes to Mesa
/// for its GL error, with no data returned to the caller.
pub fn words(
    location: i32,
    count: i32,
    max_length: i32,
    mut active: impl FnMut(u32, &mut [u8]) -> Active,
    mut resolve: impl FnMut(&CStr) -> i32,
    fail_candidate: bool,
) -> Result<Option<u32>, Error> {
    if location < 0 {
        return Ok(None);
    }
    if !(0..=1024).contains(&count) || !(0..=65534).contains(&max_length) {
        return Err(Error::Invalid);
    }
    let mut name = Vec::new();
    let mut candidate = Vec::new();
    let mut capacity = (max_length as usize + 2).max(128);
    for index in 0..count as u32 {
        let mut read = |capacity: usize| {
            if name.len() < capacity {
                name.try_reserve_exact(capacity - name.len())
                    .map_err(|_| Error::NoMemory)?;
                name.resize(capacity, 0);
            }
            let info = active(index, &mut name);
            let length = usize::try_from(info.length).map_err(|_| Error::Invalid)?;
            Ok::<_, Error>((info, length))
        };
        let (mut info, mut length) = read(capacity)?;
        if length >= capacity && length < MAX_NAME {
            capacity = (length + 2).min(MAX_NAME);
            (info, length) = read(capacity)?;
        }
        if length == 0 || length >= capacity {
            return Err(Error::Invalid);
        }
        let width = components(info.kind)?;
        if info.size < 1 || info.size as u32 > 65536 / width {
            return Err(Error::Invalid);
        }
        name[length] = 0;
        let key = CStr::from_bytes_with_nul(&name[..=length]).map_err(|_| Error::Invalid)?;
        if matches(key, info.size as u32, &mut candidate, fail_candidate, |s| {
            resolve(s) == location
        })? {
            return Ok(Some(width));
        }
    }
    Ok(None)
}
