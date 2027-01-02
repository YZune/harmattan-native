/* Original PR1.3 WLAN services on the paired RAM station. Keep accounts,
 * SSIDs, message bodies and daemon output out of the public report. */
#define IAP_BYTES 106

static pid_t station_client(unsigned char *frame, int *events_fd) {
    int input[2], output[2];
    if (pipe2(input, O_CLOEXEC) || pipe2(output, O_NONBLOCK | O_CLOEXEC))
        return -1;
    if (write(input[1], frame, IAP_BYTES) != IAP_BYTES || close(input[1]))
        return -1;
    /* Only PID 1 creates this marker. The radio service requires the
     * original driver, firmware and link checks throughout the session. */
    int fd = open("/run/wcn-join-once", O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC | O_WRONLY, 0600);
    if (fd < 0 || close(fd))
        return -1;
    pid_t child = fork();
    if (!child) {
        int nullfd = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (nullfd < 0 || dup2(input[0], 0) || dup2(nullfd, 1) != 1 || dup2(nullfd, 2) != 2 ||
            dup2(output[1], 3) != 3 || fcntl(3, F_SETFD, 0))
            _exit(118);
        as_user();
        alarm(LIFETIME + 5);
        execl("/bin/wcn-connect", "/bin/wcn-connect", (char *)NULL);
        _exit(127);
    }
    close(input[0]);
    close(output[1]);
    *events_fd = output[0];
    return child;
}

static int station_frame(long now, long deadline, pid_t *client, int *events_fd) {
    static unsigned char frame[IAP_BYTES];
    static size_t have;
    if (now < deadline && port >= 0) {
        ssize_t n = read(port, frame + have, sizeof frame - have);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            return 1;
        if (n > 0) {
            have += (size_t)n;
            if (have < sizeof frame)
                return 1;
            if (!memcmp(frame, "W739IAP1", 8))
                *client = station_client(frame, events_fd);
        }
    }
    for (size_t i = 0; i < sizeof frame; ++i)
        ((volatile unsigned char *)frame)[i] = 0;
    if (*client <= 1)
        return 0;
    say("WCN_STA client=1\n");
    return 1;
}

/* Advance at most one stage per poll. Never block the kernel log or USB
 * watchdog on D-Bus, the ARM32 loader, an application or the network. */
#ifdef WCN739_WEB
#include "wcn_web.h"
#endif
#if defined(WCN739_INTERACTIVE)
static int station_mark(const char *path) {
    int fd = open(path, O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC | O_WRONLY, 0600);
    return fd >= 0 && !close(fd);
}
#endif

#ifdef WCN739_SETTINGS_CHECK
#include "wcn_replay.h"
#endif

static pid_t station_owners(pid_t wlan, pid_t eap, pid_t icd, char *mode) {
    char a[24], b[24], c[24];
    snprintf(a, sizeof a, "%d", wlan);
    snprintf(b, sizeof b, "%d", eap);
    snprintf(c, sizeof c, "%d", icd);
    return launch("/dev/null", (char *[]){"/bin/bus-check", mode, a, b, c, NULL});
}

