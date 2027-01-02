// SPDX-License-Identifier: GPL-2.0-or-later
//! Attribute an uninterrupted entry's final page to the translation.
//! The X notification and the read of its pixels may arrive in either
//! order. Later fade swaps must not move this boundary, except when a
//! post-terminal fade swap replaces the terminal entry before scanout
//! reads it. The host still verifies ordered swaps, actual KMS
//! completions and fade intensity.

pub const ENTRY_KEEP: u32 = 0;
pub const ENTRY_TERMINAL: u32 = 1;
pub const ENTRY_FADE: u32 = 2;

const READ: u32 = 1;
const TERMINAL: u32 = 2;
const FADE_SLOTS: usize = 4;

#[derive(Default)]
#[repr(C)]
pub struct EntryEnd {
    tag: u32,
    us: u32,
    state: u32,
    last_tag: u32,
    last_us: u32,
    fade_count: u32,
    fade_tags: [u32; FADE_SLOTS],
    fade_us: [u32; FADE_SLOTS],
}

const _: () = assert!(size_of::<EntryEnd>() == 56);

fn after(read: u32, swap: u32) -> bool {
    (read.wrapping_sub(swap) as i32) > 0
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_entry_terminal(end: &mut EntryEnd, tag: u32, us: u32) -> bool {
    let matched = end.state == READ && end.tag == tag && after(end.us, us);
    *end = EntryEnd {
        tag,
        us,
        state: TERMINAL,
        last_tag: 0,
        last_us: 0,
        fade_count: 0,
        fade_tags: [0; FADE_SLOTS],
        fade_us: [0; FADE_SLOTS],
    };
    matched
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_entry_fade(end: &mut EntryEnd, tag: u32, us: u32) -> bool {
    if end.state != TERMINAL || tag == end.tag || !after(us, end.us) {
        return false;
    }
    let count = (end.fade_count as usize).min(FADE_SLOTS);
    if !end.fade_tags[..count].contains(&tag) && count < FADE_SLOTS {
        end.fade_tags[count] = tag;
        end.fade_us[count] = us;
        end.fade_count = (count + 1) as u32;
    }
    end.last_tag == tag && after(end.last_us, us)
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_entry_is_fade(end: &EntryEnd, tag: u32, us: u32) -> bool {
    if end.state != TERMINAL {
        return false;
    }
    let count = (end.fade_count as usize).min(FADE_SLOTS);
    (0..count).any(|i| end.fade_tags[i] == tag && after(us, end.fade_us[i]))
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_entry_page(end: &mut EntryEnd, tag: u32, us: u32) -> u32 {
    if end.state == TERMINAL {
        if end.tag == tag && after(us, end.us) {
            return ENTRY_TERMINAL;
        }
        let count = (end.fade_count as usize).min(FADE_SLOTS);
        for i in 0..count {
            if end.fade_tags[i] == tag && after(us, end.fade_us[i]) {
                return ENTRY_FADE;
            }
        }
        if after(us, end.us) {
            end.last_tag = tag;
            end.last_us = us;
        }
        return ENTRY_KEEP;
    }
    *end = EntryEnd {
        tag,
        us,
        state: READ,
        last_tag: 0,
        last_us: 0,
        fade_count: 0,
        fade_tags: [0; FADE_SLOTS],
        fade_us: [0; FADE_SLOTS],
    };
    ENTRY_KEEP
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn last_slide_read_can_precede_its_notification() {
        let mut end = EntryEnd::default();
        assert_eq!(scanout_entry_page(&mut end, 8, 1300), ENTRY_KEEP);
        // The first fade swap has already happened when the read returns.
        assert_eq!(scanout_entry_page(&mut end, 9, 15450), ENTRY_KEEP);
        assert!(scanout_entry_terminal(&mut end, 9, 8000));
    }

    #[test]
    fn only_the_terminal_grid_from_a_later_read_ends_entry() {
        let mut end = EntryEnd::default();
        assert_eq!(scanout_entry_page(&mut end, 7, 80), ENTRY_KEEP);
        assert!(!scanout_entry_terminal(&mut end, 7, 100));
        assert_eq!(scanout_entry_page(&mut end, 7, 100), ENTRY_KEEP);
        assert_eq!(scanout_entry_page(&mut end, 8, 110), ENTRY_KEEP);
        assert_eq!(scanout_entry_page(&mut end, 7, 120), ENTRY_TERMINAL);

        let mut wrapped = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut wrapped, 0, u32::MAX));
        assert_eq!(scanout_entry_page(&mut wrapped, 0, 3), ENTRY_TERMINAL);
    }

    #[test]
    fn coalesced_fade_swap_attributes_page_to_fade() {
        // Matches BASE3 clock sequence: swap=502 read before terminal swap=503,
        // then swap=504 (first fade) arrives 2935 us later before next read.
        let mut end = EntryEnd::default();
        assert_eq!(scanout_entry_page(&mut end, 2112027227, 142420065), ENTRY_KEEP);
        assert!(!scanout_entry_terminal(&mut end, 232771493, 142431272));
        assert!(!scanout_entry_fade(&mut end, 875492878, 142434207));
        assert_eq!(scanout_entry_page(&mut end, 875492878, 142436368), ENTRY_FADE);
    }

    #[test]
    fn duplicate_terminal_fade_swap_stays_terminal() {
        // Matches BASE4 swap=490 carrying the same splash tag as swap=489.
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut end, 232771493, 142530831));
        assert!(!scanout_entry_fade(&mut end, 232771493, 142541469));
        assert_eq!(scanout_entry_page(&mut end, 232771493, 142533388), ENTRY_TERMINAL);
    }

    #[test]
    fn pre_terminal_tag_after_terminal_swap_stays_entry() {
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut end, 100, 1000));
        assert!(!scanout_entry_fade(&mut end, 200, 1020));
        // Still reading pre-terminal swap tag 99 after terminal swap time.
        assert_eq!(scanout_entry_page(&mut end, 99, 1030), ENTRY_KEEP);
    }

    #[test]
    fn out_of_order_fade_read_returns_true_when_notification_arrives() {
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut end, 100, 1000));
        // Read sees fade tag 200 before X11 ClientMessage delivers it.
        assert_eq!(scanout_entry_page(&mut end, 200, 1050), ENTRY_KEEP);
        assert!(!scanout_entry_is_fade(&end, 200, 1050));
        assert!(scanout_entry_fade(&mut end, 200, 1020));
        assert!(scanout_entry_is_fade(&end, 200, 1050));
        assert!(!scanout_entry_is_fade(&end, 100, 1050));
        assert!(!scanout_entry_is_fade(&end, 99, 1050));
    }

    #[test]
    fn both_terminal_and_first_fade_notifications_late() {
        let mut end = EntryEnd::default();
        // Read sees first fade page before either terminal or fade ClientMessage arrives.
        assert_eq!(scanout_entry_page(&mut end, 200, 1050), ENTRY_KEEP);
        assert!(!scanout_entry_is_fade(&end, 200, 1050));
        // Both notifications drain back-to-back in completed_write().
        assert!(!scanout_entry_terminal(&mut end, 100, 1000));
        assert!(!scanout_entry_fade(&mut end, 200, 1020));
        assert!(scanout_entry_is_fade(&end, 200, 1050));
        assert!(!scanout_entry_is_fade(&end, 100, 1050));
    }

    #[test]
    fn fade_wraparound_and_pre_terminal_ignored() {
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut end, 10, u32::MAX - 5));
        assert!(!scanout_entry_fade(&mut end, 20, u32::MAX - 10));
        assert!(!scanout_entry_fade(&mut end, 20, 2));
        assert_eq!(scanout_entry_page(&mut end, 20, 5), ENTRY_FADE);
    }
}
