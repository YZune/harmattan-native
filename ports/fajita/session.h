#include "locale_mode.h"
#include "canvas.h"
static pid_t xpid, cpid, bridge;
#ifdef WITH_RETAIL_UI
#include <sched.h>
#include "render_cores.h"
#ifdef WITH_MCOMPOSITOR
#include "compositor_session.h"
#endif

/* Restrict the rendering path to the fast cluster only on the expected
 * topology. The kernel still controls frequencies, cooling and scheduling. */
static void render_affinity(void) {
    pid_t clients[] = {cpid, xpid, bridge,
#ifdef WITH_MCOMPOSITOR
                       compositor_pid, gles_pid,
#endif
    };
    cpu_set_t cpus;
    int capacity[8] = {0};
    unsigned allowed = 0xff;
    for (unsigned j = 0; j < sizeof clients / sizeof clients[0]; ++j) {
        if (clients[j] <= 0 || sched_getaffinity(clients[j], sizeof cpus, &cpus))
            return;
        for (unsigned i = 0; i < 8; ++i)
            if (!CPU_ISSET(i, &cpus))
                allowed &= ~(1u << i);
    }
    for (unsigned i = 0; i < 8; ++i) {
        if (!(allowed & (1u << i)))
            continue;
        char path[96], value[24];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%u/cpu_capacity", i);
        if (get(path, value, sizeof value) || !number(value, &capacity[i]))
            return;
    }
    unsigned mask = render_mask(allowed, capacity);
    if (!mask)
        return;
    CPU_ZERO(&cpus);
    for (unsigned i = 0; i < 8; ++i)
        if (mask & (1u << i))
            CPU_SET(i, &cpus);
    int count = 0;
    for (unsigned j = 0; j < sizeof clients / sizeof clients[0]; ++j)
        count += !sched_setaffinity(clients[j], sizeof cpus, &cpus);
    say("CPU render_mask=%x clients=%d\n", mask, count);
}

static int screen_pair[2] = {-1, -1};
static int card_pair[2] = {-1, -1};
static void pass_card_socket(int end) {
    if (end < 0)
        return;
    int fd = fcntl(end, F_DUPFD, 3);
    if (fd < 0)
        return;
    char number[16];
    snprintf(number, sizeof number, "%d", fd);
    if (setenv("FAJITA_CARD_FD", number, 1))
        close(fd);
}

