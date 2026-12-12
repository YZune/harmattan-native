#include "locale_mode.h"
static pid_t xpid, cpid, bridge;
#ifdef SYSTEM_UI
static pid_t system_ui, heartbeat;
#endif
static int exited;
static pid_t launch(const char *name, char *const args[]) {
    int f = open(name, O_WRONLY | O_CLOEXEC | O_TRUNC | O_CREAT, 0600);
    if (f < 0)
        return -1;
    pid_t pid = fork();
    if (!pid) {
        dup2(f, 1);
        dup2(f, 2);
        close(f);
        if (strcmp(args[0], "/bin/xbridge"))
            as_user();
        alarm(LIFETIME + 5);
        execv(args[0], args);
        dprintf(2, "Failed to exec %s, errno=%d\n", args[0], errno);
        _exit(127);
    }
    close(f);
    return pid;
}
#ifdef DIAGNOSTIC
static void graphics_report(void) {
    int f = open("/tmp/graphics", O_RDONLY);
    if (f < 0)
        return;
    char text[1010];
    for (int i = 0; i < 20; i++) {
        ssize_t n = read(f, text, 1000);
        if (n <= 0)
            break;
        text[n] = 0;
        say("%s", text);
    }
    close(f);
    say("\n");
}
static void process_report(int pid, const char *role, const char *library) {
    char buf[140], exe[160] = {0};
    if (pid <= 1)
        return;
    snprintf(buf, sizeof buf, "/proc/%d/exe", pid);
    if (readlink(buf, exe, sizeof exe - 1) < 0)
        return;
    struct stat st;
    if (lstat(buf, &st))
        return;
    snprintf(buf, sizeof buf, "/proc/%d/maps", pid);
    FILE *f = fopen(buf, "r");
    if (!f)
        return;
    int qt = 0, specific = 0, cpu = 0;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        qt |= strstr(line, "libQtGui.so") != NULL;
        specific |= strstr(line, library) != NULL;
        cpu |= strstr(line, "qemu") != NULL;
    }
    fclose(f);
    say("PROCESS %s %s pid=%d QtGui=%d %s=%d emulation=%d\n", role, exe, pid, qt, library, specific,
        cpu);
    say("OWNER %s pid=%d uid=%d gid=%d\n", role, pid, (int)st.st_uid, (int)st.st_gid);
}
static void mapped(const char *lock, const char *role, const char *library) {
    char buf[40] = {0};
    int pid = -1;
    if (!get(lock, buf, sizeof buf) && number(buf, &pid))
        process_report(pid, role, library);
}
static void readlog(const char *name, int max) {
    char buf[1130] = {0};
    int f = open(name, O_RDONLY);
    if (f < 0)
        return;
    int n = read(f, buf, max);
    long size = lseek(f, 0, SEEK_END);
    if (n > 0)
        say("%s: %s\n", name, buf);
    if (size > max && lseek(f, size > 1050 ? -1050 : -size, SEEK_END) >= 0) {
        int len = read(f, buf, 1050);
        if (len > 0) {
            buf[len] = 0;
            say("tail: %s\n", buf);
        }
    }
    close(f);
}
#ifdef WITH_IME
static void input_report(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f)
        return;
    char line[480];
    int kept = 0;
    while (kept < 26 && fgets(line, sizeof line, f)) {
        if (strcasestr(line, "pixmap") || strcasestr(line, "QFont"))
            continue;
        if (!strcasestr(line, "keyboard") && !strcasestr(line, "input") &&
            !strcasestr(line, "maliit") && !strcasestr(line, "activation") &&
            !strcasestr(line, "focus") && !strcasestr(line, "layout") &&
            !strcasestr(line, "debug:"))
            continue;
        say("IM(%s) %.190s\n", path, line);
        kept++;
    }
    fclose(f);
}
#endif
#endif
static void child_status(pid_t *child, const char *name) {
    if (*child <= 0)
        return;
    int status = 0;
    if (waitpid(*child, &status, WNOHANG) == *child) {
        *child = -1;
        say("EXIT %s=%d\n", name, WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status));
    }
}
static void start_view(void) {
    mkdir("/dev/shm", 01777);
    chmod("/dev/shm", 01777);
    start_log();
    setenv("DISPLAY", ":0", 1);
    setenv("PATH", "/usr/bin:/bin", 1);
    setenv("QT_GRAPHICSSYSTEM", "raster", 1);

    setenv("XDG_DATA_DIRS", "/usr/share", 1);
    setenv("XDG_CONFIG_HOME", "/home/user/.config", 1);
    setenv("XDG_CACHE_HOME", "/home/user/.cache", 1);
    setenv("XDG_DATA_HOME", "/home/user/.local/share", 1);
    setenv("QT_PLUGIN_PATH", "/usr/lib/qt4/plugins", 1);
    setenv("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/tmp/bus", 1);
    setenv("M_FORCE_LOCAL_THEME", "1", 1);
    setenv("LANG", SESSION_LANG, 1);
    setenv("LC_ALL", SESSION_LANG, 1);
    setenv("M_OUTPUT_LEVEL", "warning", 1);
#ifdef POWER_CONTEXT
    /* The unprivileged stock cache builder needs its RAM-only output directory. */
    if (chown("/usr/share/contextkit/providers", 1000, 1000))
        reboot_loader();
    int cache_ok =
        run("ContextKit directory", (char *[]){"/usr/bin/update-contextkit-providers", 0}, NULL);
    if (chown("/usr/share/contextkit/providers", 0, 0))
        reboot_loader();
    if (cache_ok) {
        pid_t provider = launch("/tmp/power.log", (char *[]){"/bin/power-context", 0});
        usleep(380000);
        child_status(&provider, "Power context");
        run("ContextKit subscriber", (char *[]){"/bin/power-context", "--check", 0},
            "CONTEXT verified capacity=");
    }
#endif
    pid_t config = launch("/tmp/gconf.log", (char *[]){"/usr/lib/gconf2/gconfd-2", 0});
    usleep(450000);
    child_status(&config, "gconf");
    run("GConf theme", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/theme/name", 0},
        "blanco");
#ifdef WITH_CHINESE
    run("Set Chinese",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/language",
                   SESSION_CATALOG, 0},
        NULL);
    run("Set dates",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/lc_time",
                   SESSION_LANG, 0},
        NULL);
    run("GConf dates", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/i18n/lc_time", 0},
        SESSION_LANG);
    /* Retain the factory English layout first. Use the two native entries
     * listed by /etc/meego-input-method-configuration/virtual-keyboard/zh. */
    char layouts[] = "/meegotouch/inputmethods/onscreen/enabled";
    run("Dual layout",
        (char *[]){"/usr/bin/gconftool-2", "-t", "list", "--list-type=string", "-s", layouts,
                   "[libmeego-keyboard.so,en_gb.xml,libmeego-keyboard.so,zh_cn_pinyin.xml]", 0},
        NULL);
    run("GConf Pinyin", (char *[]){"/usr/bin/gconftool-2", "-g", layouts, 0}, "zh_cn_pinyin.xml");
