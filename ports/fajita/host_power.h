/* PID 1 side of the dedicated paired tests. Only the PR1.3 station accepts
 * one fixed-size IAP after the pack. No command channel or simulated touch. */
#ifndef FAJITA_HOST_POWER_H
#define FAJITA_HOST_POWER_H
#if (defined(WITH_MODEM_POWER) == defined(WITH_WLAN_TRIAL)) || !defined(WITH_USB) || defined(WITH_WIFI) || \
    defined(WITH_WEB) || defined(WITH_STANDALONE)
#error Only paired modem diagnostics or a manual driver check can request a permit
#endif

/* Keep a separate nonblocking kernel cursor. Never clear the buffer or
 * send messages, addresses, subsystem names from firmware, or identifiers. */
static const char *radio_event(const char *line) {
    if (strcasestr(line, "Kernel panic") || strcasestr(line, "Oops:") ||
        strcasestr(line, "SError") || strcasestr(line, "watchdog bite"))
        return "kernel";
    if (strcasestr(line, "Unhandled context fault") || strcasestr(line, "xpu violation") ||
        strcasestr(line, "iommu fault"))
        return "memory";
    if (strcasestr(line, "fatal error received") || strcasestr(line, "crash detected") ||
        strcasestr(line, "firmware crashed") || strcasestr(line, "wlan_process' crash"))
        return "remote";
    if (strcasestr(line, "failed to load") || strcasestr(line, "authentication failed"))
        return "firmware";
    if (strcasestr(line, "gpu fault") || strcasestr(line, "gpu hang") ||
        strcasestr(line, "gmu fault"))
        return "gpu";
#ifdef WCN739_DRIVER
    if (strcasestr(line, "regulatory.db") && (strcasestr(line, "malformed") || strcasestr(line, "failed")))
        return "firmware";
#endif
    if (strcasestr(line, "ath10k")) {
#ifdef WITH_WLAN_TRIAL
        if (strcasestr(line, "failed") || strcasestr(line, "timed out") ||
            strcasestr(line, "rejected") || strcasestr(line, "could not"))
            return "ath_error";
        if (strcasestr(line, "msa"))
            return "ath_msa";
        if (strcasestr(line, "qmi"))
            return "ath_qmi";
        if (strcasestr(line, "board"))
            return "ath_board";
        if (strcasestr(line, "firmware"))
            return "ath_fw";
#endif
        return "wlan";
    }
#if defined(WITH_WLFW_CHECK) || defined(WITH_WLAN_TRIAL)
    if (strcasestr(line, "wlanmdsp"))
        return "wlfw";
#else
    if (strcasestr(line, "wlanmdsp"))
        return "wlan";
#endif
    if (strcasestr(line, "4080000.remoteproc"))
        return "mss";
    if (strcasestr(line, "1e40000.ipa") || strcasestr(line, "ipa_modem"))
        return "ipa";
    if (strcasestr(line, "rmtfs"))
        return "rmtfs";
    if (strcasestr(line, "qrtr") || strcasestr(line, "qmi txn"))
        return "qrtr";
    return NULL;
}