static pid_t screen_service, gallery_index, store, cards, renderer;
static int send_screen_key(void) {
    unsigned char event = SCREEN_KEY;
    return send(screen_pair[0], &event, 1, MSG_NOSIGNAL) == 1;
}
#endif
#ifdef SYSTEM_UI
static pid_t system_ui, heartbeat;
#endif
static int exited;
#ifdef WITH_RESIDENT
#include "power_menu.h"
static int menu_input = -1;
#endif
static pid_t launch(const char *name, char *const args[]) {
    int f = open(name, O_WRONLY | O_CLOEXEC | O_TRUNC | O_CREAT, 0600);
    if (f < 0)
        return -1;
    pid_t pid = fork();
    if (!pid) {
        dup2(f, 1);
        dup2(f, 2);
        close(f);
#ifdef WITH_RETAIL_UI
        if ((!strcmp(args[0], "/bin/screen-service") && dup2(screen_pair[0], 0) < 0) ||
            (!strcmp(args[0], "/bin/xbridge") && dup2(screen_pair[1], 0) < 0))
            _exit(125);
#endif
#ifdef WITH_RESIDENT
        if (!strcmp(args[0], POWER_PROGRAM) && dup2(menu_input, 0) < 0)
            _exit(125);
#endif
        if (strcmp(args[0], "/bin/xbridge"))
            as_user();
#ifdef WITH_MCOMPOSITOR
        bind_gles(args[0]);
        if (!strcmp(args[0], "/usr/bin/meego-im-uiserver") &&
            (getuid() != 1000 || setenv("LD_PRELOAD", RASTER_LIB, 1)))
            _exit(125);
#endif
#ifdef WITH_RETAIL_UI
        if (!strcmp(args[0], "/usr/bin/tracker-sparql") && !seed_pictures())
            _exit(124);
        if (!strcmp(args[0], "/usr/bin/meegotouchhome")) {
            if (getuid() != 1000 || setenv("LD_PRELOAD", "/usr/lib/libfajita-paint.so" RASTER_EXTRA, 1))
                _exit(125);
            pass_card_socket(card_pair[0]);
        } else if (!strcmp(args[0], "/bin/xbridge")) {
            pass_card_socket(card_pair[1]);
        }
        if (!strcmp(args[0], "/usr/bin/sysuid") &&
            (getuid() != 1000 || setenv("PULSE_DBUS_SERVER", VOLUME_ADDRESS, 1) ||
             setenv("LD_PRELOAD", "/usr/lib/libfajita-profile.so" RASTER_EXTRA, 1)))
            _exit(125);
#endif
#ifndef INSTALLED_DESKTOP
        alarm(LIFETIME + 5);
#endif
        execv(args[0], args);
        dprintf(2, "Failed to exec %s, errno=%d\n", args[0], errno);
        _exit(127);
    }
    close(f);
    return pid;
}
#if defined(DIAGNOSTIC) || defined(UI_CHECK)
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
#endif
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
#ifndef POWER_CHECK
static void mapped(const char *lock, const char *role, const char *library) {
    char buf[40] = {0};
    int pid = -1;
    if (!get(lock, buf, sizeof buf) && number(buf, &pid))
        process_report(pid, role, library);
}
#endif
#ifdef DIAGNOSTIC
#include "diagnostic_log.h"
#endif
#if defined(WITH_IME) && defined(DIAGNOSTIC)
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
#include "session_exit.h"
#ifdef WITH_RESIDENT
#include "power_service.h"
#endif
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
#ifdef WITH_RETAIL_UI
    run("Set region",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s", "/meegotouch/i18n/region",
                   SESSION_LANG, 0}, NULL);
    run("Set locale formats",
        (char *[]){"/usr/bin/gconftool-2", "-t", "string", "-s",
                   "/meegotouch/i18n/lc_numeric", SESSION_LANG,
                   "/meegotouch/i18n/lc_monetary", SESSION_LANG,
                   "/meegotouch/i18n/lc_timeformat24h", "24",
                   "/meegotouch/i18n/lc_collate", SESSION_LANG, 0}, NULL);
#endif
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
#ifdef WITH_RETAIL_UI
    store = launch("/tmp/store.log", (char *[]){"/usr/lib/tracker/tracker-store", 0});
#endif
    usleep(300000);
    child_status(&mapper, "mapper");
    run("PR1.3 service mapper",
        (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                   "org.freedesktop.DBus.ListNames", 0},
        "com.nokia.MServiceFw");
    xpid = launch("/tmp/xserver.log",
                  (char *[]){"/usr/bin/Xvfb", ":0", "-screen", "0", X_SCREEN, "-dpi", "254",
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
#ifdef WITH_RETAIL_UI
    /* Failed optional card transport leaves the original Qt path usable. */
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, card_pair))
        card_pair[0] = card_pair[1] = -1;
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, screen_pair))
        return;
    screen_service = launch("/tmp/lock-peer.log", (char *[]){"/bin/screen-service", 0});
    if (screen_service <= 0)
        return;
    usleep(200000);
    child_status(&screen_service, "screen-service");
    if (screen_service <= 0)
        return;
#ifdef WITH_MCOMPOSITOR
    if (!start_compositor())
        return;
    usleep(500000);
    poll_compositor();
    child_status(&compositor_pid, "mcompositor");
    child_status(&gles_pid, "gles-worker");
    if (compositor_pid <= 0 || gles_pid <= 0)
        return;
#endif
    setenv("QT_IM_MODULE", "FajitaTouch", 1);
#endif
    system_ui =
        launch("/tmp/sysuid.log", (char *[]){"/usr/bin/sysuid", "-local-theme", "-graphicssystem",
                                             "raster", "-target",
#ifdef WITH_RETAIL_UI
                                             QT_TARGET, "-fixed-orientation", QT_ROTATION,
#else
                                             "Default",
#endif
                                             0});
    say("System UI pid=%d\n", system_ui);
