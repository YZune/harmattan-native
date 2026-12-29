/* SPDX-License-Identifier: GPL-2.0-or-later
 * The N9 Qt metacall passes the MApplicationWindow object and the
 * orientation enum unchanged. Only the derived slot has no definition.
 * Let the original MWindow implementation own orientation and signals. */
extern void window_angle(void *, int)
    __asm__("_ZN7MWindow19setOrientationAngleEN1M16OrientationAngleE");
void lock_angle(void *, int)
    __asm__("_ZN10LockWindow19setOrientationAngleEN1M16OrientationAngleE");

void lock_angle(void *window, int angle) {
    window_angle(window, angle);
}
