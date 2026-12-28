// SPDX-License-Identifier: GPL-2.0-or-later
//! Only Xorg can retire the displayed GBM buffer. The EGL caller can ask
//! for a copy of a rejected offer but cannot authorize reuse of either BO.
#![deny(unsafe_op_in_unsafe_fn)]

#[unsafe(no_mangle)]
pub extern "C" fn gles_screen_layout(pitch: u32, bytes: i64) -> u32 {
    crate::dmabuf::screen_layout(pitch, bytes)
}

#[repr(C)]
#[derive(Default)]
pub struct Front {
    displayed: u32,
    pending: u32,
    ticket: [u32; 2],
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_offer(front: &mut Front, low: u32, high: u32) -> u32 {
    if front.pending != 0 || low | high == 0 {
        return 0;
    }
    front.pending = if front.displayed == 1 { 2 } else { 1 };
    front.ticket = [low, high];
    front.pending
}

// Return the one slot that can be unlocked. 0 = nothing to unlock,
// -1 = indeterminate ownership. The worker must stop in the latter case.
#[unsafe(no_mangle)]
pub extern "C" fn screen_ack(front: &mut Front, low: u32, high: u32, installed: u32) -> i32 {
    if front.pending == 0 || front.ticket != [low, high] || installed > 1 {
        return -1;
    }
    let slot = core::mem::take(&mut front.pending);
    if installed == 1 {
        core::mem::replace(&mut front.displayed, slot) as i32
    } else {
        slot as i32
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn screen_destroy(front: &mut Front, slot: u32) -> bool {
    if front.pending != 0 || slot == 0 || slot != front.displayed {
        return false;
    }
    front.displayed = 0;
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retire_only_after_an_authenticated_replacement() {
        let mut f = Front::default();
        assert_eq!(screen_offer(&mut f, 0, 0), 0);
        assert_eq!(screen_offer(&mut f, 1, 2), 1);
        assert_eq!(screen_offer(&mut f, 3, 4), 0);
        assert_eq!(screen_ack(&mut f, 4, 2, 1), -1);
        assert_eq!(screen_ack(&mut f, 1, 2, 1), 0);
        assert_eq!(screen_ack(&mut f, 1, 2, 1), -1);
        assert_eq!(screen_offer(&mut f, 3, 4), 2);
        assert!(!screen_destroy(&mut f, 1));
        assert_eq!(screen_ack(&mut f, 3, 4, 0), 2);
        assert_eq!(screen_offer(&mut f, 5, 6), 2);
        assert_eq!(screen_ack(&mut f, 5, 6, 2), -1);
        assert_eq!(screen_ack(&mut f, 5, 6, 1), 1);
        assert_eq!(screen_offer(&mut f, 7, 8), 1);
        assert_eq!(screen_ack(&mut f, 7, 8, 1), 2);
        assert!(!screen_destroy(&mut f, 2));
        assert!(screen_destroy(&mut f, 1));
        assert!(!screen_destroy(&mut f, 1));
    }
}
