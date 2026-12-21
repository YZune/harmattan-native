// SPDX-License-Identifier: GPL-2.0-or-later
//! Private input ABI. The display thread owns each state and lends it
//! exclusively for one call. No pointers escape into a subsequent report.
mod contacts;
mod mtev;
mod touch;

use contacts::Contacts;
use core::mem::MaybeUninit;
use mtev::{Frame, Span};
use touch::{Action, Touch};

const _: () = {
    assert!(size_of::<Contacts>() == 460 && align_of::<Contacts>() == 4);
    assert!(size_of::<Frame>() == 292 && align_of::<Frame>() == 4);
    assert!(size_of::<Span>() == 8);
    assert!(size_of::<Action>() == 12 && align_of::<Action>() == 4);
    assert!(size_of::<Touch>() == 20 && align_of::<Touch>() == 4);
};

#[unsafe(no_mangle)]
pub extern "C" fn cancel_touch(t: &mut Touch) -> Action {
    t.cancel()
}

#[unsafe(no_mangle)]
pub extern "C" fn track(t: &mut Touch, down: i32, x: i32, y: i32, edges: i32) -> Action {
    if down == 0 {
        t.lift()
    } else {
        t.track(x, y, edges == 1)
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn init_contacts(out: &mut MaybeUninit<Contacts>, count: i32, current: i32) -> i32 {
    let Some(c) = Contacts::new(count, current) else {
        return 0;
    };
    out.write(c);
    1
}

#[unsafe(no_mangle)]
pub extern "C" fn select_slot(c: &mut Contacts, slot: i32) -> i32 {
    i32::from(c.select(slot))
}

#[unsafe(no_mangle)]
pub extern "C" fn tracking_id(c: &mut Contacts, id: i32) {
    c.tracking_id(id);
}

#[unsafe(no_mangle)]
pub extern "C" fn sync_contacts(
    c: &mut Contacts,
    t: &mut Touch,
    enabled: i32,
    edges: i32,
) -> Action {
    c.single(t, enabled != 0, edges == 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn sync_panel(c: &mut Contacts, t: &mut Touch, enabled: i32, edges: i32) -> Action {
    c.panel(t, enabled != 0, edges == 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn mtev_report(frame: &mut Frame, input: Option<&Contacts>, action: Action) -> Span {
    frame.report(input, action)
}

#[cfg(test)]
mod tests;
