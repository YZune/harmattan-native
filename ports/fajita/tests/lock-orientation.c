/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>

extern void derived(void *, int) __asm__("_ZN10LockWindow19setOrientationAngleEN1M16OrientationAngleE");
void original(void *, int) __asm__("_ZN7MWindow19setOrientationAngleEN1M16OrientationAngleE");

static void *receiver;
static int value, count;

void original(void *window, int angle) {
    receiver = window;
    value = angle;
    ++count;
}

int main(void) {
    int windows[4];
    for (int i = 0; i < 4; ++i) {
        derived(&windows[i], 90 * i);
        assert(receiver == &windows[i] && value == 90 * i && count == i + 1);
    }
    return 0;
}
