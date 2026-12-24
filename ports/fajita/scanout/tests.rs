// SPDX-License-Identifier: GPL-2.0-or-later
use super::pages::{PageRing, page_next, page_target};
use super::queue::{Action, Decision, Queue, Rows};

fn submit(q: &mut Queue) -> u32 {
    let index = q.reserve().unwrap();
    assert!(q.submit(index, true));
    index
}

#[test]
fn wrong_slot_and_duplicate_notifications_do_not_advance_the_queue() {
    let mut q = Queue::default();
    assert_eq!(q.reserve(), Some(0));
    assert_eq!(q.reserve(), None);
    assert_eq!(q.claim(), None);
    assert_eq!(q.pending(), 0);
    for i in [1, 2, u32::MAX] {
        assert!(!q.submit(i, true));
        assert!(!q.complete(i, true, true));
    }
    assert!(q.submit(0, true));
    assert!(!q.submit(0, false));
    assert!(!q.complete(0, true, true));
    assert_eq!(q.claim(), Some(0));
    assert_eq!(submit(&mut q), 1);
    assert_eq!(q.claim(), None);
    assert!(!q.complete(1, true, true));
    assert!(q.complete(0, true, true));
    assert!(!q.complete(0, true, false));
    assert_eq!(q.claim(), Some(1));
    assert!(q.complete(1, true, true));
    assert_eq!(q.reserve(), None);
    assert_eq!(q.retire(2).action, Action::Presented);
    assert_eq!(q.reserve(), Some(0));
    assert_eq!(q.retire(0).slot, 1);
    assert_eq!(q.claim(), None);
}

#[test]
fn all_interleavings_of_four_frames_follow_fifo() {
    // Independent monotone counts, including a reservation and a writer
    // outside the mutex. Enumerate both slot wraps without thread timing.
    fn visit(q: Queue, [taken, sent, writing, done, freed]: [u32; 5]) {
        let mut q = q;
        assert_eq!(q.depth(), taken - freed);
        assert_eq!(q.pending(), sent - done);
        assert_eq!(q.ready(), done > freed);
        if freed == 4 {
            return;
        }
        let mut branch = q.clone();
        if taken < 4 && taken == sent && taken - freed < 2 {
            // All schedules, including reservation while the writer
            // awaits an acknowledgement. The old front remains busy.
            if done != 0 {
                assert_ne!(taken % 3, (done - 1) % 3);
            }
            for pending in done..taken {
                assert_ne!(taken % 3, pending % 3);
            }
            assert_eq!(branch.reserve(), Some(taken % 2));
            visit(branch, [taken + 1, sent, writing, done, freed]);
        } else if taken > sent || taken - freed == 2 {
            assert_eq!(branch.reserve(), None);
        }
        if taken > sent {
            let mut branch = q.clone();
            assert!(branch.submit(sent % 2, true));
            visit(branch, [taken, sent + 1, writing, done, freed]);
        }
        let mut branch = q.clone();
        if writing < sent && writing == done {
            assert_eq!(branch.claim(), Some(writing % 2));
            visit(branch, [taken, sent, writing + 1, done, freed]);
        } else {
            assert_eq!(branch.claim(), None);
        }
        if writing > done {
            let mut branch = q.clone();
            assert!(branch.complete(done % 2, true, true));
            visit(branch, [taken, sent, writing, done + 1, freed]);
        }
        // The producer cannot retire while it is uploading.
        if taken == sent {
            if done > freed {
                assert_eq!(
                    q.retire(2),
                    Decision {
                        action: Action::Presented,
                        slot: freed % 2
                    }
                );
                visit(q, [taken, sent, writing, done, freed + 1]);
            } else {
                for keep in 0..=2 {
                    let expect = if sent - freed > keep {
                        Action::Wait
                    } else {
                        Action::Idle
                    };
                    assert_eq!(q.retire(keep).action, expect);
                }
            }
        }
    }
    visit(Queue::default(), [0; 5]);
}

