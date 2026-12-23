/* One explicit PR1.3 connection on a RAM-only desktop. No account, SSID,
 * message body or daemon output is ever written to the public report. */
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
static int observe_station(long now, pid_t wlan) {
    static pid_t icd, eap, probe, client;
    static int checks, events_fd, configured, requested, connected, matches;
    static long due;
    if (!icd) {
        if (!prepare_pid("/var/run/icd2.pid") || !prepare_pid("/var/run/eap.pid") ||
            !prepare_pid("/var/run/dhcp-params.conf") || !prepare_pid("/var/run/resolv.conf.wlan0") ||
            symlink("/var/run/resolv.conf.wlan0", "/var/run/resolv.conf") ||
            symlink("/var/run/resolv.conf", "/etc/resolv.conf"))
            return 0;
#if defined(WCN739_WEB) || defined(WCN739_INTERACTIVE)
        if (symlink("/xl/lib/ca-certificates.crt", "/etc/ssl/certs/ca-certificates.crt"))
            return 0;
#endif
        eap = launch("/dev/null", (char *[]){"/usr/bin/eapd.real", NULL});
        icd = launch("/dev/null", (char *[]){"/usr/sbin/icd2", "-l2", NULL});
        if (eap <= 1 || icd <= 1)
            return 0;
        say("WCN_STA services=1\n");
        due = now + 3500;
        return 1;
    }
    child_status(&icd, "wcn-icd");
    child_status(&eap, "wcn-eap");
    if (icd <= 1 || eap <= 1)
        return 0;
    if (probe > 0) {
        if (!child_status(&probe, "wcn-services"))
            return probe > 1 && now < due + 6000;
        probe = 0;
        say("WCN_STA owners=%d\n", ++checks);
        if (checks == 1) {
            say("WCN_STA input=1\n");
            due = now + 20000;
        }
        return 1;
    }
    if ((!checks || (connected && checks == 1)) && now >= due) {
        char a[24], b[24], c[24];
        snprintf(a, sizeof a, "%d", wlan);
        snprintf(b, sizeof b, "%d", eap);
        snprintf(c, sizeof c, "%d", icd);
        probe = launch("/dev/null", (char *[]){"/bin/bus-check", "wcn-services", a, b, c, NULL});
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
        int fd = open("/run/wcn-connected", O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC | O_WRONLY, 0600);
        if (fd < 0 || close(fd))
            return 0;
        touch_ready = 1;
        say("WCN_DESK touch=1\n");
    }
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
    } else if (code == 'M') {
        say("WCN_STA target=0\n");
        return 0;
    } else {
        say("WCN_STA rejected=%d\n", code == 'V' ? 1 : code == 'F' ? 2 : code == 'X' ? 3 : 4);
        return 0;
    }
    return 1;
}
