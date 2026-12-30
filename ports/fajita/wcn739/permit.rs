// SPDX-License-Identifier: GPL-2.0-or-later
//! The resident hardware service waits once per open request file. A new
//! file starts both clocks over, even if there was no intervening idle poll.

#[derive(Default)]
#[repr(C)]
pub struct Pending {
    requested: i64,
    awaiting: i64,
}

#[derive(Debug, PartialEq)]
#[repr(i32)]
pub enum Action {
    Stop = -1,
    Wait,
    Announce,
    CheckPermit,
}

#[unsafe(no_mangle)]
pub extern "C" fn wcn_pending(
    pending: &mut Pending,
    fresh: i32,
    now: i64,
    begin: i64,
    quiet: i32,
) -> Action {
    if fresh != 0 {
        pending.requested = now;
        pending.awaiting = 0;
    }
    if pending.awaiting != 0 {
        return Action::CheckPermit;
    }
    if !(0..45_000).contains(&now.saturating_sub(pending.requested)) {
        return Action::Stop;
    }
    if quiet == 0 || now.saturating_sub(begin) < 30_000 {
        return Action::Wait;
    }
    pending.awaiting = now;
    Action::Announce
}

#[test]
fn replacement_needs_its_own_quiet_observation() {
    let mut p = Pending::default();
    assert_eq!(wcn_pending(&mut p, 1, 29_999, 0, 1), Action::Wait);
    assert_eq!(wcn_pending(&mut p, 0, 30_000, 0, 1), Action::Announce);
    assert_eq!(wcn_pending(&mut p, 0, 30_100, 0, 1), Action::CheckPermit);
    assert_eq!(wcn_pending(&mut p, 1, 30_200, 0, 0), Action::Wait);
    assert_eq!(p.awaiting, 0);
    assert_eq!(wcn_pending(&mut p, 0, 75_199, 0, 1), Action::Announce);
    assert_eq!(p.awaiting, 75_199);
    assert_eq!(wcn_pending(&mut p, 1, 80_000, 0, 0), Action::Wait);
    assert_eq!(wcn_pending(&mut p, 0, 125_000, 0, 1), Action::Stop);
}
