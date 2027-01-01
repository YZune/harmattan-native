/* Offline subset of group-load-launcher, after the Home launch.
 * Keep PR1.3 job order and the session user's environment. */
#if defined(PROBE_LOCAL_ACTIONS) && (!defined(PR13_UPSTART) || !defined(PR13_OFFLINE_DESKTOP) || \
    !defined(UI_CHECK) || defined(PROBE_HISTORY) || defined(WITH_RADIO_GUARD))
#error Local actions require their own configured offline Upstart replay
#endif
static pid_t miner, session_agent, contactsd, history, clipboard, smartsearch, feedengine;
#ifdef PROBE_HISTORY
static pid_t history_check;
#elif defined(PROBE_LOCAL_ACTIONS)
static pid_t local_actions;
#endif
#ifdef DESKTOP_CHECK
static pid_t clipboard_put, clipboard_get, birthday_check;
#endif
#ifdef APPS_CHECK
static pid_t music_index;
#endif

#ifdef PR13_UPSTART
int up_welcomed(void) { return mpi_welcome != 0; }

#if defined(PR13_OVERLAY) && defined(WCN739_RESIDENT) && defined(INSTALLED_DESKTOP)
static int retail_radios;
#endif

void up_session_checks(void) {
#if defined(PR13_OVERLAY) && defined(WCN739_RESIDENT) && defined(INSTALLED_DESKTOP)
    /* The HAL observer checks MCE ownership and the locked retail mask. */
    retail_radios = run("Modem session", (char *[]){"/bin/bus-check", "hal", "session", NULL}, " radios=7 ");
#elif defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
    run("Modem session", (char *[]){"/bin/bus-check", "hal", "session", NULL}, NULL);
#else
    run("Offline session", (char *[]){"/bin/bus-check", "hal", "session", NULL}, NULL);
#endif
    run("Lock plugin", (char *[]){"/bin/bus-check", "lock-plugin", NULL}, NULL);
}
#endif

static void start_session_jobs(void) {
#ifdef PR13_UPSTART
#ifdef PR13_MEDIA
    if (!up_media()) {
        say("UP media=failed\n");
        return;
    }
#endif
    if (!up_session()) {
        say("UP session=failed\n");
        return;
    }
    process_report(up_owners[UP_TONE], "ToneGenerator", "libpulse-mainloop-glib.so.0");
    process_report(up_owners[UP_MCE], "AudioRouting", "libaudiorouting.so");
    process_report(up_owners[UP_CSD], "Cellular", "libcsd-sim1.so");
    process_report(up_owners[UP_CSD], "CellularNetwork", "libcsd-csnet.so");
    process_report(up_owners[UP_SSC], "ModemState", "libisi.so.1");
    process_report(up_owners[UP_MCE], "OfflineRadio", "libradiostates.so");
    process_report(up_owners[UP_DEVLOCK], "LockAngle", "libfajita-lock-orientation.so");
#if defined(PR13_MODEM_OBSERVER) || defined(WCN739_DAILY)
    process_report(up_owners[UP_SSC], "SSCDriver", "libfajita-ssc.so");
    process_report(up_owners[UP_CSD], "UIM", "libfajita-uim.so");
#endif
    process_report(up_owners[UP_CELL], "CellUI", "libcellular-qt.so.1");
    process_report(up_owners[UP_DEVLOCK], "DeviceLock", "libMssfCryptoQt.so.0");
    for (int slot = UP_DEVLOCK; slot <= UP_CELL; ++slot) {
        char expected[32];
        snprintf(expected, sizeof expected, "%d\n", up_owners[slot]);
        run(slot == UP_CELL ? "CellUI owner" : "DeviceLock owner",
            (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                       "org.freedesktop.DBus.GetConnectionUnixProcessID",
                       slot == UP_CELL ? "com.nokia.celluid" : "com.nokia.devicelockd", NULL}, expected);
    }
    pid_t *targets[] = {&miner, &session_agent, &contactsd, &history,
                        &clipboard, &smartsearch, &feedengine};
    _Static_assert(sizeof targets / sizeof *targets == UP_FIFO-UP_HOME-1, "Upstart service observers");
    for (int i = 0; i < UP_FIFO-UP_HOME-1; ++i)
        *targets[i] = up_owners[UP_HOME+1+i];
#else
    /* The original miner owns the Files service on the session bus.
     * MyDocs is ready before discovery. Only Gallery and Office replays seed it. */
    miner = launch("/tmp/miner.log", (char *[]){"/usr/lib/tracker/tracker-miner-fs", NULL});
    session_agent = launch("/tmp/session-agent.log", (char *[]){"/usr/bin/ohm-session-agent", NULL});
    contactsd = launch("/tmp/contactsd.log", (char *[]){"/usr/bin/contactsd", NULL});
    history = launch("/tmp/commhistoryd.log", (char *[]){"/usr/bin/commhistoryd", NULL});
    clipboard = launch("/tmp/clipboard.log", (char *[]){"/usr/bin/clipboard", NULL});
    smartsearch = launch("/tmp/smartsearch.log", (char *[]){"/usr/bin/smartsearch", NULL});
    /* Offline member of group-nw-apps. Do not start the radio jobs. */
    feedengine = launch("/tmp/feedengine.log", (char *[]){"/usr/bin/feedengine", NULL});
#endif
    /* One-shot Apps fixture. The session's miner stays under its own supervisor. */
#ifdef APPS_CHECK
    music_index = launch("/tmp/music-index.log", (char *[]){"/usr/bin/tracker-sparql",
                         "--update", "--file", "/etc/media.rq", NULL});
#endif
}

