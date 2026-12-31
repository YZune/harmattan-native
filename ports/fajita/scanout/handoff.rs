// SPDX-License-Identifier: GPL-2.0-or-later
//! Xorg can expose the root on withdrawal before mcompositor gets
//! UnmapNotify. Keep the last page until the manager takes over, or for
//! one refresh if the window closes without a transition. Publication of
//! a shared overlay and its automatic XRender copy are separate events.
#![forbid(unsafe_code)]

use super::timing::REFRESH_MS;

#[derive(Default)]
#[repr(C)]
pub struct Withdrawal {
    window: u64,
    until_ms: i64,
    copy_until_ms: i64,
    published: u32,
}

const _: () = assert!(size_of::<Withdrawal>() == 32);

fn deadline(now_ms: i64) -> i64 {
    now_ms.saturating_add(i64::from(REFRESH_MS))
}

pub fn withdraw(state: &mut Withdrawal, window: u64, now_ms: i64) {
    if window != 0 && window == state.window {
        state.window = 0;
        state.until_ms = deadline(now_ms);
    }
}

pub fn resume_root(state: &mut Withdrawal, now_ms: i64) -> bool {
    let mut expired = false;
    for timer in [&mut state.until_ms, &mut state.copy_until_ms] {
        if *timer != 0 && now_ms >= *timer {
            *timer = 0;
            expired = true;
        }
    }
    expired
}

// A manager notification supersedes the temporary guard. The ordinary
// overlay marker still blocks reads until the first completed swap.
pub fn root_owner(state: &mut Withdrawal, window: u64) {
    state.window = window;
    state.until_ms = 0;
}

// A release can also mean cancellation. Without a new publication the
// ordinary raster is immediately usable. A second redirect cannot keep
// extending the deadline while the reader has no confirmed source.
pub fn released(state: &mut Withdrawal, now_ms: i64) {
    if state.copy_until_ms == 0 {
        state.copy_until_ms = deadline(now_ms);
    }
}

pub fn source_ready(state: &mut Withdrawal, published: u32, generation: u32) -> bool {
    // read_screen already rejects a nonzero generation other than the
    // publication in the same reply. Zero denotes the X root raster.
    if state.copy_until_ms != 0 && published != 0 && published != state.published && generation == 0
    {
        return false;
    }
    state.published = published;
    state.copy_until_ms = 0;
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn published_overlay_needs_a_copy_at_handoff_only() {
        let mut state = Withdrawal::default();
        assert!(source_ready(&mut state, 307, 0));
        released(&mut state, 200);
        root_owner(&mut state, 0); // swap notification, not proof of a copy
        assert!(!source_ready(&mut state, 308, 0));
        assert!(!source_ready(&mut state, 308, 0));
        assert!(source_ready(&mut state, 308, 308));
        assert!(source_ready(&mut state, 309, 0)); // later raster damage
        assert!(!resume_root(&mut state, 217));
    }

    #[test]
    fn coalescing_cancellation_and_timeout_do_not_block_the_reader() {
        let mut state = Withdrawal::default();
        assert!(source_ready(&mut state, 42, 0));
        released(&mut state, 100);
        assert!(source_ready(&mut state, 42, 0));
        released(&mut state, 120);
        assert!(!source_ready(&mut state, 43, 0));
        assert!(source_ready(&mut state, 44, 44));
        released(&mut state, 150);
        assert!(!source_ready(&mut state, 45, 0));
        released(&mut state, 161);
        assert!(!resume_root(&mut state, 166));
        assert!(resume_root(&mut state, 167));
        assert!(source_ready(&mut state, 46, 0));
        assert!(!resume_root(&mut state, 168));
        released(&mut state, 180);
        assert!(source_ready(&mut state, 0, 0)); // independent X image
    }

    #[test]
    fn only_the_last_source_can_open_a_single_bounded_interval() {
        let mut state = Withdrawal::default();
        root_owner(&mut state, 15);
        root_owner(&mut state, 16);
        for other in [0, 15, 17] {
            withdraw(&mut state, other, 100);
            assert_eq!((state.window, state.until_ms), (16, 0));
        }
        withdraw(&mut state, 16, 100);
        withdraw(&mut state, 16, 115);
        assert_eq!((state.window, state.until_ms), (0, 117));
        assert!(!resume_root(&mut state, 116));
        assert!(resume_root(&mut state, 117));
        assert!(!resume_root(&mut state, 118));
    }

    #[test]
    fn compositor_takes_over_without_an_extra_frame_or_a_late_redraw() {
        let mut state = Withdrawal::default();
        root_owner(&mut state, 21);
        withdraw(&mut state, 21, 150);
        root_owner(&mut state, 0);
        assert_eq!(state.until_ms, 0);
        withdraw(&mut state, 21, 155);
        assert!(!resume_root(&mut state, 200));
        root_owner(&mut state, 21);
        withdraw(&mut state, 21, 300);
        assert!(resume_root(&mut state, 335));
    }
}
