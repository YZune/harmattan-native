// SPDX-License-Identifier: GPL-2.0-or-later
//! The stock lease and GPRS clients run under the private PR1.3 /sys.
//! Publish only live kernel files. No cached state or device directory.
use core::ffi::CStr;

type Path = &'static CStr;
type Leaf = (Path, Path, Path);

const CARRIER: [Leaf; 1] = [(
    c"/sys/class/net/wlan0/carrier",
    c"/run/pr13/net/wlan0/carrier",
    c"/proc/1/root/sys/class/net/wlan0/carrier",
)];
const COUNTERS: [Leaf; 2] = [
    (
        c"/sys/class/net/rmnet0/statistics/rx_bytes",
        c"/run/pr13/net/rmnet0/statistics/rx_bytes",
        c"/proc/1/root/sys/class/net/rmnet0/statistics/rx_bytes",
    ),
    (
        c"/sys/class/net/rmnet0/statistics/tx_bytes",
        c"/run/pr13/net/rmnet0/statistics/tx_bytes",
        c"/proc/1/root/sys/class/net/rmnet0/statistics/tx_bytes",
    ),
];

fn update(
    leaves: &[Leaf],
    attach: bool,
    mut bind: impl FnMut(Path, Path) -> bool,
    mut visible: impl FnMut(Path, Path) -> bool,
    mut detach: impl FnMut(Path) -> bool,
) -> bool {
    let mut mounted = leaves.len();
    if attach {
        mounted = 0;
        for &(src, dst, guest) in leaves {
            if !bind(src, dst) {
                break;
            }
            mounted += 1;
            if !visible(src, guest) {
                break;
            }
            if mounted == leaves.len() {
                return true;
            }
        }
    }
    let mut ok = !attach;
    for &(_, dst, _) in leaves[..mounted].iter().rev() {
        ok &= detach(dst);
    }
    ok
}

#[cfg(not(test))]
fn publish(leaves: &[Leaf], attach: bool) -> bool {
    use core::ffi::c_char;
    unsafe extern "C" {
        fn network_bind(src: *const c_char, dst: *const c_char) -> i32;
        fn network_visible(src: *const c_char, guest: *const c_char) -> i32;
        fn umount2(path: *const c_char, flags: i32) -> i32;
    }
    // SAFETY: all arguments come from the fixed tables above. The hardware
    // loop owns the mountpoints and is the only publisher. MNT_DETACH drops
    // the old view before a subsequent link can acquire the same name.
    unsafe {
        update(
            leaves,
            attach,
            |src, dst| network_bind(src.as_ptr(), dst.as_ptr()) == 1,
            |src, guest| network_visible(src.as_ptr(), guest.as_ptr()) == 1,
            |dst| umount2(dst.as_ptr(), 2) == 0,
        )
    }
}

#[cfg(not(test))]
#[unsafe(no_mangle)]
pub extern "C" fn baseband_carrier() -> i32 {
    i32::from(publish(&CARRIER, true))
}

#[cfg(not(test))]
pub fn counters(attach: bool) -> bool {
    publish(&COUNTERS, attach)
}

#[test]
fn only_verified_mounts_can_be_handed_off() {
    assert!(update(
        &CARRIER,
        true,
        |src, dst| src == c"/sys/class/net/wlan0/carrier" && dst == c"/run/pr13/net/wlan0/carrier",
        |_, guest| guest == c"/proc/1/root/sys/class/net/wlan0/carrier",
        |_| panic!()
    ));
    for (bind, visible, expected) in [(0, 2, 0), (1, 2, 1), (2, 0, 1), (2, 1, 2), (2, 2, 0)] {
        let mut removed = Vec::new();
        let result = update(
            &COUNTERS,
            true,
            |src, _| COUNTERS[..bind].iter().any(|leaf| leaf.0 == src),
            |_, guest| COUNTERS[..visible].iter().any(|leaf| leaf.2 == guest),
            |dst| {
                removed.push(dst);
                true
            },
        );
        assert_eq!(result, bind == 2 && visible == 2);
        assert_eq!(
            removed,
            COUNTERS[..expected]
                .iter()
                .rev()
                .map(|leaf| leaf.1)
                .collect::<Vec<_>>()
        );
    }
}

#[test]
fn disconnect_removes_both_counters_even_on_error() {
    for clean in [true, false] {
        let mut removed = Vec::new();
        assert_eq!(
            update(
                &COUNTERS,
                false,
                |_, _| panic!(),
                |_, _| panic!(),
                |dst| {
                    removed.push(dst);
                    clean || removed.len() != 1
                }
            ),
            clean
        );
        assert_eq!(removed, [COUNTERS[1].1, COUNTERS[0].1]);
    }
}
