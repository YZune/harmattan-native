#define CHECK_INVOKER
#ifndef WITH_CLOCK
#define WITH_ORGANISER
#endif
#define WITH_HARDWARE
#define WITH_RETAIL_UI
#include "../invoker.c"
#include <assert.h>
int main(void) {
    char *a[] = {"--splash", SPLASH "calculator-splash.jpg", "--type=m", CALC, "other"};
    char *b[] = {"--wait-term", "--delay=10", "--type=m", NOTES, "-showWindow", "%U"};
    char *c[] = {"--splash=" SPLASH "notes-splash.jpg",
                 "--splash-landscape=" SPLASH "notes-splash-landscape.jpg",
                 "--wait-term",
                 "--delay=10",
                 "--type=m",
                 NOTES};
    char *settings[] = {"--type=m", SETTINGS, "--check"};
    assert(recognize(2, settings) == DEVICE_SETTINGS);
    assert(recognize(3, settings) == UNKNOWN);
    char *dcp[] = {"--type=m", "--splash=" SPLASH "settings-splash.jpg", DCP, "-outprocess"};
    char *service[] = {dcp[0], dcp[1], DCP, "-servicefw", "-outprocess", "extra"};
    assert(recognize(4, dcp) == CONTROL_PANEL);
    assert(recognize(5, service) == CONTROL_PANEL);
    assert(recognize(6, service) == UNKNOWN);
    assert(recognize(4, service) == UNKNOWN);
    service[3] = "-appletloader";
    assert(recognize(5, service) == UNKNOWN);
    dcp[2] = "/usr/bin/other";
    assert(recognize(4, dcp) == UNKNOWN);
    assert(recognize(0, NULL) == UNKNOWN);
    assert(recognize(4, a) == CALCULATOR);
    assert(recognize(5, a) == UNKNOWN);
    assert(recognize(4, b) == UNKNOWN);
    assert(recognize(5, b) == NOTEPAD);
    assert(recognize(6, b) == NOTEPAD);
    assert(recognize(6, c) == NOTEPAD);
    char *clock[] = {"--single-instance", "--splash", SPLASH "clock-splash.jpg", "--type=m",
                     TIME_APP};
    char *calendar[] = {"--type=m", ORGANISER, "-prestart"};
    assert(recognize(5, clock) == TIMEKEEPER);
    assert(recognize(4, clock) == UNKNOWN);
#ifdef WITH_ORGANISER
    assert(recognize(2, calendar) == CALENDAR);
    assert(recognize(3, calendar) == CALENDAR);
#else
    assert(recognize(2, calendar) == UNKNOWN);
    assert(recognize(3, calendar) == UNKNOWN);
#endif
    calendar[2] = "-other";
    assert(recognize(3, calendar) == UNKNOWN);
    clock[4] = "/bin/busybox";
    assert(recognize(5, clock) == UNKNOWN);
    a[3] = "/bin/sh";
    assert(recognize(4, a) == UNKNOWN);
    b[5] = "file:///";
    assert(recognize(6, b) == UNKNOWN);
    c[0] = "--splash=other";
    assert(recognize(6, c) == UNKNOWN);
    puts("PASS exact desktop and service invocations");
}
