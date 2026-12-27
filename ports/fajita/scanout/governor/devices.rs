// SPDX-License-Identifier: GPL-2.0-or-later
//! Parse Linux devfreq and cpuidle records before their buffers are reused.
#![forbid(unsafe_code)]

use super::BufWriter;
use super::boost::{parse_u64_prefix, pick_gpu_freq};
use core::fmt::{self, Write};
use core::mem::MaybeUninit;

pub fn is_gpu(link: &[u8]) -> bool {
    link.rsplit(|&b| b == b'/')
        .next()
        .is_some_and(|name| name.windows(3).any(|w| w == b"gpu"))
}

fn space(b: u8) -> bool {
    b.is_ascii_whitespace() || b == 0x0b
}

fn decimal(bytes: &[u8]) -> Option<u64> {
    let start = bytes.iter().position(|&b| !space(b))?;
    let (n, rest) = parse_u64_prefix(&bytes[start..])?;
    rest.iter().all(|&b| space(b)).then_some(n)
}

#[repr(C)]
pub struct GpuFrequencies {
    original: [MaybeUninit<u8>; 32],
    boosted: [MaybeUninit<u8>; 32],
}

impl GpuFrequencies {
    pub fn configure(&mut self, min: &[u8], avail: &[u8], max: &[u8]) -> bool {
        // Do not raise a floor we cannot later restore from a valid reading.
        let (Some(original), Some(ceiling)) = (decimal(min), decimal(max)) else {
            return false;
        };
        let picked = pick_gpu_freq(avail, ceiling);
        if picked <= original {
            return false;
        }
        for (buf, value) in [(&mut self.original, original), (&mut self.boosted, picked)] {
            let mut out = BufWriter::new(buf);
            if write!(out, "{value}").is_err() || out.finish() >= buf.len() {
                return false;
            }
        }
        true
    }
}

fn token(bytes: &[u8]) -> Option<&str> {
    let field = bytes.split(|&b| b == 0 || space(b)).next()?;
    core::str::from_utf8(field).ok()
}

pub fn format_idle(
    out: &mut BufWriter<'_>,
    mut read: impl FnMut(u32, &mut [u8], &mut [u8]) -> bool,
) -> fmt::Result {
    for index in 0..8 {
        if out.buf.len() - out.written <= 8 {
            break;
        }
        let (mut name, mut latency) = ([0; 32], [0; 32]);
        if !read(index, &mut name, &mut latency) {
            break;
        }
        let (Some(label), Some(delay)) = (token(&name), token(&latency)) else {
            break;
        };
        let separator = if index == 0 { "" } else { "," };
        write!(out, "{separator}{label}:{delay}")?;
    }
    if out.written == 0 {
        out.write_str("-")?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gpu_uses_only_the_link_basename_and_restorable_numeric_limits() {
        assert!(is_gpu(b"../../../devices/platform/5000000.gpu"));
        assert!(is_gpu(b"gpu"));
        assert!(!is_gpu(b"gpu/other"));
        assert!(!is_gpu(b"gpu/"));
        assert!(!is_gpu(b"GPU"));
        let mut rates = GpuFrequencies {
            original: [MaybeUninit::uninit(); 32],
            boosted: [MaybeUninit::uninit(); 32],
        };
        for invalid in [
            b"".as_slice(),
            b"x",
            b"0 MHz",
            b"-1",
            b"18446744073709551616",
        ] {
            assert!(!rates.configure(invalid, b"600", b"900"));
            assert!(!rates.configure(b"0", b"600", invalid));
        }
        assert!(rates.configure(b"0\n", b"300 600", b" 900\r\n"));
        assert!(!rates.configure(b"300", b"200 500", b"900"));
        assert!(!rates.configure(b"650", b"400 600 800", b"700"));
        assert!(!rates.configure(b"600", b"400 600 800", b"600"));
        assert!(!rates.configure(b"100", b"400 600x 800", b"700"));
    }

    #[test]
    fn idle_stops_on_first_missing_state_or_short_buffer() {
        for (capacity, missing, calls) in [(64, 8, 8), (64, 3, 4), (8, 8, 0), (9, 8, 1)] {
            let mut dst = [MaybeUninit::uninit(); 64];
            let mut writer = BufWriter::new(&mut dst[..capacity]);
            let mut seen = 0;
            format_idle(&mut writer, |i, name, delay| {
                seen += 1;
                name[..4].copy_from_slice(b"WFI\n");
                delay[..2].copy_from_slice(b"1 ");
                i < missing
            })
            .unwrap();
            assert_eq!(seen, calls);
        }
    }
}
