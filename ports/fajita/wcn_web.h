/* A fixed pair of Web requests, and independent, short-lived HTTPS
 * clients. Only aggregate results are printed. Never wait on a network,
 * browser or bus call in the power and firmware monitor. */
static void web_processes(int page) {
    const char *app = "/usr/bin/grob";
    int pid;
    app_processes("", &app, &pid, 1);
    int engine = 0;
    DIR *procs = opendir("/proc");
    if (procs) {
        struct dirent *ent;
        while ((ent = readdir(procs))) {
            int id;
            if (!number(ent->d_name, &id) || id < 2)
                continue;
            char path[64], bin[128] = {0};
            snprintf(path, sizeof path, "/proc/%d/exe", id);
            if (readlink(path, bin, sizeof bin - 1) > 0 && !strcmp(bin, "/usr/bin/QtWebProcess")) {
                engine = id;
                break;
            }
        }
        closedir(procs);
    }
    say("WCN_WEB page=%d browser=%d engine=%d\n", page, pid > 1, engine > 1);
    if (pid > 1)
        process_report(pid, "WebBrowser", "libQtWebKit2experimental.so");
    if (engine > 1) {
        process_report(engine, "WebEngine", "libQtWebKit");
        process_report(engine, "WebBearer", "libqicdbearer.so");
        process_report(engine, "WebNetwork", "libQtNetwork.so");
        process_report(engine, "WebDNS", "libnss_dns.so");
        process_report(engine, "WebTLS", "libssl.so");
    }
}

/* Diagnose the same public hosts with the browser's original TLS library.
 * One local trust-store count, then one handshake per host, without any
 * page data. Keep these independent of both libcurl and the browser. */
static int web_qt(long elapsed) {
    static int sample;
    static pid_t qt;
    static long start;
    static const long due[] = {90000, 144000, 168000};
    if (qt > 1) {
        int status;
        pid_t done = waitpid(qt, &status, WNOHANG);
        if (done == qt) {
            int rc = WIFEXITED(status) ? WEXITSTATUS(status) : 255;
            say("WCN_WEB qt=%d rc=%d ms=%ld\n", sample, rc, elapsed - start);
            ++sample;
            qt = 0;
        } else if (done < 0 || elapsed - start > 16000)
            return 0;
    }
    if (!qt && sample < 3 && elapsed >= due[sample]) {
        char arg[] = {(char)('0' + sample), 0};
        start = elapsed;
        qt = launch("/dev/null", (char *[]){"/bin/wcn-qt", arg, NULL});
        if (qt <= 1)
            return 0;
    }
    return 1;
}

static int observe_web(long now, pid_t wlan, pid_t eap, pid_t icd) {
    static long origin, opened, started, checking;
    static pid_t http, owners, invoker[2];
    static int submitted, page, observed, checked;
    if (!origin) {
        if (mkdir("/run/wcn-frames", 0700))
            return 0;
        origin = now;
    }
    long elapsed = now - origin;
    if (!web_qt(elapsed))
        return 0;
    if (http > 0) {
        int status;
        pid_t done = waitpid(http, &status, WNOHANG);
        if (done == http) {
            int rc = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
            say("WCN_WEB https=%d site=%d rc=%d ms=%ld\n", submitted, 2 - (submitted & 1), rc, now - started);
            http = 0;
        } else if (done < 0 || now - started > 21000)
            return 0;
    }
    /* Separate connections to two origins. A failed sample stays failed.
     * Do not retry it or restart the station. */
    const int count = 2 + (UI_SECONDS - 240) / 120;
    long due = submitted < 2 ? submitted * 24000L : (submitted - 1) * 120000L;
    if (!http && submitted < count && elapsed >= due) {
        started = now;
        ++submitted;
        http = launch("/dev/null", (char *[]){"/bin/wcn-web", submitted & 1 ? "1" : "2", NULL});
        if (http <= 1)
            return 0;
    }
    /* Mirror browser.desktop's Exec line. The command line contains only
     * a fixed public address, never a local network name or a credential. */
    if (page < 2 && elapsed >= 2500 + page * 48000L) {
        char *url = page ? "https://example.com/" : "http://info.cern.ch/";
        invoker[page] = launch("/dev/null", (char *[]){"/usr/bin/invoker", "--type=m",
                                                      "/usr/bin/grob", url, NULL});
        if (invoker[page] <= 1 || !mode_property(page ? "/run/wcn-frames/second" : "/run/wcn-frames/first", "", 0))
            return 0;
        opened = now;
        say("WCN_WEB open=%d\n", ++page);
    }
    for (int i = 0; i < page; i++)
        child_status(&invoker[i], "web-invoker");
    if (observed < page && now - opened >= 16000)
        web_processes(++observed);
    if (owners > 1) {
        if (child_status(&owners, "web-owners")) {
            say("WCN_WEB owners=%d\n", ++checked);
            owners = 0;
        } else if (owners <= 1 || now - checking > 7000)
            return 0;
    }
    if (!owners && checked < (UI_SECONDS - 240) / 300 && elapsed >= (checked + 1) * 300000L) {
        char a[24], b[24], c[24];
        snprintf(a, sizeof a, "%d", wlan);
        snprintf(b, sizeof b, "%d", eap);
        snprintf(c, sizeof c, "%d", icd);
        owners = launch("/dev/null", (char *[]){"/bin/bus-check", "wcn-services", a, b, c, NULL});
        checking = now;
        if (owners <= 1)
            return 0;
    }
    return 1;
}
