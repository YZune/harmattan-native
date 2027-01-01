/* Only the paired reader receives a readable USB descriptor, once.
 * Standalone reads one fixed slot or uses built-in files. No privileged shell. */
#include "hardware_events.h"
static pid_t loader;
static int events[2];
#ifndef WITH_EMBEDDED
static long pack_deadline;
#endif

static pid_t start_hardware_child(const char *path, int input) {
    pid_t pid = fork();
    if (!pid) {
        if ((input >= 0 && dup2(input, 0) < 0) || dup2(events[1], 1) < 0)
            _exit(125);
        close(events[0]);
        close(events[1]);
#ifdef INSTALLED_DESKTOP
        if (!strcmp(path, "/bin/load-pack"))
            alarm(100);
#else
#ifdef PR13_LAYER_SECONDS
        alarm(input >= 0 ? 100 + PR13_LAYER_SECONDS : LIFETIME);
#else
        alarm(input >= 0 ? 100 : LIFETIME);
#endif
#endif
        execl(path, path, (char *)NULL);
        _exit(127);
    }
    return pid;
}

static void start_loaded_hardware(pid_t *service) {
#ifdef MYDOCS_CHECK
    int check = check_userdata();
    if (check)
        say("MYDOCS failed=%d errno=%d\n", check, errno);
#endif
#ifdef WITH_RESIDENT
    if (!resident_charger()) {
        say("SUPPLY unavailable\n");
        return;
    }
#ifdef MYDOCS_PIN
    if (check_userdata())
        reboot_loader();
#endif
#endif
    int fd = open("/run/loaded", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0644);
    if (fd >= 0) {
        close(fd);
#ifdef PR13_OVERLAY
        /* Both ABI probes need the mounted Qt closure and its gconv tables. */
        int overlay_bus = check_qt() && start_buses();
        say("SESSION_BUS=%s\n", overlay_bus ? "PASS" : "FAIL");
        if (!overlay_bus)
            return;
#endif
#if defined(BT_PROTOCOL_MODULES) || (defined(PR13_NETWORKS) && !defined(PR13_BLUETOOTH))
        bluetooth_modules(1);
#endif
        *service = start_hardware_child("/bin/hardware", -1);
    }
}

static int read_hardware_events(void) {
    if (events[0] > 0) {
        static struct event_reader input;
        unsigned char data[1024];
        ssize_t n = read(events[0], data, sizeof data);
        for (ssize_t i = 0; i < n; ++i) {
            const char *line = event_byte(&input, data[i]);
            if (line) {
#ifdef PR13_UPSTART
                extern void up_audio_event(const char *);
                up_audio_event(line);
#endif
                say("%s\n", line);
            }
        }
        return n > 0 || (n < 0 && errno == EINTR);
    }
    return 0;
}

#ifdef PR13_UPSTART
void up_audio_poll(void) {
    read_hardware_events();
}
#endif

#if defined(FAJITA_LINUX_739) && defined(WITH_USB) && !defined(WITH_RESIDENT) && \
    !defined(WITH_EMBEDDED) && (defined(WCN739_DAILY) || (defined(PR13_SETUP) && defined(WCN739_ONLINE)) || \
                                (defined(UI_CHECK) && !defined(DESKTOP_CHECK)))
