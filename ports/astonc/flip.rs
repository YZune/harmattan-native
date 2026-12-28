// SPDX-License-Identifier: GPL-2.0-only
//! One outstanding flip and two XRGB8888 buffers, owned by the DRM file.
use super::{Failure, Scanout, call, draw, errno};
use std::cmp::Ordering;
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

// ARM64 union drm_wait_vblank. The zeroed reply time overlaps the
// unused request signal. A blocking wait adds no events to the DRM fd.
#[repr(C)]
struct Vblank {
    kind: u32,
    sequence: u32,
    sec: i64,
    usec: i64,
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
    // Linux vblank sequence numbers wrap at 32 bits. Reject ambiguous
    // jumps of half a cycle and any older value, including after a wait.
    fn sequence_order(&self, sequence: u32) -> Ordering {
        sequence.wrapping_sub(self.sequence).cast_signed().cmp(&0)
    }

    // MSM command-mode completion can report the same vblank twice.
    // Target the first tick after the last accepted flip. An absolute wait
    // returns immediately if drawing already took us past that tick.
    fn before_flip(
        &self,
        pipe: u32,
        wait: impl FnOnce(&mut Vblank) -> Result<(), Failure>,
    ) -> Result<(), Failure> {
        if self.frames == 0 {
            return Ok(());
        }
        let mut vblank = Vblank {
            // _DRM_VBLANK_ABSOLUTE plus the GETRESOURCES index (not CRTC id).
            kind: pipe << 1,
            sequence: self.sequence.wrapping_add(1),
            sec: 0,
            usec: 0,
        };
        wait(&mut vblank)?;
        if self.sequence_order(vblank.sequence) != Ordering::Greater {
            return Err((19, 1019));
        }
        Ok(())
    }

    // Linux drm_event_vblank. This dedicated file has no other subscriptions.
    fn accept(&mut self, event: &[u8; 32], crtc: u32) -> Result<(), Failure> {
        let [kind, length, lo, hi, sec, usec, sequence, id] = std::array::from_fn(|i| {
            u32::from_ne_bytes(event[i * 4..i * 4 + 4].try_into().unwrap())
        });
        let stamp = sec as u64 * 1_000_000 + usec as u64;
        if kind != 2 {
            return Err((15, 1531));
        }
        if length != 32 {
            return Err((15, 1532));
        }
        if hi != 0 || lo != self.frames + 1 {
            return Err((15, 1533));
        }
        if id != crtc {
            return Err((15, 1534));
        }
        if usec >= 1_000_000 {
            return Err((15, 1535));
        }
        // Report both axes in the existing error field. In particular, a
        // repeated vblank (1511) differs from a counter going backwards.
        let time_error = match stamp.cmp(&self.last_us) {
            Ordering::Greater => 0,
            Ordering::Equal => 10,
            Ordering::Less => 20,
        };
        let sequence_error = match self.sequence_order(sequence) {
            _ if self.frames == 0 => 0,
            Ordering::Greater => 0,
            Ordering::Equal => 1,
            Ordering::Less => 2,
        };
        if time_error + sequence_error != 0 {
            return Err((15, 1500 + time_error + sequence_error));
        }
        if self.frames == 0 {
            self.first_us = stamp;
        } else {
            self.longest_us = self.longest_us.max(stamp - self.last_us);
        }
        self.sequence = sequence;
        self.last_us = stamp;
        self.frames += 1;
        Ok(())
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
        self.clock
            .before_flip(self.pipe, |v| call(&self.card, 19, 0x3a, v))?;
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
        self.clock.accept(&buf, self.crtc)?;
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
    fn wait_for_the_next_tick_without_consuming_a_flip() {
        assert_eq!(size_of::<Vblank>(), 24);
        assert_eq!(super::super::request::<Vblank>(0x3a) as u32, 0xc018643a);
        let mut clock = Clock::default();
        clock.before_flip(0, |_| panic!("first frame")).unwrap();
        let start = [2, 32, 1, 0, 1, 910000, u32::MAX, 24];
        clock.accept(&bytes(start), 24).unwrap();
        for stale in [u32::MAX, u32::MAX - 1, i32::MAX as u32] {
            assert_eq!(
                clock.before_flip(3, |v| {
                    v.sequence = stale;
                    Ok(())
                }),
                Err((19, 1019))
            );
        }
        assert_eq!(clock.before_flip(0, |_| Err((19, 16))), Err((19, 16)));
        clock
            .before_flip(3, |v| {
                assert_eq!((v.kind, v.sequence, v.sec, v.usec), (6, 0, 0, 0));
                v.sequence = 5;
                Ok(())
            })
            .unwrap();
        assert_eq!((clock.frames, clock.sequence), (1, u32::MAX));
        clock
            .accept(&bytes([2, 32, 2, 0, 2, 0, 5, 24]), 24)
            .unwrap();
        clock
            .before_flip(0, |v| {
                assert_eq!((v.kind, v.sequence), (0, 6));
                Ok(())
            })
            .unwrap();
    }

    #[test]
    fn flip_layout_time_order_and_vblank_wrap() {
        assert_eq!((size_of::<Flip>(), size_of::<Poll>()), (24, 8));
        let mut clock = Clock::default();
        let start = [2, 32, 1, 0, 1, 910000, u32::MAX, 24];
        let finish = [2, 32, 2, 0, 2, 10000, 0, 24];
        clock.accept(&bytes(start), 24).unwrap();
        assert_eq!(clock.accept(&bytes(start), 24), Err((15, 1533)));
        for (i, v, error) in [
            (0, 1, 1531),
            (1, 16, 1532),
            (2, 3, 1533),
            (3, 1, 1533),
            (4, 1, 1520),
            (5, 1000000, 1535),
            (6, u32::MAX, 1501),
            (6, u32::MAX - 1, 1502),
            (6, i32::MAX as u32, 1502),
            (7, 25, 1534),
        ] {
            let mut wrong = finish;
            wrong[i] = v;
            assert_eq!(clock.accept(&bytes(wrong), 24), Err((15, error)));
        }
        let mut repeated = start;
        repeated[2] = 2;
        assert_eq!(clock.accept(&bytes(repeated), 24), Err((15, 1511)));
        repeated[6] = 0;
        assert_eq!(clock.accept(&bytes(repeated), 24), Err((15, 1510)));
        repeated[5] -= 1;
        repeated[6] = u32::MAX - 1;
        assert_eq!(clock.accept(&bytes(repeated), 24), Err((15, 1522)));
        // Rejected events must not advance the cookie or alter the baseline.
        clock.accept(&bytes(finish), 24).unwrap();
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
