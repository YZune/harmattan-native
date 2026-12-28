/* PR1.3 xsession/group-networks. Both original daemons run as the desktop
 * user. Give them their own pid files without opening up /var/run. */
static int prepare_pid(const char *path) {
    int fd = open(path, O_CREAT | O_EXCL | O_NOFOLLOW | O_WRONLY | O_CLOEXEC, 0600);
    if (fd < 0)
        return 0;
    int ok = !fchown(fd, 1000, 1000);
    return !close(fd) && ok;
}

#ifdef WCN739_STATION
#include "wcn_station.h"
#endif

#ifdef WCN739_DRIVER
/* Never wait on Qt or D-Bus in the USB/kernel monitor. Only a foreground
 * child of this init can satisfy the two independent system bus checks. */
static int observe_wlancond(void) {
    static pid_t daemon, observer;
    static long due;
    static int checks;
    const long now = ms();
    if (!daemon) {
        if (!strstr(report, "\nWCN_DAEMON eligible=1\n"))
            return 1;
        if (!prepare_pid("/var/run/wlancond.pid"))
            return 0;
        daemon = launch("/dev/null", (char *[]){"/usr/sbin/wlancond", NULL});
        if (daemon <= 1)
            return 0;
        say("WCN_DAEMON started=1\n");
        due = now + 3000;
        return 1;
    }
    child_status(&daemon, "wlancond");
    if (daemon <= 1)
        return 0;
    if (observer > 0) {
        if (child_status(&observer, "wcn-owner")) {
            say("WCN_DAEMON owner=%d\n", ++checks);
            due = now + 30000;
            observer = 0;
            return 1;
        }
        return observer > 0 && now < due + 5000;
    }
#ifdef WCN739_STATION
    if (checks == 2)
        return observe_station(now, daemon);
#endif
    if (checks < 2 && now >= due) {
        char pid[24];
        snprintf(pid, sizeof pid, "%d", daemon);
        observer = launch("/dev/null", (char *[]){"/bin/bus-check", "wcn-owner", pid, NULL});
        return observer > 1;
    }
    return 1;
}
#elif defined(PROBE_CONNECTIVITY)
static int start_connectivity(void) {
    if (!run("PR1.3 board before", (char *[]){"/bin/connectivity-board", "before", NULL}, "ICD_VERSION "))
        return 0;
#ifdef PROBE_CELLULAR
    /* Only init's observer children can advance the fixed, synthetic sequence. */
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, cellular_pair))
        return 0;
    cellular_pid = launch("/tmp/cellular.log", (char *[]){"/bin/cellular", "serve", NULL});
    close(cellular_pair[0]);
    if (cellular_pid <= 1 ||
        !run("PR1.3 cellular ready", (char *[]){"/bin/cellular", "ready", NULL}, "CELL ready "))
        return 0;
#endif
#ifdef PROBE_WLANCOND
    if (module("/rfkill.ko") || module("/cfg80211.ko") || !prepare_pid("/var/run/wlancond.pid"))
        return 0;
    if (!run("PR1.3 wlancond", (char *[]){"/bin/connectivity-board", "daemon", NULL},
             "ICD_WLAN foreground=1 exit=1 blocked=no-interface"))
        return 0;
#endif
    if (!prepare_pid("/var/run/icd2.pid"))
        return 0;
    icd_pid = launch("/tmp/icd2.log", (char *[]){"/usr/sbin/icd2", "-l2", NULL});
    return icd_pid > 1;
}

static void inspect_connectivity(void) {
    char path[64];
    struct stat host, child;
    snprintf(path, sizeof path, "/proc/%d/ns/net", icd_pid);
    int isolated = icd_pid > 1 && !stat("/proc/self/ns/net", &host) && !stat(path, &child) &&
                   host.st_dev == child.st_dev && host.st_ino != child.st_ino;
    say("ICD_NAMESPACE pid=%d isolated=%d\n", icd_pid, isolated);
    process_report(icd_pid, "Connectivity", "libconnsettings.so.0");
#define ICD_PLUGIN(name) process_report(icd_pid, "Icd_" #name, "libicd_" #name ".so")
    ICD_PLUGIN(network_eap);
    ICD_PLUGIN(network_wps);
    ICD_PLUGIN(network_wlan);
    ICD_PLUGIN(network_ipv4);
    ICD_PLUGIN(network_nm);
#ifdef PROBE_CELLULAR
    ICD_PLUGIN(network_gprs);
#endif
    ICD_PLUGIN(policy_merge);
    ICD_PLUGIN(policy_ask);
    ICD_PLUGIN(policy_any);
    ICD_PLUGIN(policy_change);
    ICD_PLUGIN(policy_add);
    ICD_PLUGIN(policy_always_online);
    ICD_PLUGIN(policy_one);
    ICD_PLUGIN(policy_restart);
    ICD_PLUGIN(policy_nw_disconnect);
#undef ICD_PLUGIN
#ifdef PROBE_CELLULAR
    snprintf(path, sizeof path, "/proc/%d/ns/net", cellular_pid);
    isolated = cellular_pid > 1 && !stat("/proc/self/ns/net", &host) && !stat(path, &child) &&
               host.st_dev == child.st_dev && host.st_ino != child.st_ino;
    say("CELL_NAMESPACE pid=%d isolated=%d\n", cellular_pid, isolated);
    process_report(cellular_pid, "Cellular", "libcontextprovider.so.0");
    run("PR1.3 cellular after", (char *[]){"/bin/cellular", "after", NULL}, "CELL after ");
    close(cellular_pair[1]);
#endif
    run("PR1.3 ICD after", (char *[]){"/bin/bus-check", "after", NULL}, "ICD after active=0");
    run("PR1.3 board after", (char *[]){"/bin/connectivity-board", "after", NULL}, "BOARD mss=disabled");
}
#endif