/* Transfer during panel observation. Only the post-sample poll can start drivers. */
#define EARLY_UI_PACK 1
static void request_hardware(void) {
#else
static void monitor_hardware(void) {
#endif
#ifdef WITH_EMBEDDED
    /* Already in the boot archive, with no second transport or loader. */
    if (!loader) {
        loader = -1;
        if (pipe2(events, O_CLOEXEC | O_NONBLOCK))
            return;
        say("HARDWARE session=" UI_SECONDS_TEXT " wifi=" RADIO_TEXT "\n");
        say("ROM embedded\n");
        start_loaded_hardware(&hardware_service);
    }
#else
#ifdef WITH_STANDALONE
    int source = -1;
    if (!loader) {
#else
    int source = port;
    if (!loader && source >= 0) {
#endif
        if (module("/algif_hash.ko") || pipe2(events, O_CLOEXEC | O_NONBLOCK)) {
            say("PACK unavailable\n");
            loader = -1;
            return;
        }
        loader = start_hardware_child("/bin/load-pack", source);
        if (loader > 0) {
            say("HARDWARE session=" UI_SECONDS_TEXT " wifi=" RADIO_TEXT "\n");
#ifdef WITH_STANDALONE
            say("ROM system_b\n");
#ifdef WCN739_DAILY
            say("WCN739 stage=daily\n");
#elif defined(WCN739_RESIDENT)
            say("WCN739 stage=station\n");
#endif
#else
            say("PACK ready\n");
#ifdef UI_CHECK
            say("UI_CHECK isolated=1\n");
#elif defined(DRIVER_DESK)
            say("DRIVER_DESK paired=1\n");
#endif
#ifdef WCN739_PREFLIGHT
            say("MODEM_TEST mode=preflight\n");
            say("WCN739 stage=preflight\n");
#elif defined(WITH_MODEM_PREFLIGHT)
            say("MODEM_TEST mode=preflight\n");
#elif defined(WCN739_DAILY)
            say("WCN739 stage=daily\n");
#ifndef WCN739_RESIDENT
            say("MOBILE_DESK ready=1\n");
#endif
#elif defined(WCN739_MOBILE)
            say("WCN739 stage=mobile\n");
#ifdef WCN739_MOBILE_LIVE
            say("MOBILE_DESK ready=1\n");
#endif
#elif defined(WCN739_DATA)
            say("WCN739 stage=data\n");
#elif defined(WCN739_IMS)
            say("WCN739 stage=ims\n");
#elif defined(WCN739_INCOMING)
            say("WCN739 stage=incoming\n");
#elif defined(WCN739_PHONE)
            say("WCN739 stage=phone\n");
#elif defined(WCN739_VOICE)
            say("WCN739 stage=voice\n");
#elif defined(WCN739_ONLINE)
            say("WCN739 stage=online\n");
#elif defined(WCN739_ACTIVATION)
            say("WCN739 stage=activation\n");
#elif defined(WCN739_BASEBAND)
            say("WCN739 stage=baseband\n");
#elif defined(WCN739_MODEM)
            say("WCN739 stage=modem\n");
#elif defined(WCN739_STATION)
            say("WCN739 stage=station\n");
#ifdef WCN739_WEB
            say("WCN_WEB ready=1\n");
#elif defined(WCN739_INTERACTIVE)
            say("WCN_DESK ready=1\n");
#ifdef WCN739_SETTINGS_CHECK
            say("WCN_UI ready=1\n");
#endif
#endif
#elif defined(WCN739_DIRECT)
            say("WCN739 stage=host-driver\n");
#elif defined(WCN739_DRIVER)
            say("WCN739 stage=driver\n");
#elif defined(WCN739_SERVICES)
            say("WCN739 stage=services\n");
#elif defined(WITH_WLFW_CHECK)
            say("MODEM_TEST mode=host-wlfw\n");
#elif defined(WITH_HOST_POWER)
            say("MODEM_TEST mode=host-power\n");
#elif defined(WITH_MODEM_POWER)
            say("MODEM_TEST mode=power\n");
#elif defined(WITH_WLAN_DRIVER)
            say("WLAN_TEST driver=1\n");
#elif defined(WITH_WIFI_SCAN)
            say("WIFI_TEST passive=1 guarded=1\n");
#elif defined(WITH_WIFI_JOIN)
            say("WIFI_TEST connection=1 guarded=1 events=2\n");
#endif
#ifdef WITH_USB_NET
            say("USB_NET mode=manual\n");
#endif
#ifdef WITH_ROM
            say("ROM rehearsal\n");
#endif
#endif
#ifdef WITH_STORAGE_SURVEY
#ifdef WITH_BOOT_AUDIT
            say("SURVEY read-only boot audit\n");
#else
            say("SURVEY signatures-only\n");
#endif
#endif
            pack_deadline = ms() + 100000;
#ifdef PR13_LAYER_SECONDS
            pack_deadline += PR13_LAYER_SECONDS * 1000;
#endif
        }
    }
#ifdef EARLY_UI_PACK
}

static void monitor_hardware(void) {
    request_hardware();
#endif
    if (loader > 0) {
        int status;
        if (ms() > pack_deadline)
            kill(loader, SIGKILL);
        if (waitpid(loader, &status, WNOHANG) == loader) {
            loader = -1;
            int rc = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
            say("PACK result=%d\n", rc);
#ifdef PR13_OVERLAY
            /* The loader has exited and the hardware writer has not started.
             * Drain its finite nonblocking backlog before start_buses(). */
            while (read_hardware_events()) {
            }
#endif
#ifdef LIVE_TRANSPORT
            /* Preserve the verified load boundary even if probing the
             * replacement transport or starting the desktop stalls. */
            if (port >= 0)
                send_frame();
#endif
            if (!rc)
                start_loaded_hardware(&hardware_service);
        }
    }
#endif
    read_hardware_events();
    static pid_t music_check;
#ifndef WITH_RETAIL_UI
    static pid_t check;
#endif
#ifdef WITH_WEB
    static pid_t reader_check;
#endif
    if (!music_check && hardware_service > 0 && !access("/run/fajita", F_OK) &&
        !access("/run/ui-until", F_OK)) {
#ifndef WITH_RETAIL_UI
        setenv("QT_IM_MODULE", "MInputContext", 1);
        check = launch("/tmp/settings-check.log", (char *[]){"/usr/bin/fajita-settings", "--check", NULL});
        unsetenv("QT_IM_MODULE");
#endif
        music_check = launch("/tmp/music-check.log", (char *[]){"/bin/music", "--check", NULL});
#ifdef WITH_WEB
        reader_check = launch("/tmp/reader-check.log", (char *[]){"/bin/web-read", "--check", NULL});
#endif
    }
#ifndef WITH_RETAIL_UI
    child_status(&check, "settings-check");
#endif
    child_status(&music_check, "music-check");
#if !defined(WCN739_DAILY) && (defined(WCN739_PREFLIGHT) || defined(WCN739_MODEM) || defined(WCN739_WLAN))
    /* Exercise the original settings process and compositor on an idle
     * desktop. This cannot confirm, start or configure any radio. */
    static int panel_check;
    if (!panel_check &&
#ifdef PR13_MODEM_OBSERVER
        /* Opening Settings drives the compositor past the tenth swap.
         * Leave Home visible for the three reception observations. */
        !access("/run/registration-done", F_OK) &&
#endif
#ifdef WCN739_RESIDENT
        !access("/run/wcn-request", F_OK) &&
#endif
        strstr(report, "\nPANEL controls=ready\n") &&
        strstr(report, "\nEXIT music-check=0\n") && strstr(report, "\nAUDIO pcm=2 rate=48000 ")) {
        panel_check = 1;
        const char *dcp = "/usr/bin/duicontrolpanel.launch";
        int owner = 0;
#ifdef WCN739_RESIDENT
        /* Leave an open Internet applet on its current page. */
        app_processes("", &dcp, &owner, 1);
#endif
        if (!owner)
            owner = launch("/tmp/wcn-panel.log", (char *[]){"/usr/bin/invoker", "--type=m",
                "--splash=/usr/share/themes/blanco/meegotouch/images/splash/meegotouch-settings-splash.jpg",
                (char *)dcp, "-outprocess", NULL});
        say("WCN739 settings=%d\n", owner > 1);
    }
#endif
    child_status(&hardware_service, "hardware");
#ifdef WITH_RADIO_GUARD
    if (hardware_service > 0)
        monitor_host_power();
#ifdef WCN739_DAILY
    if (hardware_service > 0 && host_granted && !host_fault()) {
        if (daily_driver_ready
#ifdef WCN739_RESIDENT
            && !access("/run/wlan-request", F_OK)
#endif
        ) {
            extern int up_wlan_ready(void);
            int result = up_wlan_ready();
            if (result)
                say(result > 0 ? "MOBILE wlan-ready\n" : "MODEM failed=wlan-event\n");
        }
        extern unsigned up_daily_readback(unsigned *, const void *, size_t);
        static unsigned observed;
        unsigned check = up_daily_readback(&observed, report, used);
        if (check == 1)
            run("Daily snapshot", (char *[]){"/bin/bus-check", "hal", "snapshot", NULL}, NULL);
        else if (check == 2)
            run("Daily refresh", (char *[]){"/bin/bus-check", "hal", "refresh", NULL}, NULL);
    }
#endif
#ifdef WCN739_DRIVER
    if (hardware_service > 0 && host_granted && host_connected() && !host_fault() && !observe_wlancond())
        say("WCN_DAEMON failed=1\n");
#endif
#endif
#ifdef WITH_WEB
    child_status(&reader_check, "reader-check");
#endif
#ifdef WITH_USB_NET
    if (hardware_service < 0)
        unlink("/run/usb-online");
#endif
#ifdef WITH_WIFI
    if (hardware_service < 0)
        unlink("/run/wifi-state");
#endif
}