static void report_session_jobs(void) {
#if defined(PR13_UPSTART) && !defined(UI_CHECK)
    /* The panel has no /run/ui-inspect replay trigger. Read the same
     * module mappings directly from the jobs in the session snapshot. */
    process_report(up_owners[UP_IME], "Keyboard", "libmeego-keyboard.so");
    process_report(up_owners[UP_IME], "KeyboardRaster", "libfajita-raster.so");
    process_report(up_owners[UP_HOME], "HomePaint", "libfajita-paint.so");
#endif
    process_report(miner, "FileMiner", "libtracker-miner-0.10.so");
    process_report(session_agent, "SessionAgent", "libdbus-1.so.3");
    process_report(policy_pid, "PlaybackPolicy", "libohm_media.so");
    process_report(contactsd, "ContactsDaemon", "libbirthdayplugin.so");
    process_report(contactsd, "ContactsEngine", "libqtcontacts_tracker.so");
    process_report(contactsd, "ContactsOwner", "libfajita-contactsd.so");
    process_report(contactsd, "ContactsCleanup", "libgarbagecollectorplugin.so");
    process_report(contactsd, "ContactsFixes", "libcontactshotfixesplugin.so");
    process_report(history, "History", "libcommhistory.so.0");
    process_report(history, "HistoryObserver", "libtelepathy-qt4.so.1");
    process_report(smartsearch, "SmartSearch", "libtracker-sparql-0.10.so");
    process_report(feedengine, "FeedEngine", "libFeedsCore.so.1");
    process_report(clipboard, "Clipboard", "libQtGui.so.4");
#ifdef PROBE_HISTORY
    history_check = launch("/dev/null", (char *[]){"/bin/history-check", NULL});
#endif
#ifdef DESKTOP_CHECK
    clipboard_put = launch("/dev/null", (char *[]){"/bin/session-check", "--put", NULL});
#endif
}

static void poll_session_jobs(void) {
#ifndef PR13_UPSTART
    child_status(&miner, "tracker-miner-fs");
    child_status(&session_agent, "ohm-session-agent");
    child_status(&contactsd, "contactsd");
    child_status(&history, "commhistoryd");
    child_status(&clipboard, "clipboard");
    child_status(&smartsearch, "smartsearch");
    child_status(&feedengine, "feedengine");
#endif
#ifdef PROBE_HISTORY
    child_status(&history_check, "history-check");
#elif defined(PROBE_LOCAL_ACTIONS)
    if (!local_actions && !unlink("/run/local-contact"))
        local_actions = launch("/dev/null", (char *[]){"/bin/local-actions", NULL});
    child_status(&local_actions, "local-actions");
#endif
#ifdef DESKTOP_CHECK
    /* The source client must have exited before a second Qt client
     * asks for its selection. Only exit codes leave this RAM session. */
    if (child_status(&clipboard_put, "clipboard-put"))
        clipboard_get = launch("/dev/null", (char *[]){"/bin/session-check", "--get", NULL});
    if (child_status(&clipboard_get, "clipboard-get"))
        birthday_check = launch("/dev/null", (char *[]){"/bin/session-check", "--birthday", NULL});
    child_status(&birthday_check, "birthday-check");
#endif
#ifdef APPS_CHECK
    child_status(&music_index, "music-index");
#endif
}
