/* Observe window owners and modules without recording SSIDs or settings. */
#include "wcn_shots.h"

static int settings_observe(long now, int confirmed) {
    static int seen, checking;
    static long due, timeout;
    static pid_t state;
    if (state > 1) {
        int status;
        pid_t done = waitpid(state, &status, WNOHANG);
        if (done == state) {
            if (!WIFEXITED(status))
                return 0;
            say("WCN_UI context=%d value=%d\n", checking, WEXITSTATUS(status));
            state = 0;
        } else if (done < 0 || now >= timeout)
            return 0;
    }
    if (now < due || seen >= WLAN_SHOTS)
        return 1;
    due = now + 300;
    char path[64];
    snprintf(path, sizeof path, "/run/wcn-ui/screen%d", seen);
    if (access(path, F_OK))
        return 1;

    /* No external command channel. One scheduled change, after both
     * original service checks and both nl80211 target samples. */
    if (seen == WLAN_READY && (!confirmed || !station_mark("/run/wcn-user")))
        return 0;

    int dialog = 0;
    if (seen == WLAN_MAIN || seen == WLAN_DOWN || seen == WLAN_BACK) {
        const char *app = "/usr/bin/conndlgs";
        app_processes("", &app, &dialog, 1);
        if (dialog <= 1)
            return 0;
        char pid[24];
        snprintf(pid, sizeof pid, "%d", dialog);
        if (state)
            return 0;
        state = launch("/dev/null", (char *[]){"/bin/bus-check", "wcn-status", pid, NULL});
        if (state <= 1)
            return 0;
        checking = seen;
        timeout = now + 6000;
    }
    say("WCN_UI modules=%d\n", seen);
    if (seen == WLAN_MAIN || seen == WLAN_BACK) {
        process_report(system_ui, "WlanStatus", "/lib/mce-1.so");
        process_report(system_ui, "WlanMenu", "libstatusindicatormenu-internetconnection.so");
        process_report(dialog, "WlanDialogs", "libselectconnectiondialogplugin.so");
    }
    if (seen == WLAN_INTERNET || seen == WLAN_EDITOR || seen == WLAN_BACK) {
        const char *dcp = "/usr/bin/duicontrolpanel.launch";
        char value[32];
        int owner;
        snprintf(path, sizeof path, "/run/wcn-ui/owner%d", seen);
        if (get(path, value, sizeof value) || !number(value, &owner) || owner <= 1 ||
            app_role("", owner, &dcp, 1) != 0)
            return 0;
        process_report(owner, "WlanSettings", "libinternetapplet.so");
        process_report(owner, "WlanEdit", "libwlaniaptype.so");
    }
    ++seen;
    return 1;
}