#ifdef WITH_RETAIL_UI
    unsetenv("QT_IM_MODULE");
#endif
    usleep(800000);
    child_status(&system_ui, "System UI");
#ifdef WITH_RETAIL_UI
    if (system_ui <= 0)
        return;
#endif
#endif
#ifdef UI_CHECK
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--ui-check", 0});
#elif defined(DIAGNOSTIC)
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--automatic", 0});
#else
    bridge = launch("/tmp/graphics", (char *[]){"/bin/xbridge", "--interactive", 0});
#endif
#ifdef WITH_RETAIL_UI
    close(screen_pair[1]);
    if (card_pair[1] >= 0)
        close(card_pair[1]);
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
                                          "-graphicssystem", "raster", "-target", QT_TARGET,
                                          "-fixed-orientation", QT_ROTATION, 0});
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
                             "-target", QT_TARGET, "-fullscreen", "-fixed-orientation", QT_ROTATION,
                             0});
#if defined(WITH_MCOMPOSITOR) && defined(UI_CHECK)
    process_report(compositor_pid, "Compositor", "libmcompositor.so.1");
    process_report(compositor_pid, "Swipe", "libnokiaswipeextension.so");
    process_report(compositor_pid, "Graphics", "libGLESv2.so");
    process_report(gles_pid, "Freedreno", "libgallium-25.2.7.so");
#endif
    say("X pid=%d Home pid=%d bridge pid=%d\n", xpid, cpid, bridge);
#ifdef WITH_RETAIL_UI
    if (card_pair[0] >= 0)
        close(card_pair[0]);
    render_affinity();
#endif
#ifdef TOUCH_CONTEXT
    unsetenv("QT_IM_MODULE");
