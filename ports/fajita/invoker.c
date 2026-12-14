/* Handle only the selected retail desktop and D-Bus launch descriptions.
 * The real application owns its window, D-Bus name and data. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>
#include "locale_mode.h"
#ifdef WITH_RETAIL_UI
#include <sys/stat.h>
#include "screen.h"
#ifdef WITH_RESIDENT
#include "power_menu.h"
#endif
#endif

#define SPLASH "/usr/share/themes/blanco/meegotouch/images/splash/meegotouch-"
#define CALC "/usr/bin/calc"
#define NOTES "/usr/bin/notes"
#include "canvas.h"
#define TIME_APP "/usr/bin/clock"
#define ORGANISER "/usr/bin/organiser"
#define SETTINGS "/usr/bin/fajita-settings"
#define DCP "/usr/bin/duicontrolpanel.launch"
#define CONTACTS "/usr/bin/contacts"
#define GALLERY "/usr/bin/gallery"
#define MUSIC "/usr/bin/music-suite"
#define USER_GUIDE "/usr/bin/userguide"
enum app { UNKNOWN, CALCULATOR, NOTEPAD, TIMEKEEPER, CALENDAR, DEVICE_SETTINGS, CONTROL_PANEL,
           ADDRESS_BOOK, PHOTOS, GUIDE, MUSIC_SUITE };

static enum app recognize(int n, char **arg) {
    if (n == 4 && !strcmp(arg[0], "--splash") && !strcmp(arg[1], SPLASH "calculator-splash.jpg") &&
        !strcmp(arg[2], "--type=m") && !strcmp(arg[3], CALC))
        return CALCULATOR;
    if ((n == 5 || (n == 6 && !strcmp(arg[5], "%U"))) && !strcmp(arg[0], "--wait-term") &&
        !strcmp(arg[1], "--delay=10") && !strcmp(arg[2], "--type=m") && !strcmp(arg[3], NOTES) &&
        !strcmp(arg[4], "-showWindow"))
        return NOTEPAD;
    if (n == 6 && !strcmp(arg[0], "--splash=" SPLASH "notes-splash.jpg") &&
        !strcmp(arg[1], "--splash-landscape=" SPLASH "notes-splash-landscape.jpg") &&
        !strcmp(arg[2], "--wait-term") && !strcmp(arg[3], "--delay=10") &&
        !strcmp(arg[4], "--type=m") && !strcmp(arg[5], NOTES))
        return NOTEPAD;
#if defined(WITH_ORGANISER) || defined(WITH_CLOCK)
    if (n == 5 && !strcmp(arg[0], "--single-instance") && !strcmp(arg[1], "--splash") &&
        !strcmp(arg[2], SPLASH "clock-splash.jpg") && !strcmp(arg[3], "--type=m") &&
        !strcmp(arg[4], TIME_APP))
        return TIMEKEEPER;
#endif
#ifdef WITH_ORGANISER
    if ((n == 2 || (n == 3 && !strcmp(arg[2], "-prestart"))) && !strcmp(arg[0], "--type=m") &&
        !strcmp(arg[1], ORGANISER))
        return CALENDAR;
#endif
#ifdef WITH_HARDWARE
    if (n == 2 && !strcmp(arg[0], "--type=m") && !strcmp(arg[1], SETTINGS))
        return DEVICE_SETTINGS;
#ifdef WITH_RETAIL_UI
    if (n == 2 && !strcmp(arg[0], "--type=m") && !strcmp(arg[1], CONTACTS))
        return ADDRESS_BOOK;
    if (n == 2 && !strcmp(arg[0], "--type=m") && !strcmp(arg[1], GALLERY))
        return PHOTOS;
    if (n == 6 && !strcmp(arg[0], "--global-syms") && !strcmp(arg[1], "--single-instance") &&
        !strcmp(arg[2], "--type=m") && !strcmp(arg[3], "--splash") &&
        !strcmp(arg[4], SPLASH "music-splash.jpg") && !strcmp(arg[5], MUSIC))
        return MUSIC_SUITE;
    if (n == 3 && !strcmp(arg[0], "--type=m") && !strcmp(arg[1], USER_GUIDE) &&
        !strcmp(arg[2], "-mainpage"))
        return GUIDE;
    if ((n == 4 || (n == 5 && !strcmp(arg[3], "-servicefw"))) &&
        !strcmp(arg[0], "--type=m") && !strcmp(arg[1], "--splash=" SPLASH "settings-splash.jpg") &&
        !strcmp(arg[2], DCP) && !strcmp(arg[n - 1], "-outprocess"))
        return CONTROL_PANEL;
#endif
#endif
    return UNKNOWN;
}

#ifdef WITH_RETAIL_UI
/* A shared connection needs the server GUID when DCP recreates its
 * volume widget. The file can supply a hex ID, never a socket address. */
