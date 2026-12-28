// SPDX-License-Identifier: GPL-2.0-or-later
//! Daily RAM startup. The hardware service starts its kernel writers before
//! the first samples arrive. Stock blocking readers can open at that point.
//! Leave the original animation and service checks behind the sensor
//! barrier. A timeout still follows the serial path for diagnostics.

const PREPARE: u8 = 1;
const DESKTOP: u8 = 2;

#[unsafe(no_mangle)]
pub extern "C" fn fajita_startup_step(state: &mut u8, writers: bool, complete: bool) -> u8 {
    let mut ready = 0;
    if writers || complete {
        ready |= PREPARE;
    }
    if complete {
        ready |= DESKTOP;
    }
    let start = ready & !*state;
    *state |= start;
    start
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preparation_overlaps_sensor_warmup() {
        let mut state = 0;
        assert_eq!(fajita_startup_step(&mut state, false, false), 0);
        assert_eq!(fajita_startup_step(&mut state, true, false), PREPARE);
        assert_eq!(fajita_startup_step(&mut state, true, false), 0);
        assert_eq!(fajita_startup_step(&mut state, true, true), DESKTOP);
        assert_eq!(fajita_startup_step(&mut state, true, true), 0);
    }

    #[test]
    fn completed_wait_also_allows_the_original_serial_start() {
        let mut state = 0;
        assert_eq!(
            fajita_startup_step(&mut state, false, true),
            PREPARE | DESKTOP
        );
        assert_eq!(fajita_startup_step(&mut state, true, true), 0);
    }
}
