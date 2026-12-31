// SPDX-License-Identifier: GPL-2.0-or-later
//! Apps replay only. Inspect PCM while the original renderer still owns it.
//! The ABI wrapper commits this proposal only if PulseAudio accepts the write.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Meter {
    stream: u32,
    rate: u32,
    channels: u32,
    frames: u32,
    pending: u32,
    active: u32,
    reported: u32,
}

impl Meter {
    fn observe(&mut self, stream: u32, rate: u32, channels: u32, data: &[u8]) -> bool {
        if stream == u32::MAX || !matches!(channels, 1 | 2) || !(8000..=48000).contains(&rate) {
            return false;
        }
        let stride = 2 * channels as usize;
        if !data.len().is_multiple_of(stride) || data.is_empty() {
            return false;
        }
        if self.rate == 0 {
            self.stream = stream;
            self.rate = rate;
            self.channels = channels;
        }
        if (self.stream, self.rate, self.channels) != (stream, rate, channels) {
            return false;
        }
        // Match the board meter's 1024-frame blocks across arbitrarily split writes.
        let mut remaining = data;
        while !remaining.is_empty() {
            let take = remaining.len().min((1024 - self.pending as usize) * stride);
            let (part, rest) = remaining.split_at(take);
            self.active |= u32::from(part.iter().any(|&x| x != 0));
            self.pending += (take / stride) as u32;
            if self.pending == 1024 {
                self.frames += self.active * 1024;
                self.pending = 0;
                self.active = 0;
            }
            remaining = rest;
        }
        if self.frames >= self.reported + 48000 && self.reported < 480000 {
            self.reported = self.frames;
            return true;
        }
        false
    }
}

/// # Safety
/// The caller provides a copy of its private zero-initialized meter and
/// the readable S16LE buffer for this call. Neither pointer is retained.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn player_pcm_observe(
    meter: &mut Meter,
    stream: u32,
    rate: u32,
    channels: u32,
    data: *const u8,
    len: usize,
) -> bool {
    if data.is_null() || len > isize::MAX as usize {
        return false;
    }
    meter.observe(stream, rate, channels, unsafe {
        core::slice::from_raw_parts(data, len)
    })
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    unsafe extern "C" {
        fn abort() -> !;
    }
    unsafe { abort() }
}

#[test]
fn fragmented_stereo_silence_and_rejected_writes() {
    let mut m = Meter::default();
    assert!(!m.observe(8, 44100, 2, &[0; 4096]));
    assert_eq!(m.frames, 0);
    for _ in 0..46 {
        assert!(!m.observe(8, 44100, 2, &[0; 4092]));
        assert!(!m.observe(8, 44100, 2, &[0, 0, 1, 0]));
    }
    for (id, rate, channels) in [(9, 44100, 2), (8, 48000, 2), (8, 44100, 1)] {
        assert!(!m.observe(id, rate, channels, &[1; 4096]));
    }
    assert!(!m.observe(8, 44100, 2, &[1; 4095]));
    assert!(m.clone().observe(8, 44100, 2, &[1; 4096]));
    assert_eq!(m.reported, 0);
    assert!(m.observe(8, 44100, 2, &[1; 4096]));
    assert_eq!(m.reported, 48128);
}
