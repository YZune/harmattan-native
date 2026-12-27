// SPDX-License-Identifier: GPL-2.0-or-later
//! Attribute an uninterrupted entry's final page to the translation.
//! The X notification and the read of its pixels may arrive in either
//! order. Later fade swaps must not move this boundary. The host still
//! verifies the ordered swaps, actual KMS completions and fade intensity.

#[derive(Default)]
#[repr(C)]
pub struct EntryEnd {
    tag: u32,
    us: u32,
    state: u32,
}

const READ: u32 = 1;
const TERMINAL: u32 = 2;
const _: () = assert!(size_of::<EntryEnd>() == 12);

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
    };
    matched
}

#[unsafe(no_mangle)]
pub extern "C" fn scanout_entry_page(end: &mut EntryEnd, tag: u32, us: u32) -> bool {
    if end.state == TERMINAL {
        return end.tag == tag && after(us, end.us);
    }
    *end = EntryEnd {
        tag,
        us,
        state: READ,
    };
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn last_slide_read_can_precede_its_notification() {
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_page(&mut end, 8, 1300));
        // The first fade swap has already happened when the read returns.
        assert!(!scanout_entry_page(&mut end, 9, 15450));
        assert!(scanout_entry_terminal(&mut end, 9, 8000));
    }

    #[test]
    fn only_the_terminal_grid_from_a_later_read_ends_entry() {
        let mut end = EntryEnd::default();
        assert!(!scanout_entry_page(&mut end, 7, 80));
        assert!(!scanout_entry_terminal(&mut end, 7, 100));
        assert!(!scanout_entry_page(&mut end, 7, 100));
        assert!(!scanout_entry_page(&mut end, 8, 110));
        assert!(scanout_entry_page(&mut end, 7, 120));

        let mut wrapped = EntryEnd::default();
        assert!(!scanout_entry_terminal(&mut wrapped, 0, u32::MAX));
        assert!(scanout_entry_page(&mut wrapped, 0, 3));
    }
}
