// SPDX-License-Identifier: GPL-2.0-only
//! One outstanding flip and two XRGB8888 buffers, owned by the DRM file.
use super::{Failure, Scanout, call, draw, errno};
use std::io::Read;
use std::os::fd::AsRawFd;

#[repr(C)]
struct Flip {
    crtc: u32,
    fb: u32,
    flags: u32,
    reserved: u32,
    cookie: u64,
}

#[repr(C)]
struct Poll {
    fd: i32,
    events: i16,
    ready: i16,
}

unsafe extern "C" {
    fn poll(fds: *mut Poll, count: usize, timeout_ms: i32) -> i32;
}

#[derive(Default)]
pub struct Clock {
    pub frames: u32,
    pub first_us: u64,
    pub last_us: u64,
    pub longest_us: u64,
    sequence: u32,
}

impl Clock {
    // Linux drm_event_vblank. This dedicated file has no other subscriptions.
    fn accept(&mut self, event: &[u8; 32], crtc: u32) -> bool {
        let [kind, length, lo, hi, sec, usec, sequence, id] = std::array::from_fn(|i| {
            u32::from_ne_bytes(event[i * 4..i * 4 + 4].try_into().unwrap())
        });
        let stamp = sec as u64 * 1_000_000 + usec as u64;
        let advance = sequence.wrapping_sub(self.sequence);
        if kind != 2
            || length != 32
            || hi != 0
            || lo != self.frames + 1
            || id != crtc
            || usec >= 1_000_000
            || stamp <= self.last_us
            || (self.frames > 0 && !(1..=i32::MAX as u32).contains(&advance))
        {
            return false;
        }
        if self.frames == 0 {
            self.first_us = stamp;
        } else {
            self.longest_us = self.longest_us.max(stamp - self.last_us);
        }
        self.sequence = sequence;
        self.last_us = stamp;
        self.frames += 1;
        true
    }
}

impl Scanout {
    pub fn prepare(&mut self, paint: impl FnOnce(&mut [u32], usize)) -> Result<(), Failure> {
        if self.back.is_some() {
            return Err((11, 1011));
        }
        self.back = Some(Self::page(&self.card, paint)?);
        Ok(())
    }

    pub fn inspect(&self, check: impl FnOnce(&[u32], usize) -> bool) -> Result<(), Failure> {
        // Reopen the active page read-only after the flip event and CRTC
        // readback. No caller can submit a new page while it is borrowed.
        let ok = super::mapping(&self.card, &self.front.0, 1, |p, size, stride| {
            check(unsafe { std::slice::from_raw_parts(p, size / 4) }, stride)
        })?;
        if !ok {
            return Err((16, 1016));
        }
        Ok(())
    }

    pub fn healthy(&self) -> bool {
        let (flags, detail) = super::diagnostics();
        flags == 0xff && detail & (super::PAGING | super::FAULT) == super::PAGING
    }

    pub fn present(&mut self, paint: impl FnOnce(&mut [u32], usize)) -> Result<(), Failure> {
        // Take the back buffer before writing it. After a failed submission
        // its state is uncertain. The caller stops scanout on any failure.
        let next = match self.back.take() {
            Some(back) => {
                draw(&self.card, &back.0, paint)?;
                back
            }
            None => Self::page(&self.card, paint)?,
        };
        if next.1 == self.front.1 || next.0.handle == self.front.0.handle {
            return Err((11, 1011));
        }
        let mut flip = Flip {
            crtc: self.crtc,
            fb: next.1,
            flags: 1,
            reserved: 0,
            cookie: u64::from(self.clock.frames) + 1,
        };
        call(&self.card, 12, 0xb0, &mut flip)?;
        let mut event = Poll {
            fd: self.card.as_raw_fd(),
            events: 1,
            ready: 0,
        };
        match unsafe { poll(&mut event, 1, 700) } {
            1 if event.ready == 1 => (),
            -1 => return Err((13, errno())),
            _ => return Err((13, 1013)),
        }
        let mut buf = [0; 32];
        if self.card.read(&mut buf).map_err(|_| (14, errno()))? != buf.len() {
            return Err((14, 1014));
        }
        self.active(next.1)?;
        if !self.clock.accept(&buf, self.crtc) {
            return Err((15, 1015));
        }
        self.back = Some(std::mem::replace(&mut self.front, next));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bytes(values: [u32; 8]) -> [u8; 32] {
        std::array::from_fn(|i| values[i / 4].to_ne_bytes()[i % 4])
    }

    #[test]
    fn flip_layout_time_order_and_vblank_wrap() {
        assert_eq!((size_of::<Flip>(), size_of::<Poll>()), (24, 8));
        let mut clock = Clock::default();
        let start = [2, 32, 1, 0, 1, 910000, u32::MAX, 24];
        let finish = [2, 32, 2, 0, 2, 10000, 0, 24];
        assert!(clock.accept(&bytes(start), 24));
        assert!(!clock.accept(&bytes(start), 24));
        for (i, v) in [
            (0, 1),
            (1, 16),
            (2, 3),
            (3, 1),
            (4, 1),
            (5, 1000000),
            (6, u32::MAX),
            (6, u32::MAX - 1),
            (7, 25),
        ] {
            let mut wrong = finish;
            wrong[i] = v;
            assert!(!clock.accept(&bytes(wrong), 24));
        }
        assert!(clock.accept(&bytes(finish), 24));
        assert_eq!(
            (
                clock.frames,
                clock.first_us,
                clock.last_us,
                clock.longest_us
            ),
            (2, 1910000, 2010000, 100000)
        );
    }
}