static int volume_env(const char *path) {
    char address[sizeof(VOLUME_ADDRESS ",guid=") + 32] = VOLUME_ADDRESS ",guid=";
    char *id = address + strlen(address);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    int valid = 0;
    if (fd >= 0) {
        struct stat st;
        valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && read(fd, id, 33) == 32 &&
                strspn(id, "0123456789abcdef") == 32;
        close(fd);
    }
    return setenv("PULSE_DBUS_SERVER", valid ? address : VOLUME_ADDRESS, 1);
}
#endif
#ifndef CHECK_INVOKER
int main(int argc, char **argv) {
    if (argc < 1)
        return 64;
#ifdef WITH_RESIDENT
    if (argc == 3 && !strcmp(argv[1], "--type=m") && !strcmp(argv[2], POWER_PROGRAM)) {
        int fd = open(POWER_SHOW_FILE, O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_CREAT | O_EXCL, 0600);
        if (fd >= 0)
            return close(fd) ? 1 : 0;
        return errno == EEXIST ? 0 : 1;
    }
#endif
    int logfd = open("/tmp/invoker.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    enum app which = recognize(argc - 1, argv + 1);
    if (!which) {
        dprintf(logfd, "Unknown invoker command argc=%d\n", argc);
        return 64;
    }
    static const char *const apps[] = {NULL, CALC, NOTES, TIME_APP, ORGANISER
#ifdef WITH_HARDWARE
                                        , SETTINGS
#ifdef WITH_RETAIL_UI
                                        , DCP, CONTACTS, GALLERY, USER_GUIDE, MUSIC
#endif
#endif
    };
    const char *app = apps[which];
    const char *name = strrchr(app, '/') + 1;
    char lock_path[80], raise_path[80], log_path[80];
    snprintf(lock_path, sizeof lock_path, "/tmp/%s.lock", name);
    snprintf(raise_path, sizeof raise_path, "/tmp/raise.%s", name);
    snprintf(log_path, sizeof log_path, "/tmp/%s.log", name);
    /* Retain the descriptor across exec. The kernel drops the lock on exit. */
    int lock = open(lock_path, O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    if (lock < 0)
        return 65;
    if (flock(lock, LOCK_EX | LOCK_NB)) {
        if (errno != EWOULDBLOCK)
            return 66;
        int fd = open(raise_path, O_CREAT | O_TRUNC | O_WRONLY | O_NOFOLLOW, 0600);
        if (fd < 0)
            return 67;
        close(fd);
        dprintf(logfd, "Raise %s\n", app);
        return 0;
    }
    dprintf(logfd, "Launch %s pid=%d\n", app, (int)getpid());
    if (ftruncate(lock, 0) || dprintf(lock, "%d\n", (int)getpid()) <= 0)
        return 68;
    setenv("HOME", "/home/user", 1);
    setenv("DISPLAY", ":0", 1);
    setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
    setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
    setenv("LANG", SESSION_LANG, 1);
    setenv("LC_ALL", SESSION_LANG, 1);
    setenv("QT_GRAPHICSSYSTEM", "raster", 1);
    setenv("M_FORCE_LOCAL_THEME", "1", 1);
    setenv("QT_PLUGIN_PATH", "/usr/lib/qt4/plugins", 1);
#ifdef WITH_IME
    if (which == NOTEPAD || which == CALENDAR || which == DEVICE_SETTINGS)
        setenv("QT_IM_MODULE", "MInputContext", 1);
#ifdef DIAGNOSTIC
    setenv("MALIIT_DEBUG", "1", 1);
    setenv("MIC_ENABLE_DEBUG", "1", 1);
#endif
#endif
    int out = open(log_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (out >= 0) {
        dup2(out, 1);
        dup2(out, 2);
        close(out);
    }
#ifdef WITH_HARDWARE
    if (which == DEVICE_SETTINGS) {
        execl(app, name, (char *)NULL);
        return 127;
    }
#ifdef WITH_RETAIL_UI
#ifdef WITH_MCOMPOSITOR
    if (setenv("LD_PRELOAD", RASTER_LIB, 1))
        return 69;
#endif
    if (which == ADDRESS_BOOK || which == PHOTOS || which == GUIDE || which == MUSIC_SUITE) {
        if (access("/run/loaded", F_OK) || getuid() != 1000)
            return 69;
        if (which == MUSIC_SUITE && setenv("LD_PRELOAD", "/usr/lib/libfajita-playlist.so" RASTER_EXTRA, 1))
            return 69;
        if (which == ADDRESS_BOOK && setenv("LD_PRELOAD", "/usr/lib/libfajita-contacts.so" RASTER_EXTRA, 1))
            return 69;
        setenv("QT_IM_MODULE", which == ADDRESS_BOOK ? "MInputContext" : "FajitaTouch", 1);
        execl(app, name, "-local-theme", "-graphicssystem", "raster", "-target", QT_TARGET,
              "-fixed-orientation", QT_ROTATION, which == GUIDE ? "-mainpage" : NULL, (char *)NULL);
        return 127;
    }
    if (which == CONTROL_PANEL) {
        /* Use DCP's native in-process mode. All included applets run as the
         * same unprivileged user and share one task and navigation stack. */
        if (access("/run/loaded", F_OK) || getuid() != 1000 || volume_env(VOLUME_ID) ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-dcp.so" RASTER_EXTRA, 1))
            return 69;
        setenv("QT_IM_MODULE", "FajitaTouch", 1);
        execl(app, name, "-local-theme", "-graphicssystem", "raster", "-target", QT_TARGET,
              "-fixed-orientation", QT_ROTATION, argc == 6 ? "-servicefw" : NULL, (char *)NULL);
        return 127;
    }
#endif
#endif
    const char *option = which == NOTEPAD ? "-showWindow" : NULL;
    if (which == CALENDAR && argc == 4)
        option = "-prestart";
    execl(app, name, "-local-theme", "-graphicssystem", "raster", "-target", QT_TARGET,
          "-fullscreen", "-fixed-orientation", QT_ROTATION, option, (char *)NULL);
    return 127;
}
#endif
