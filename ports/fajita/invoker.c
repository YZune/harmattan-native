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

#define SPLASH "/usr/share/themes/blanco/meegotouch/images/splash/meegotouch-"
#define CALC "/usr/bin/calc"
#define NOTES "/usr/bin/notes"
#define TIME_APP "/usr/bin/clock"
#define ORGANISER "/usr/bin/organiser"
#define SETTINGS "/usr/bin/fajita-settings"
#define DCP "/usr/bin/duicontrolpanel.launch"
enum app { UNKNOWN, CALCULATOR, NOTEPAD, TIMEKEEPER, CALENDAR, DEVICE_SETTINGS, CONTROL_PANEL };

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
    if ((n == 4 || (n == 5 && !strcmp(arg[3], "-servicefw"))) &&
        !strcmp(arg[0], "--type=m") && !strcmp(arg[1], "--splash=" SPLASH "settings-splash.jpg") &&
        !strcmp(arg[2], DCP) && !strcmp(arg[n - 1], "-outprocess"))
        return CONTROL_PANEL;
#endif
#endif
    return UNKNOWN;
}

#ifndef CHECK_INVOKER
int main(int argc, char **argv) {
    if (argc < 1)
        return 64;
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
                                        , DCP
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
    if (which == CONTROL_PANEL) {
        /* Use DCP's native in-process mode. All included applets run as the
         * same unprivileged user and share one task and navigation stack. */
        if (access("/run/loaded", F_OK) || getuid() != 1000 ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-dcp.so", 1))
            return 69;
        setenv("QT_IM_MODULE", "FajitaTouch", 1);
        execl(app, name, "-local-theme", "-graphicssystem", "raster", "-target", "DefaultPortrait",
              "-fixed-orientation", "0", argc == 6 ? "-servicefw" : NULL, (char *)NULL);
        return 127;
    }
#endif
#endif
    const char *option = which == NOTEPAD ? "-showWindow" : NULL;
    if (which == CALENDAR && argc == 4)
        option = "-prestart";
    execl(app, name, "-local-theme", "-graphicssystem", "raster", "-target", "DefaultPortrait",
          "-fullscreen", "-fixed-orientation", "0", option, (char *)NULL);
    return 127;
}
#endif