static int kernel_events(void) {
    static int fd = -1;
    static unsigned events;
    if (fd < 0) {
        fd = open("/dev/kmsg", O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
        if (fd < 0 || lseek(fd, 0, SEEK_END) < 0)
            return 0;
        say("RADIO_LOG ready=1\n");
    }
    for (unsigned i = 0; i < 64; i++) {
        char line[8192];
        ssize_t n = read(fd, line, sizeof line - 1);
        if (n < 0)
            return errno == EAGAIN || errno == EINTR;
        if (!n)
            return 0;
        line[n] = 0;
        /* Facility zero only. Ignore user messages and continuation data. */
        if (line[0] < '0' || line[0] > '7' || line[1] != ',')
            continue;
        char *payload = strchr(line, ';');
        if (!payload)
            continue;
        payload[strcspn(payload, "\n")] = 0;
        const char *label = radio_event(payload + 1);
        if (!label)
            continue;
        if (++events > 96)
            return 0;
        say("RADIO_LOG event=%s ms=%ld\n", label, ms());
    }
    return 0;
}

static int host_checks(const char *log) {
    static const char *const needs[] = {
        "\nPACK result=0\n", "\nMODEM deferred=1\n", "\nCONTROLS ready=1\n",
#if defined(WCN739_WLAN) || defined(WCN739_MODEM)
        "\nPANEL controls=ready\n", "\nOWNER Compositor pid=", "\nWM observer=1 composite=0.4\n",
#else
        "\nEXIT settings-check=0\n",
#endif
        "\nEXIT music-check=0\n",
        "\nDSP running=1 card=1 control=1 pd=1 tftp=1\n",
        "\nGPU device=630 backend=turnip compare=exact\n", "\nAUDIO pcm=2 rate=48000 ",
#if defined(WITH_WLAN_TRIAL) && !defined(WCN739_WLAN)
        "\nCONTACT count=1 ready=1\n", "\nWLAN armed=button\n",
#elif defined(WCN739_LOCAL)
        "\nMODEM confirm=volume-keys\n", "\nMODEM confirmed=volume-keys\n",
#endif
#if defined(WCN739_MODEM) || defined(WCN739_WLAN)
        "\nWCN739 settings=1\n", "\nGLES swaps=10 ", "\nOWNER Swipe pid=",
#if defined(WCN739_WEB) || defined(WCN739_INTERACTIVE)
        "\nREFRESH phase=first updates=", "\nREFRESH phase=settled updates=",
#endif
        "\nDRIVER reset=0 auth=0 timeouts=0 fatal=0 board=0 qmi=0\n",
#endif
#if defined(WCN739_DIRECT) || (!defined(WITH_WLAN_TRIAL) && !defined(WCN739_WLAN))
        "\nMODEM awaiting=host\n",
#endif
        NULL
    };
    for (int i = 0; needs[i]; ++i)
        if (!strstr(log, needs[i]))
            return 0;
    return 1;
}

static int host_connected(void) {
    char path[370], state[64];
    snprintf(path, sizeof path, "/sys/class/udc/%s/state", controller);
    return port >= 0 && *controller && !get(path, state, sizeof state) && !strcmp(state, "configured");
}

static int host_fault(void) {
    static const char *const stops[] = {
        "\nEarly return:", "\nGPU fallback ", "\nGPU display_error=", "\nEXIT hardware=",
        "\nRADIO_LOG event=kernel ", "\nRADIO_LOG event=memory ", "\nRADIO_LOG event=remote ",
        "\nRADIO_LOG event=gpu ", "\nRADIO_LOG event=firmware ",
#ifdef WITH_WLAN_TRIAL
#ifdef WCN739_DIRECT
#if !defined(WCN739_INTERACTIVE) || defined(WCN739_SETTINGS_CHECK)
        "\nCONTACT ",
#endif
        "\nMODEM confirm=volume-keys", "\nWLAN armed=",
#endif
#ifdef WCN739_DRIVER
        "\nEXIT wlancond=", "\nWCN_DAEMON failed=1\n",
#endif
        "\nRADIO_LOG event=ath_error ", "\nWLAN permit=0\n",
#elif defined(WCN739_SERVICES)
        "\nRADIO_LOG event=wlan ",
#else
        "\nCONTACT ", "\nRADIO_LOG event=wlan ",
#endif
#ifdef WITH_WIFI_JOIN
        "\nWIFI failed=", "\nWIFI association=timeout", "\nWIFI lease=timeout",
        "\nWIFI lease=stopped", "\nWIFI supplicant=0", "\nWIFI stopped=manual",
#elif defined(WITH_WIFI_SCAN)
        "\nWIFI failed=",
#else
        "\nWIFI ",
#endif
        "\nMODEM failed=", "\nMODEM host_check=0\n", "\nRADIO_LOG lost=1\n", NULL
    };
#ifdef WCN739_INTERACTIVE
    /* A contact before the lease remains fatal even if a later sample
     * reports a healthy connection. Keep every other stop active. */
    const char *contact = strstr(report, "\nCONTACT ");
    if (contact) {
        const char *ready = strstr(report, "\nWCN_DESK touch=1\n");
        if (!ready || contact < ready)
            return 1;
    }
#endif
#if defined(WCN739_MODEM) || defined(WCN739_WLAN)
    const char *const faults[] = {" reset=", " auth=", " timeouts=", " fatal=", " crashes=",
                                  " load_errors=", " errno=", NULL};
    for (const char *p = report; (p = strstr(p, "\nDRIVER ")); ) {
        p += 8;
        size_t len = strcspn(p, "\n");
        for (int i = 0; faults[i]; ++i) {
            const char *f = memmem(p, len, faults[i], strlen(faults[i]));
            if (f && f[strlen(faults[i])] != '0')
                return 1;
        }
    }
#endif
#ifdef WCN739_DRIVER
    const char *platform = strstr(report, "\nWLAN inserting=7\n");
    const char *wlan = strstr(report, "\nRADIO_LOG event=wlan ");
    const char *ath = strstr(report, "\nRADIO_LOG event=ath_");
    if ((wlan && (!platform || wlan < platform)) || (ath && (!platform || ath < platform)))
        return 1;
#endif
    for (int i = 0; stops[i]; ++i)
        if (strstr(report, stops[i]))
            return 1;
    return 0;
}

static int host_granted;

static void revoke_host_power(void) {
    if (host_granted && (!unlink("/run/host-power-once") || errno == ENOENT))
        host_granted = 0;
}

static int host_permit(void) {
    struct reading sample;
    if (!host_connected() || host_fault() || strstr(report, "\nEXIT bridge=") ||
        !gauge(&sample, 1) || !input_ok(&sample) || decide(&sample, 0) != ALLOW_SESSION)
        return 0;
    int fd = open("/run/host-power-once", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return 0;
    host_granted = 1;
    if (!close(fd))
        return 1;
    revoke_host_power();
    return 0;
}

static void monitor_host_power(void) {
    static int decided, stopped;
    if (stopped)
        return;
    if (!kernel_events()) {
        stopped = 1;
        say("RADIO_LOG lost=1\n");
        return;
    }
    if (!decided && host_checks(report)) {
        decided = 1;
#ifdef WITH_WLAN_TRIAL
        say("WLAN permit=%d\n", host_permit());
#else
        if (host_permit())
            say("MODEM host_check=1\n");
        else
            say("MODEM host_check=0\n");
#endif
    }
}
#endif
