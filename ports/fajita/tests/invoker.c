#define CHECK_INVOKER
#ifndef WITH_CLOCK
#define WITH_ORGANISER
#endif
#define WITH_HARDWARE
#define WITH_RETAIL_UI
#define WITH_MCOMPOSITOR
#include "../invoker.c"
#include <assert.h>

static void check_volume_peer(void) {
    char path[] = "volume.id.XXXXXX";
    int file = mkstemp(path);
    const char id[] = "1234567890abcdef1234567890abcdef";
    assert(file >= 0 && write(file, id, 32) == 32);
    assert(!volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS ",guid=1234567890abcdef1234567890abcdef"));
    assert(!symlink(path, "volume.link") && !volume_env("volume.link"));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!unlink("volume.link"));
    assert(write(file, ",", 1) == 1 && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!ftruncate(file, 32) && pwrite(file, ";", 1, 5) == 1 && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
    assert(!close(file) && !unlink(path) && !volume_env(path));
    assert(!strcmp(getenv("PULSE_DBUS_SERVER"), VOLUME_ADDRESS));
}

int main(void) {
    check_volume_peer();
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
    char *music[] = {"--global-syms", "--single-instance", "--type=m", "--splash",
                     "/usr/share/themes/blanco/meegotouch/images/splash/meegotouch-music-splash.jpg",
                     "/usr/bin/music-suite", "file:///other.mp3"};
    assert(recognize(6, music) == MUSIC_SUITE);
    assert(recognize(5, music) == UNKNOWN);
    assert(recognize(7, music) == UNKNOWN);
    music[4] = SPLASH "music-player-splash.jpg";
    assert(recognize(6, music) == UNKNOWN);
    music[4] = SPLASH "music-splash.jpg";
    music[5] = NOTES;
    assert(recognize(6, music) == UNKNOWN);
    char *contacts[] = {"--type=m", CONTACTS, "-servicefw"};
    char *gallery[] = {"--type=m", GALLERY, "file:///example"};
    char *guide[] = {"--type=m", USER_GUIDE, "-mainpage", "example"};
    assert(recognize(2, contacts) == ADDRESS_BOOK);
    assert(recognize(3, contacts) == UNKNOWN);
    assert(recognize(2, gallery) == PHOTOS);
    assert(recognize(3, gallery) == UNKNOWN);
    assert(recognize(3, guide) == GUIDE);
    assert(recognize(2, guide) == UNKNOWN && recognize(4, guide) == UNKNOWN);
    guide[2] = "-open";
    assert(recognize(3, guide) == UNKNOWN);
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
