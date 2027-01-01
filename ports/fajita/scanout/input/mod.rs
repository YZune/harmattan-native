// SPDX-License-Identifier: GPL-2.0-or-later
//! Private input ABI. The display thread owns each state and lends it
//! exclusively for one call. No pointers escape into a subsequent report.
include!("../../../../adapters/input/mod.rs");
mod forward;
mod lock;
mod standby;

use crate::geometry;
use crate::governor::LaunchMetrics;
use contacts::Contacts;
use core::mem::MaybeUninit;
use forward::{ForwardOps, ForwardState};
use lock::{Lock, Update};
use mtev::{Frame, Span};
use standby::Taps;
use touch::{Action, Touch};

const _: () = {
    assert!(size_of::<ForwardState>() == 32 && align_of::<ForwardState>() == 8);
    assert!(size_of::<ForwardOps>() == 7 * size_of::<usize>());
    assert!(size_of::<Contacts>() == 460 && align_of::<Contacts>() == 4);
    assert!(size_of::<Frame>() == 292 && align_of::<Frame>() == 4);
    assert!(size_of::<Span>() == 8);
    assert!(size_of::<Action>() == 12 && align_of::<Action>() == 4);
    assert!(size_of::<Touch>() == 20 && align_of::<Touch>() == 4);
    assert!(size_of::<Lock>() == 88 && align_of::<Lock>() == 8);
    assert!(size_of::<Taps>() == 24 && size_of::<Update>() == 4);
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

#[unsafe(no_mangle)]
pub extern "C" fn lock_notify(g: &mut Lock, event: u8, now: i64, wake: &mut i32) {
    g.notify(event, now, wake);
}

#[unsafe(no_mangle)]
pub extern "C" fn lock_poll(g: &mut Lock, now: i64, ready: bool, wake: &mut i32) -> Update {
    g.poll(now, ready, wake)
}

#[unsafe(no_mangle)]
pub extern "C" fn lock_drain(
    now: extern "C" fn() -> i64,
    read: extern "C" fn(i32) -> i32,
    delay: extern "C" fn(i32) -> i32,
) -> bool {
    lock::drain(|| now(), |ms| read(ms), |event| delay(event) != 0)
}

#[unsafe(no_mangle)]
pub extern "C" fn lock_ready(g: &Lock) -> bool {
    g.ready()
}

#[unsafe(no_mangle)]
pub extern "C" fn sync_desktop(
    g: &mut Lock,
    c: &mut Contacts,
    t: &mut Touch,
    enabled: bool,
    can_leave: bool,
) -> Action {
    g.report(c, t, enabled, can_leave)
}

#[unsafe(no_mangle)]
pub extern "C" fn lock_press(g: &mut Lock, t: &mut Touch, child: u64, edge: bool) -> bool {
    g.press(t, child, edge)
}

#[unsafe(no_mangle)]
pub extern "C" fn standby_contact(g: &mut Lock, a: Action, t: &Touch, now: i64) -> bool {
    g.taps.contact(a, t, now)
}

#[unsafe(no_mangle)]
pub extern "C" fn cancel_desktop(g: &mut Lock, t: &mut Touch) -> Action {
    g.cancel(t)
}

#[unsafe(no_mangle)]
pub extern "C" fn forward_input(
    state: &mut ForwardState,
    input: Option<&mut Contacts>,
    touch: &mut Touch,
    enabled: bool,
    lock: Option<&mut Lock>,
    can_leave: bool,
    front: u64,
    metrics: Option<&mut LaunchMetrics>,
    ops: &ForwardOps,
) -> i32 {
    state.report(input, touch, enabled, lock, can_leave, front, metrics, ops)
}

#[unsafe(no_mangle)]
pub extern "C" fn swipe_take_origin(state: &mut ForwardState) -> u64 {
    core::mem::take(&mut state.origin)
}

#[unsafe(no_mangle)]
pub extern "C" fn swipe_restored(state: &mut ForwardState, guard: &Lock, now: i64) -> bool {
    state.restored(guard, now)
}