#endif
}
static void check_view(void) {
    poll_display_exit();
    if (exited)
        return;
    pump_log();
    child_status(&xpid, "server");
    child_status(&cpid, "Home");
#ifdef WITH_MCOMPOSITOR
    poll_compositor();
    child_status(&compositor_pid, "mcompositor");
    child_status(&gles_pid, "gles-worker");
#endif
#ifdef WITH_RETAIL_UI
    child_status(&system_ui, "System UI");
    child_status(&store, "tracker-store");
    if (!gallery_index && !access("/run/loaded", R_OK))
        gallery_index = launch("/tmp/media-index.log", (char *[]){"/usr/bin/tracker-sparql",
                               "--update", "--file", "/etc/media.rq", 0});
    if (!renderer && !access("/run/loaded", R_OK)) {
        renderer = launch("/dev/null", (char *[]){"/usr/bin/qmafw-dbus-wrapper",
                          "/usr/lib/qmafw-plugin/libqmafw-gst-renderer-plugin.so", 0});
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
        int ids = open("/run/thread-pids", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (ids >= 0) {
            dprintf(ids, "%d %d %d %d %d\n", cpid, xpid, bridge, system_ui, renderer);
            close(ids);
        }
#endif
    }
    child_status(&renderer, "media-service");
    if (child_status(&gallery_index, "gallery-index")) {
        int fd = open("/run/index-ready", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0444);
        if (fd >= 0)
            close(fd);
        cards = launch("/dev/null", (char *[]){"/bin/events", 0});
    }
    child_status(&cards, "events");
#endif
#ifdef UI_CHECK
    static int checked, keyed;
#ifdef DESKTOP_CHECK
    static int original;
    if (!original && !access("/run/ui-first-book", F_OK)) {
        original = 1;
        mapped("/tmp/contacts.lock", "FirstBook", "libfajita-contacts.so");
    }
#endif
#ifdef POWER_CHECK
    if (!unlink("/run/ui-menu")) {
        struct screen_button simulated = {0};
        if (screen_key(&simulated, 1, 0) || screen_key(&simulated, 0, 2000) != SCREEN_MENU)
            say("UI_TEST failed=menu-key\n");
        else
            open_power_menu();
    }
#endif
    if (!keyed && !access("/run/ui-key", F_OK)) {
        keyed = 1;
        struct screen_button simulated = {0};
        if (screen_key(&simulated, 1, 0) || screen_key(&simulated, 0, 170) != SCREEN_KEY ||
            !send_screen_key())
            say("UI_TEST failed=key\n");
    }
    if (!checked && !access("/run/ui-inspect", F_OK)) {
        checked = 1;
        process_report(cpid, "HomePaint", "libfajita-paint.so");
        process_report(system_ui, "ScreenLock", "libsysuid-screenlock-nokia.so");
        process_report(system_ui, "Profile", "libfajita-profile.so");
        process_report(screen_service, "ScreenService", "libgconf-2.so");
#ifdef POWER_CHECK
        process_report(power_client, "PowerMenu", "libQtGui.so");
#elif defined(MOTION_CHECK)
        process_report(system_ui, "MotionMenu", "libstatusindicatormenu-volume-nokia.so");
        mapped("/tmp/calc.lock", "MotionCalc", "libmeegotouchcore");
        mapped("/tmp/contacts.lock", "MotionContacts", "libfajita-contacts.so");
#elif defined(DESKTOP_CHECK)
        process_report(system_ui, "StatusVolume", "libstatusindicatormenu-volume-nokia.so");
        process_report(store, "Store", "libtracker-data.so");
        mapped("/tmp/contacts.lock", "AddressBook", "libfajita-contacts.so");
        mapped("/tmp/gallery.lock", "Gallery", "libgallerycore.so");
        mapped("/tmp/userguide.lock", "Guide", "libQtWebKit.so");
#elif defined(APPS_CHECK)
        mapped("/tmp/calc.lock", "Calculator", "libmeegotouchcore");
        mapped("/tmp/music-suite.lock", "Music", "libqmafw");
        process_report(renderer, "Player", "libqmafw-gst-renderer-plugin.so");
        mapped("/tmp/notes.lock", "DailyNotes", "libminputcontext");
        mapped("/tmp/clock.lock", "Clock", "libclockwidgets");
        mapped("/tmp/organiser.lock", "Calendar", "liborganiser");
        mapped("/tmp/ime.pid", "Keyboard", "libmeego-keyboard");
#else
        mapped("/tmp/duicontrolpanel.launch.lock", "DCP", "libduicontrolpanel.so");
        mapped("/tmp/duicontrolpanel.launch.lock", "Brightness", "libdisplayapplet.so");
        mapped("/tmp/duicontrolpanel.launch.lock", "ControlPanelAdapter", "libfajita-dcp.so");
#endif
    }
#endif
    char msg[256] = {0};
    static char previous[256];
    if (!get("/tmp/panel", msg, sizeof msg) && strcmp(msg, previous)) {
        strcpy(previous, msg);
        if (used < 5800)
            say("%s\n", msg);
    }
    int stopped = xpid <= 0 || cpid <= 0 || bridge <= 0;
#ifdef WITH_MCOMPOSITOR
    stopped |= compositor_pid <= 0 || gles_pid <= 0;
#endif
#ifdef WITH_RETAIL_UI
    stopped = stopped || system_ui <= 0 || screen_service <= 0;
#endif
    if (stopped) {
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
#if defined(UI_CHECK) && defined(WITH_MCOMPOSITOR)
#include "capture_stream.h"
#endif
static void send_frame(void) {
    char buf[sizeof report + 128];
    int len =
        snprintf(buf, sizeof buf, "\n---BEGIN %s---\n%s---END %s---\n", RUN_ID, report, RUN_ID);
    long deadline = ms() + 250;
#if defined(UI_CHECK) && defined(WITH_MCOMPOSITOR)
    if (compositor_pid > 0) {
        send_record(port, buf, len, deadline);
        return;
    }
#endif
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
#if defined(DIAGNOSTIC) || defined(UI_CHECK)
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
#if defined(UI_CHECK) && defined(WITH_MCOMPOSITOR)
    long deadline = ms() + 1700;
    if (send_record(port, header, len, deadline) && send_record(port, data, n, deadline))
        ++screen;
#else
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
#endif
}
#endif