#endif
#ifdef WITH_IME
    /* XTest and the panel bridge expose one pointer. With multitouch on,
     * PR1.3 MImAbstractKeyArea ignores the core mouse press. */
    char single_key[] = "/meegotouch/inputmethods/multitouch/enabled";
    run("Single pointer",
        (char *[]){"/usr/bin/gconftool-2", "-t", "bool", "-s", single_key, "false", 0}, NULL);
    run("GConf multitouch", (char *[]){"/usr/bin/gconftool-2", "-g", single_key, 0}, "false");
#endif
#if defined(WITH_IME) && defined(DIAGNOSTIC)
    run("GConf keyboard",
        (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/inputmethods/onscreen/active", 0},
        "libmeego-keyboard.so");
    run("GConf locale", (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/i18n/language", 0},
        SESSION_CATALOG);
#endif
    run("PR1.3 services",
        (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.ListNames", 0},
        "org.gnome.GConf");
    pid_t mapper = launch("/tmp/mapper.log", (char *[]){"/usr/bin/mservicemapper", 0});
    usleep(300000);
    child_status(&mapper, "mapper");
    run("PR1.3 service mapper",
        (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.ListNames", 0},
        "com.nokia.MServiceFw");
    xpid = launch("/tmp/xserver.log",
                  (char *[]){"/usr/bin/Xvfb", ":0", "-screen", "0", "480x854x24", "-dpi", "254",
                             "-nolisten", "tcp", "-noreset", "-nocursor", "-extension", "GLX",
                             "-fp", "built-ins", 0});
    for (int i = 0; i < 55; i++) {
        if (!access("/tmp/.X11-unix/X0", F_OK))
            break;
        child_status(&xpid, "server");
        if (xpid <= 0)
            return;
        usleep(50000);
    }
    usleep(250000);
    child_status(&xpid, "server");
    if (xpid <= 0)
        return;
#ifdef SYSTEM_UI
    heartbeat = launch("/tmp/heartbeat.log", (char *[]){"/bin/heartbeat", 0});
    for (int i = 0; i < 25 && access("/dev/shm/iphb", F_OK); i++)
        usleep(20000);
    child_status(&heartbeat, "Heartbeat");
    if (heartbeat <= 0 || access("/dev/shm/iphb", F_OK))
        return;
    say("Heartbeat pid=%d\n", heartbeat);
    system_ui =
        launch("/tmp/sysuid.log", (char *[]){"/usr/bin/sysuid", "-local-theme", "-graphicssystem",
                                             "raster", "-target", "Default", 0});
    say("System UI pid=%d\n", system_ui);
    usleep(800000);
    child_status(&system_ui, "System UI");
#endif
#ifdef DIAGNOSTIC
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--automatic", 0});
#else
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--interactive", 0});
#endif
    /* Both the keyboard and Home query the window manager when connecting. */
    for (int i = 0; i < 40 && access("/tmp/stacking-ready", F_OK); i++)
        usleep(25000);
#ifdef WITH_IME
#ifdef DIAGNOSTIC
    setenv("MALIIT_DEBUG", "1", 1);
#endif
    setenv("QT_IM_MODULE", "MInputContext", 1);
    pid_t ime =
        launch("/tmp/ime.log", (char *[]){"/usr/bin/meego-im-uiserver", "-software", "-local-theme",
                                          "-graphicssystem", "raster", "-target", "DefaultPortrait",
                                          "-fixed-orientation", "0", 0});
    unsetenv("QT_IM_MODULE");
    if (ime > 0) {
        char pid[40];
        snprintf(pid, sizeof pid, "%d", ime);
        int f = open("/tmp/ime.pid", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (f >= 0) {
            write(f, pid, strlen(pid));
            close(f);
        }
    }
    usleep(700000);
    child_status(&ime, "Maliit");
#endif
#ifdef TOUCH_CONTEXT
    setenv("QT_IM_MODULE", "FajitaTouch", 1);
#endif
    cpid = launch("/tmp/home.log",
                  (char *[]){"/usr/bin/meegotouchhome", "-local-theme", "-graphicssystem", "raster",
                             "-target", "DefaultPortrait", "-fullscreen", "-fixed-orientation", "0",
                             0});
    say("X pid=%d Home pid=%d bridge pid=%d\n", xpid, cpid, bridge);
#ifdef TOUCH_CONTEXT
    unsetenv("QT_IM_MODULE");
#endif
}
static void check_view(void) {
    if (exited)
        return;
    pump_log();
    child_status(&xpid, "server");
    child_status(&cpid, "Home");
    child_status(&bridge, "bridge");
    char msg[256] = {0};
    static char previous[256];
    if (!get("/tmp/panel", msg, sizeof msg) && strcmp(msg, previous)) {
        strcpy(previous, msg);
        if (used < 5800)
            say("%s\n", msg);
    }
    if (xpid <= 0 || cpid <= 0 || bridge <= 0) {
#ifndef PANEL_REPORT
        printlog();
#endif
#ifdef DIAGNOSTIC
        readlog("/tmp/gconf.log", 420);
        readlog("/tmp/mapper.log", 550);
        if (xpid <= 0)
            readlog("/tmp/xserver.log", 540);
        readlog("/tmp/invoker.log", 800);
        graphics_report();
        readlog("/tmp/calc.log", 550);
        readlog("/tmp/notes.log", 640);
        readlog("/tmp/home.log", 820);
#ifdef POWER_CONTEXT
        readlog("/tmp/power.log", 550);
#endif
        process_report(cpid, "Home", "libmeegotouchhome");
#ifdef TOUCH_CONTEXT
        process_report(cpid, "Touch", "libfajitatouch");
#endif
#ifdef SYSTEM_UI
        child_status(&system_ui, "System UI");
        child_status(&heartbeat, "Heartbeat");
        readlog("/tmp/heartbeat.log", 960);
        process_report(system_ui, "SystemUI", "libmeegotouchcore");
        readlog("/tmp/sysuid.log", 800);
        run("Status bar owner",
            (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                       "org.freedesktop.DBus.GetConnectionUnixProcessID",
                       "com.meego.core.MStatusBar", 0},
            "");
        run("Status bar pixmap",
            (char *[]){"/usr/bin/qdbus", "com.meego.core.MStatusBar", "/statusbar",
                       "com.meego.core.MStatusBar.sharedPixmapHandle", 0},
            "");
#endif
        mapped("/tmp/calc.lock", "Calc", "libmeegotouchcore");
        mapped("/tmp/notes.lock", "Notes", "libminputcontext");
#ifdef WITH_ORGANISER
        mapped("/tmp/clock.lock", "Clock", "libclockwidgets");
        mapped("/tmp/organiser.lock", "Calendar", "liborganiser");
        readlog("/tmp/clock.log", 560);
        readlog("/tmp/organiser.log", 1050);
#endif
#ifdef WITH_IME
        mapped("/tmp/ime.pid", "IME", "libmeego-keyboard");
#ifdef WITH_CHINESE
        mapped("/tmp/ime.pid", "Pinyin", "libmeegosogou");
        run("Current layout",
            (char *[]){"/usr/bin/gconftool-2", "-g", "/meegotouch/inputmethods/onscreen/active", 0},
            "libmeego-keyboard.so");
#endif
        run("Maliit owner",
            (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                       "org.freedesktop.DBus.GetConnectionUnixProcessID", "org.maliit.server", 0},
            "");
        readlog("/tmp/ime.log", 700);
        input_report("/tmp/ime.log");
        input_report("/tmp/notes.log");
        run("Maliit address",
            (char *[]){"/usr/bin/qdbus", "org.maliit.server", "/org/maliit/server/address",
                       "org.freedesktop.DBus.Properties.Get", "org.maliit.Server.Address",
                       "address", 0},
            "unix:");
        run("Maliit on bus",
            (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                       "org.freedesktop.DBus.ListNames", 0},
            "org.maliit.server");
#endif
        run("Notes storage", (char *[]){"/bin/notes-read", 0}, "N00_NOTES_COUNT");
#endif
        exited = 1;
    }
}
#ifdef WITH_USB
static void send_frame(void) {
    char buf[sizeof report + 128];
    int len =
        snprintf(buf, sizeof buf, "\n---BEGIN %s---\n%s---END %s---\n", RUN_ID, report, RUN_ID);
    long deadline = ms() + 250;
    int offset = 0;
    while (offset < len && ms() < deadline) {
        int n = write(port, buf + offset, len - offset);
        if (n > 0)
            offset += n;
        else if (n < 0 && errno != EAGAIN && errno != EINTR) {
            close(port);
            port = -1;
            break;
        } else
            usleep(3000);
    }
}
#endif
#ifdef DIAGNOSTIC
#include "capture_limits.h"
static void send_preview(void) {
    static int screen;
    if (port < 0 || screen >= FRAME_COUNT_LIMIT)
        return;
    char path[40], header[80];
    snprintf(path, sizeof path, "/tmp/screen%d", screen);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return;
    static unsigned char data[FRAME_BYTES_LIMIT];
    int n = read(fd, data, sizeof data);
    close(fd);
    if (n < 57)
        return;
    int len = snprintf(header, sizeof header, "\n---PNG %s %d %d---\n", RUN_ID, screen, n);
    if (write(port, header, len) != len)
        return;
    int offset = 0;
    long deadline = ms() + 1700;
    while (offset < n && ms() < deadline) {
        int sent = write(port, data + offset, n - offset);
        if (sent > 0)
            offset += sent;
        else if (sent < 0 && errno != EAGAIN && errno != EINTR)
            break;
        else
            usleep(2000);
    }
    if (offset == n)
        screen++;
}
#endif
