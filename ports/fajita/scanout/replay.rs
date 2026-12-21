// SPDX-License-Identifier: GPL-2.0-or-later
//! Host-only replay of validated GLIDE timings. No device library or FFI.
#![forbid(unsafe_code)]

pub mod queue;
use queue::{Action, Queue};
use std::io;

#[derive(Eq, Ord, PartialEq, PartialOrd)]
enum Op {
    Reserve(u32),
    Publish,
    Claim,
    Finish,
}

fn replay(events: &mut [(u32, u32, Op)]) -> (u32, usize) {
    let mut q = Queue::default();
    let (mut retired, mut peak, mut overlap) = (0, 0, 0);
    // Resolve equal microseconds in page order, then in job order.
    events.sort_unstable();
    for &(time, page, ref op) in events.iter() {
        let slot = page % 2;
        match *op {
            Op::Reserve(keep) => {
                // Retirement is not timestamped. Use one legal placement,
                // retiring every finished page just before the next upload.
                loop {
                    let d = q.retire(keep);
                    match d.action {
                        Action::Presented => {
                            assert_eq!(d.slot, retired % 2);
                            retired += 1;
                        }
                        Action::Idle => break,
                        a => panic!("{a:?} at page {page}, {time} us"),
                    }
                }
                assert_eq!(q.reserve(), Some(slot));
                overlap += usize::from(q.depth() == 2);
            }
            Op::Publish => {
                assert!(q.submit(slot, true));
                peak = peak.max(q.pending());
            }
            Op::Claim => assert_eq!(q.claim(), Some(slot)),
            Op::Finish => {
                assert!(q.complete(slot, true, true));
                assert!(q.ready());
            }
        }
    }
    while q.ready() {
        let d = q.retire(0);
        assert_eq!(d.action, Action::Presented);
        assert_eq!(d.slot, retired % 2);
        retired += 1;
    }
    assert_eq!(retired as usize * 4, events.len());
    assert!(q.depth() == 0 && q.pending() == 0 && (1..=2).contains(&peak));
    (peak, overlap)
}

fn main() {
    let mut events = Vec::new();
    let (mut glides, mut pages, mut dual, mut overlap) = (0, 0, 0, 0);
    let mut previous_check = 0;
    for line in io::stdin().lines() {
        let line = line.unwrap();
        if line == "end" {
            let (peak, shared) = replay(&mut events);
            glides += 1;
            dual += usize::from(peak == 2);
            overlap += shared;
            events.clear();
            previous_check = 0;
        } else {
            let mut fields = line
                .split_ascii_whitespace()
                .map(|s| s.parse::<u32>().unwrap());
            let [reserve, publish, claim, finish, check] =
                std::array::from_fn(|_| fields.next().unwrap());
            assert!(fields.next().is_none() && check <= 1);
            let page = (events.len() / 4) as u32;
            // A checked job drains both before submission and after the write.
            let keep = 1 - (previous_check | check);
            events.extend([
                (reserve, page, Op::Reserve(keep)),
                (publish, page, Op::Publish),
                (claim, page, Op::Claim),
                (finish, page, Op::Finish),
            ]);
            previous_check = check;
            pages += 1;
        }
    }
    assert!(events.is_empty() && glides > 0);
    println!(
        "Replayed {glides} glides, {pages} pages. Glides with two pending jobs = {dual}. Overlapping reservations = {overlap}."
    );
}