#[test]
fn direct_targets_match_every_row_and_forget_old_changes() {
    use super::geometry::H;
    let mut ring = PageRing::default();
    let mut shadow = [0; H as usize];
    let mut pages = [[-1; H as usize]; 3];
    let mut latest = [0; H as usize];
    for n in 0..2000 {
        let begin = (n * 173) % H;
        let delta = if n % 41 == 27 {
            Rows { begin: 0, end: H }
        } else {
            Rows {
                begin,
                end: (begin + 1 + n % 27).min(H),
            }
        };
        let range = delta.begin as usize..delta.end as usize;
        shadow[range.clone()].fill(n);
        latest[range].fill(n);
        let mut r = delta;
        let next = page_next(&ring);
        assert_eq!(next, (n % 3) as u32);
        assert_eq!(page_next(&ring), next);
        let index = page_target(&mut ring, &mut r);
        assert_eq!(index, next);
        if n < 3 {
            assert_eq!(r, Rows { begin: 0, end: H });
        } else {
            assert_eq!(
                r.begin as usize,
                latest.iter().position(|&t| t > n - 3).unwrap()
            );
            assert_eq!(
                r.end as usize,
                latest.iter().rposition(|&t| t > n - 3).unwrap() + 1
            );
        }
        let target = &mut pages[index as usize];
        let band = r.begin as usize..r.end as usize;
        target[band.clone()].copy_from_slice(&shadow[band]);
        assert_eq!(*target, shadow);
    }
}

#[test]
fn older_failure_quarantines_an_upload_or_a_submitted_frame() {
    for gpu_ok in [false, true] {
        for sent in [false, true] {
            for during_upload in [false, true] {
                let mut q = Queue::default();
                let older = submit(&mut q);
                assert_eq!(q.claim(), Some(older));
                let younger = q.reserve().unwrap();
                if !during_upload {
                    assert!(q.submit(younger, sent));
                }
                assert!(q.complete(older, gpu_ok, false));
                if during_upload {
                    assert!(q.submit(younger, sent));
                }
                assert_eq!(q.claim(), None);
                let expected = if gpu_ok {
                    Action::Stop
                } else {
                    Action::Repaint
                };
                assert_eq!(
                    q.retire(2),
                    Decision {
                        action: expected,
                        slot: older
                    }
                );
                assert_eq!(q.depth(), 0);
                assert_eq!(q.pending(), 0);
                assert_eq!(q.claim(), None);
                assert_eq!(q.reserve(), None);
                assert!(!q.complete(younger, true, true));
                assert_eq!(
                    q.retire(0).action,
                    if gpu_ok { Action::Stop } else { Action::Idle }
                );
            }
        }
    }
}

#[test]
fn failed_submission_waits_for_an_older_page() {
    let mut q = Queue::default();
    let first = submit(&mut q);
    let second = q.reserve().unwrap();
    assert!(q.submit(second, false));
    assert!(!q.ready());
    assert_eq!(q.retire(0).action, Action::Wait);
    assert_eq!(q.claim(), Some(first));
    assert!(q.complete(first, true, true));
    assert_eq!(q.retire(0).action, Action::Presented);
    assert_eq!(q.reserve(), None);
    assert_eq!(
        q.retire(0),
        Decision {
            action: Action::Repaint,
            slot: second
        }
    );
    assert_eq!(q.retire(0).action, Action::Idle);
    q.stop();
    assert_eq!(q.retire(0).action, Action::Stop);
}

#[test]
fn alternating_pages_match_the_full_shadow() {
    let mut missed = Rows { begin: 0, end: 0 };
    let mut shadow = [0u32; 32];
    let mut pages = [shadow; 2];
    let mut back = 0;
    for n in 1..=1000 {
        let begin = n * 13 % 32;
        let end = (begin + n % 9).min(32);
        let change = if n % 31 == 0 {
            Rows { begin: 0, end: 32 }
        } else {
            Rows { begin, end }
        };
        let previous = missed;
        let rows = missed.update(change);
        if change.begin == change.end {
            assert_eq!(rows, change);
            assert_eq!(missed, previous);
            continue;
        }
        assert_eq!(missed, change);
        shadow[change.begin as usize..change.end as usize].fill(n as u32);
        let range = rows.begin as usize..rows.end as usize;
        pages[back][range.clone()].copy_from_slice(&shadow[range]);
        assert_eq!(pages[back], shadow);
        back ^= 1;
    }
}
