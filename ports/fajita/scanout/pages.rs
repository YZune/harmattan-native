// SPDX-License-Identifier: GPL-2.0-or-later
//! One DRM commit at a time. Only a matching event releases the old front.

use crate::geometry::{H, W};
use crate::queue::Rows;

#[repr(C)]
#[derive(Default)]
pub struct Flip {
    ticket: u64,
    pending: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct Event {
    kind: u32,
    length: u32,
    ticket: u64,
    seconds: u32,
    us: u32,
    sequence: u32,
    crtc: u32,
}

const _: () = {
    assert!(size_of::<usize>() == 8);
    assert!(size_of::<Flip>() == 16 && align_of::<Flip>() == 8);
    assert!(size_of::<Event>() == 32 && align_of::<Event>() == 8);
};

type Submit = extern "C" fn(u32, u64) -> i32;
type Receive = extern "C" fn(&mut Event) -> i32;

impl Flip {
    fn commit(&mut self, crtc: u32, fb: u32, submit: Submit, receive: Receive) -> bool {
        if self.pending != 0 {
            return false;
        }
        self.ticket = self.ticket.wrapping_add(1);
        if submit(fb, self.ticket) == 0 {
            return false;
        }
        // Rejection leaves the current page known. Loss of the event after
        // submission leaves both pages unavailable, even during shutdown.
        self.pending = 1;
        let mut e = Event::default();
        if receive(&mut e) == 0
            || e.kind != 2
            || e.length != size_of::<Event>() as u32
            || e.ticket != self.ticket
            || e.crtc != crtc
        {
            return false;
        }
        self.pending = 0;
        true
    }
}

// The queue can hold two unfinished jobs. With three targets, reserving
// job n implies that n-2 has already flipped, releasing target n-3.
// Only the producer advances the ring, once per reserved GPU job. After
// any lost job the entire ring is quarantined with the queue.
#[repr(C)]
#[derive(Default)]
pub struct PageRing {
    next: u32,
    warm: u32,
    last: [Rows; 2],
}
const _: () = assert!(size_of::<PageRing>() == 24 && align_of::<PageRing>() == 4);

// A read can be discarded before submission. Only page_target advances
// the ring, so repeated source reads keep using the same spare input.
#[unsafe(no_mangle)]
pub extern "C" fn page_next(ring: &PageRing) -> u32 {
    ring.next
}

#[unsafe(no_mangle)]
pub extern "C" fn page_target(ring: &mut PageRing, change: &mut Rows) -> u32 {
    let target = ring.next;
    ring.next = (target + 1) % 3;
    let delta = *change;
    if ring.warm < 3 {
        ring.warm += 1;
        *change = Rows { begin: 0, end: H };
    } else {
        *change = delta.cover(ring.last[0]).cover(ring.last[1]);
    }
    ring.last = [delta, ring.last[0]];
    target
}

#[unsafe(no_mangle)]
pub extern "C" fn page_direct(
    flip: &mut Flip,
    crtc: u32,
    current: u32,
    fb: u32,
    submit: Submit,
    receive: Receive,
) -> bool {
    fb != 0 && fb != current && flip.commit(crtc, fb, submit, receive)
}

#[unsafe(no_mangle)]
pub extern "C" fn page_present(
    flip: &mut Flip,
    front: i32,
    crtc: u32,
    stride: i32,
    rows: Rows,
    pixels: *const u8,
    copy: extern "C" fn(*const u8, i32, usize, usize) -> u32,
    submit: Submit,
    receive: Receive,
) -> i32 {
    if flip.pending != 0
        || !(-1..=1).contains(&front)
        || stride < W * 4
        || rows.begin < 0
        || rows.end < rows.begin
        || rows.end > H
    {
        return -1;
    }
    let dest = i32::from(front == 0);
    let offset = rows.begin as usize * stride as usize;
    let len = (rows.end - rows.begin) as usize * stride as usize;
    let fb = copy(pixels, dest, offset, len);
    if flip.commit(crtc, fb, submit, receive) {
        dest
    } else {
        -1
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn page_restore(
    flip: &mut Flip,
    front: i32,
    crtc: u32,
    original: u32,
    submit: Submit,
    receive: Receive,
    active: extern "C" fn(&mut u32) -> i32,
) -> bool {
    if flip.pending != 0 {
        return false;
    }
    let mut current = 0;
    front == -1
        || (flip.commit(crtc, original, submit, receive)
            && active(&mut current) != 0
            && current == original)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejected_ticket_can_retry_but_uncertain_front_stays_blocked() {
        extern "C" fn submit(_: u32, ticket: u64) -> i32 {
            // Fail the first ioctl. A fourth request must never arrive.
            i32::from(ticket == 2 || ticket == 3)
        }
        extern "C" fn receive(e: &mut Event) -> i32 {
            *e = Event {
                kind: 2,
                length: size_of::<Event>() as u32,
                ticket: 2,
                crtc: 7,
                ..Event::default()
            };
            1
        }
        let mut flip = Flip::default();
        assert!(!flip.commit(7, 11, submit, receive));
        assert_eq!(flip.pending, 0);
        assert!(flip.commit(7, 11, submit, receive));
        assert!(!flip.commit(7, 12, submit, receive));
        assert_eq!(flip.pending, 1);
        assert!(!flip.commit(7, 10, submit, receive));
        assert_eq!(flip.ticket, 3);
    }
}
