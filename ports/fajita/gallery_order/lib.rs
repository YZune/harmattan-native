// SPDX-License-Identifier: GPL-2.0-or-later
//! Only the original miner creates photo resources. Publish one more
//! equal-date JPEG after the previous one has a complete, visible row.
#![cfg_attr(not(test), no_std)]

fn ordered(
    total: u32,
    tied: u32,
    mut count: impl FnMut(bool) -> i32,
    mut present: impl FnMut(u32) -> i32,
    mut publish: impl FnMut(u32) -> i32,
) -> i32 {
    if tied == 0 || tied > total {
        return 8;
    }
    let mut last = 0;
    let mut wait = false;
    loop {
        let rows = count(wait);
        wait = true;
        if rows == -1 {
            // Only report the ordinal of the pending observation.
            return 20 + last as i32;
        }
        let Ok(rows) = u32::try_from(rows) else {
            return 29;
        };
        let expected = total - tied + 1 + last;
        if rows < expected {
            continue;
        }
        if rows != expected {
            return 27;
        }
        match present(last) {
            1 => {}
            -1 => return 29,
            _ => return 28,
        }
        last += 1;
        if last == tied {
            return 0;
        }
        let status = publish(last);
        if status != 0 {
            return status;
        }
    }
}

#[cfg(not(test))]
mod arm {
    use core::ffi::c_void;

    unsafe extern "C" {
        fn gallery_count(timer: *mut c_void, wait: bool) -> i32;
        fn gallery_present(index: u32) -> i32;
        fn gallery_publish(index: u32) -> i32;
        fn abort() -> !;
    }

    #[unsafe(no_mangle)]
    unsafe extern "C" fn gallery_ordered(timer: *mut c_void, total: u32, tied: u32) -> i32 {
        // SAFETY: the synchronous Qt caller keeps its elapsed timer alive.
        // The callbacks take indices in its fixed seven-name table.
        super::ordered(
            total,
            tied,
            |wait| unsafe { gallery_count(timer, wait) },
            |i| unsafe { gallery_present(i) },
            |i| unsafe { gallery_publish(i) },
        )
    }

    #[panic_handler]
    fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
        unsafe { abort() }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn waits_for_all_dated_photos_and_each_tied_predecessor() {
        let mut replies = [0, 17, 23, 24, 24, 25, 26, 27, 28, 28, 29, 30].into_iter();
        let mut names = Vec::new();
        let mut sent = Vec::new();
        let mut polled = false;
        assert_eq!(
            ordered(
                30,
                7,
                |wait| {
                    assert_eq!(wait, polled);
                    polled = true;
                    replies.next().unwrap()
                },
                |i| {
                    names.push(i);
                    1
                },
                |i| {
                    sent.push(i);
                    0
                }
            ),
            0
        );
        assert_eq!(names, [0, 1, 2, 3, 4, 5, 6]);
        assert_eq!(sent, [1, 2, 3, 4, 5, 6]);
    }

    #[test]
    fn missing_wrong_early_and_duplicate_rows_never_release_the_next_photo() {
        for (first, expected) in [(-2, 29), (-1, 20), (0, 20), (23, 20), (25, 27), (30, 27)] {
            let mut rows = [first, -1].into_iter();
            assert_eq!(
                ordered(30, 7, |_| rows.next().unwrap(), |_| panic!(), |_| panic!()),
                expected
            );
        }
        for i in 0..7 {
            let mut rows = 24..24 + i;
            assert_eq!(
                ordered(30, 7, |_| rows.next().unwrap_or(-1), |_| 1, |_| 0),
                20 + i
            );
            for (count, expected) in [(-1, 29), (0, 28), (2, 28)] {
                let mut rows = 24..=30;
                assert_eq!(
                    ordered(
                        30,
                        7,
                        |_| rows.next().unwrap(),
                        |n| if n as i32 == i { count } else { 1 },
                        |n| {
                            assert!(n as i32 <= i);
                            0
                        }
                    ),
                    expected
                );
            }
        }
        for failure in 1..7 {
            for status in 30..=33 {
                let mut rows = 24..=30;
                assert_eq!(
                    ordered(
                        30,
                        7,
                        |_| rows.next().unwrap(),
                        |_| 1,
                        |n| if n < failure { 0 } else { status }
                    ),
                    status
                );
            }
        }
    }
}