static int observe_station(long now, pid_t wlan) {
#ifdef WCN739_SETTINGS
    static pid_t dialogs, checking;
#ifdef PR13_LIVE_ICD
    static int waiting;
#else
    static int fifo = -1;
#endif
    static long startup_by;
    static int rearmed;
    static long verify_by;
#ifndef WCN739_SETTINGS_CHECK
    static long user_until;
#endif
    static int changed;
#endif
    static pid_t icd, eap, probe;
    static pid_t client;
    static int checks, connected;
    static int events_fd, configured, requested, matches;
    static long due;
    if (!eap) {
#ifndef PR13_LIVE_ICD
        if (!prepare_pid("/var/run/icd2.pid"))
            return 0;
#endif
        if (!prepare_pid("/var/run/eap.pid") ||
            !prepare_pid("/var/run/dhcp-params.conf") || !prepare_pid("/var/run/resolv.conf.wlan0") ||
            symlink("/var/run/resolv.conf.wlan0", "/var/run/resolv.conf") ||
            symlink("/var/run/resolv.conf", "/etc/resolv.conf"))
            return 0;
#if defined(WCN739_WEB) || defined(WCN739_INTERACTIVE)
        if (symlink("/xl/lib/ca-certificates.crt", "/etc/ssl/certs/ca-certificates.crt"))
            return 0;
#endif
        eap = launch("/dev/null", (char *[]){"/usr/bin/eapd.real", NULL});
#ifdef PR13_LIVE_ICD
        if (eap <= 1)
            return 0;
    }
    if (!icd) {
        // Read the same namespace mapping used for the final job audit.
        // Never waitpid or launch a replacement for an Upstart child.
        struct up_snapshot owners = {0};
        if (!up_scan(&owners))
            return 0;
        icd = owners.rows[UP_ICD].inner;
        if (!icd)
            return 1;
#else
        icd = launch("/dev/null", (char *[]){"/usr/sbin/icd2", "-l2", NULL});
#endif
        if (eap <= 1 || icd <= 1)
            return 0;
        say("WCN_STA services=1\n");
        due = now + 3500;
        return 1;
    }
#ifdef WCN739_SETTINGS
    if (dialogs) {
        child_status(&dialogs, "wcn-dialogs");
        if (dialogs <= 1)
            return 0;
#ifdef PR13_LIVE_ICD
        if (waiting) {
            char marker[32];
            if (get("/run/wcn-dialogs-ready", marker, sizeof marker) || !marker[0])
                return now < startup_by;
            if (strcmp(marker, "CONNDLGS_READY"))
                return 0;
            waiting = 0;
#else
        if (fifo >= 0) {
            char marker[32];
            ssize_t n = read(fifo, marker, sizeof marker);
            if (n < 0 && errno != EINTR && errno != EAGAIN)
                return 0;
            if (n <= 0)
                return now < startup_by;
            static const char fifo_line[] = "CONNDLGS_READY\n";
            if (n != sizeof fifo_line - 1 || memcmp(marker, fifo_line, sizeof fifo_line - 1) || close(fifo))
                return 0;
            fifo = -1;
#endif
            say("WCN_DESK dialogs=1\n");
            say("WCN_STA input=1\n");
            due = now + 20000;
            return 1;
        }
    }
#endif
#ifndef PR13_LIVE_ICD
    child_status(&icd, "wcn-icd");
#endif
#ifdef WCN739_SETTINGS
    /* PR1.3 activates com.nokia.eap for each association. A normal
     * disconnect ends eapd with status zero. The RAM bus has no privileged
     * service activator, so prepare the next owner once after that clean
     * exit. Do not repeat a connection request or restart a failed child. */
    if (child_status(&eap, "wcn-security")) {
        if (rearmed || !connected || !matches || access("/run/wcn-user", F_OK))
            return 0;
        eap = launch("/dev/null", (char *[]){"/usr/bin/eapd.real", NULL});
        if (eap <= 1)
            return 0;
        rearmed = 1;
        verify_by = now + 6000;
    }
    if (checking > 1) {
        if (child_status(&checking, "wcn-reactivate")) {
            checking = 0;
            rearmed = 0;
        } else if (checking <= 1 || now >= verify_by)
            return 0;
    } else if (rearmed && now >= verify_by - 4000) {
        checking = station_owners(wlan, eap, icd, "wcn-reactivate");
        if (checking <= 1)
            return 0;
    }
#else
    child_status(&eap, "wcn-eap");
#endif
    if (icd <= 1 || eap <= 1)
        return 0;
    if (probe > 0) {
        if (!child_status(&probe, "wcn-services"))
            return probe > 1 && now < due + 6000;
        probe = 0;
        say("WCN_STA owners=%d\n", ++checks);
        if (checks == 1) {
#ifdef WCN739_SETTINGS
            /* The UI is a client of all three original services. Start it
             * only after their private owners have been confirmed. */
#ifdef PR13_LIVE_ICD
            waiting = 1;
#else
            /* The startup indicator closed its Upstart reader after
             * VIDEO_END. conndlgs opens this same FIFO for a blocking
             * write before entering its event loop. A bus name alone
             * therefore cannot establish readiness. */
            struct stat st;
            fifo = open("/var/run/upstart.fifo", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
            if (fifo < 0 || fstat(fifo, &st) || !S_ISFIFO(st.st_mode) ||
                st.st_uid != 1000 || st.st_nlink != 1 || (st.st_mode & 0777) != 0600)
                return 0;
#endif
            startup_by = now + 10000;
            dialogs = launch("/dev/null", (char *[]){"/usr/bin/invoker", "--type=m", "--wait-term",
                "/usr/bin/conndlgs", NULL});
            if (dialogs <= 1)
                return 0;
#else
            say("WCN_STA input=1\n");
            due = now + 20000;
#endif
        }
        return 1;
    }
    if ((!checks || (connected && checks == 1)) && now >= due) {
        probe = station_owners(wlan, eap, icd, "wcn-services");
        return probe > 1;
    }
    if (!checks)
        return 1;
    if (!client) {
        int ok = station_frame(now, due, &client, &events_fd);
        if (client > 1)
            due = now + 100000;
        return ok;
    }
    child_status(&client, "wcn-client");
    if (client <= 1 || (!connected && now >= due))
        return 0;
#ifdef WCN739_WEB
    if (matches && strstr(report, "\nWCN_LINK state=lease ms=") && !observe_web(now, wlan, eap, icd))
        return 0;
#elif defined(WCN739_INTERACTIVE)
    /* Only the exact original IAP, the kernel's SSID reply and an
     * independent link, address, mask and route sample permit interaction. */
    static int touch_ready;
    if (!touch_ready && connected && matches && strstr(report, "\nWCN_LINK state=lease ms=")) {
        if (!station_mark("/run/wcn-connected"))
            return 0;
#ifdef WCN739_SETTINGS_CHECK
        if (mkdir("/run/wcn-ui", 0700))
            return 0;
#endif
        touch_ready = 1;
        say("WCN_DESK touch=1\n");
    }
#if defined(WCN739_SETTINGS) && !defined(WCN739_SETTINGS_CHECK)
    if (touch_ready) {
        if (!unlink("/run/wcn-touch")) {
            if (!user_until && !station_mark("/run/wcn-user"))
                return 0;
            user_until = now + 15000;
        } else if (errno != ENOENT)
            return 0;
        else if (user_until && !changed && now >= user_until) {
            if (unlink("/run/wcn-user"))
                return 0;
            user_until = 0;
        }
    }
#endif
#ifdef WCN739_SETTINGS_CHECK
    if (touch_ready && !settings_observe(now, checks == 2 && matches == 2))
        return 0;
#endif
#endif
    unsigned char code;
    ssize_t n = read(events_fd, &code, 1);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return 1;
    if (n != 1)
        return 0;
    if (code == 'I' && !configured) {
        configured = 1;
        say("WCN_STA iap=1\n");
    } else if (code == 'R' && configured && !requested) {
        requested = 1;
        say("WCN_STA request=1\n");
    } else if (code == 'U' && requested && !connected) {
        say("WCN_STA network=1\n");
    } else if (code == 'C' && requested && !connected) {
        connected = 1;
        say("WCN_STA connected=1\n");
        due = now + 60000;
    } else if ((code == '2' || code == '5') && connected && matches < 2) {
        say("WCN_STA target=%d band=%d\n", ++matches, code - '0');
#ifdef WCN739_WEB
    } else if ((code == '2' || code == '5') && matches == 2) {
        say("WCN_WEB target=1 band=%d\n", code - '0');
#elif defined(WCN739_INTERACTIVE)
    } else if ((code == '2' || code == '5') && matches == 2) {
        say("WCN_DESK target=1 band=%d\n", code - '0');
#endif
#ifdef WCN739_SETTINGS
    } else if (code == 'D' && touch_ready && !access("/run/wcn-user", F_OK)) {
        changed = 1;
        say("WCN_CHANGE left=1\n");
    } else if (changed && (code == 'L' || code == 'H')) {
        say("WCN_CHANGE target=1 band=%d\n", code == 'H' ? 5 : 2);
#endif
    } else if (code == 'M') {
        say("WCN_STA target=0\n");
        return 0;
    } else {
        say("WCN_STA rejected=%d\n", code == 'V' ? 1 : code == 'F' ? 2 : code == 'X' ? 3 : 4);
        return 0;
    }
    return 1;
}
