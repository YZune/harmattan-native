/* Connection lifetime and scan results. All transport, process and DHCP
 * operations come from wifi.h. The host tests supply local test doubles. */
#include "networks.h"

extern int PKCS5_PBKDF2_HMAC_SHA1(const char *, int, const unsigned char *, int, int, int,
                                  unsigned char *);
static pid_t wpa, dhcp;
static int selected_id = -1;
static long next_status, link_timeout;
#ifndef WITH_WIFI_JOIN
static long next_scan, scan_ready;
#endif

static int wpa_ok(const char *command) {
    char reply[64];
    return wpa_request(command, reply, sizeof reply) && !strcmp(reply, "OK\n");
}

static void stop_dhcp(void) {
    stop_client(dhcp);
    dhcp = 0;
    withdraw_lease();
    memset(state.ipv4, 0, sizeof state.ipv4);
}

static void disconnect_wifi(unsigned reason) {
    selected_id = -1;
    if (wpa > 0) {
        wpa_ok("DISCONNECT");
        if (!wpa_ok("REMOVE_NETWORK all")) {
            /* Never leave a configured station running after Forget. */
            stop_client(wpa);
            wpa = -1;
            reason = RADIO_ERROR;
        }
    }
    stop_dhcp();
    state.link = reason;
    state.scanning = 0;
    memset(&state.selected, 0, sizeof state.selected);
    link_timeout = 0;
}

static int configure_psk(const struct request *req, int id) {
    char command[128], ssid[65], psk[65];
    hex_bytes(ssid, req->ap.ssid, req->ap.length);
    snprintf(command, sizeof command, "SET_NETWORK %d ssid %s", id, ssid);
    if (!wpa_ok(command))
        return 0;
    const char *params[] = {"proto RSN", "key_mgmt WPA-PSK", "pairwise CCMP", "group CCMP",
                            "ieee80211w 1", NULL};
    for (int i = 0; params[i]; i++) {
        snprintf(command, sizeof command, "SET_NETWORK %d %s", id, params[i]);
        if (!wpa_ok(command))
            return 0;
    }
    /* No quoted strings, shell arguments or persistent config. */
    if (req->length == 64) {
        memcpy(psk, req->key, 64);
        psk[64] = 0;
    } else {
        unsigned char pmk[32];
        int ok = PKCS5_PBKDF2_HMAC_SHA1((const char *)req->key, req->length, req->ap.ssid,
                                         req->ap.length, 4096, sizeof pmk, pmk);
        if (ok)
            hex_bytes(psk, pmk, sizeof pmk);
        erase_secret(pmk, sizeof pmk);
        if (!ok)
            return 0;
    }
    snprintf(command, sizeof command, "SET_NETWORK %d psk %s", id, psk);
    erase_secret(psk, sizeof psk);
    int ok = wpa_ok(command);
    erase_secret(command, sizeof command);
    if (!ok)
        return 0;
#ifdef WITH_WIFI_JOIN
    if (host_token() != 1)
        return 0;
#endif
    snprintf(command, sizeof command, "SELECT_NETWORK %d", id);
    return wpa_ok(command);
}

static void join_network(const struct request *req) {
    if (wpa <= 0 || req->ap.secure != 1 || !valid_key(req))
        return;
    int found = 0;
    for (unsigned i = 0; i < state.count; ++i)
        found |= same_network(&req->ap, &state.networks[i]);
    if (!found)
        return;
#ifdef WITH_WIFI_JOIN
    if (!scan_window || !station_up || join_requested || state.link != DISCONNECTED ||
        state.scanning || state.seconds_left < JOIN_MIN_SECONDS || host_token() != 1)
        return;
    join_requested = 1;
#else
    disconnect_wifi(DISCONNECTED);
    if (wpa < 1)
        return;
#endif
    char reply[64];
    if (wpa_request("ADD_NETWORK", reply, sizeof reply)) {
        int id;
        reply[strcspn(reply, "\r\n")] = 0;
        if (number(reply, &id) && id >= 0 && configure_psk(req, id)) {
            selected_id = id;
            state.selected = req->ap;
            state.link = ASSOCIATING;
            state.scanning = 0;
#ifndef WITH_WIFI_JOIN
            next_scan = now_ms() + 90000;
#endif
            link_timeout = now_ms() + 25000;
            dprintf(1, "WIFI association=requested\n");
            return;
        }
    }
    disconnect_wifi(RADIO_ERROR);
#ifdef WITH_WIFI_JOIN
    dprintf(1, "WIFI failed=4\n");
#endif
}

static int read_networks(char *reply, size_t size) {
    if (!wpa_request("SCAN_RESULTS", reply, size) || strncmp(reply, "bssid /", 7))
        return 0;
    int rows = 0;
    state.count = 0;
    memset(state.networks, 0, sizeof state.networks);
    char *line = strchr(reply, '\n'), *save = NULL;
    for (char *ap = line ? strtok_r(line+1, "\n", &save) : NULL; ap; ap = strtok_r(NULL, "\n", &save)) {
        rows++;
        add_network(&state, ap);
    }
    if (state.link == SEARCHING)
        state.link = DISCONNECTED;
    dprintf(1, "WIFI scan=complete networks=%d\n", rows);
    dprintf(1, "WIFI listed=%u\n", (unsigned)state.count);
    return 1;
}

#ifdef WITH_WIFI_JOIN
#include "station_trial.h"
#else
static void check_link(long now) {
    char text[4096];
    if (!state.selected.length || now < next_status)
        return;
    next_status = now + 1000;
    char id[24];
    snprintf(id, sizeof id, "id=%d", selected_id);
    if (selected_id < 0 || !wpa_request("STATUS", text, sizeof text) ||
        !station_field(text, "wpa_state=COMPLETED") || !station_field(text, id)) {
        if (state.link != ASSOCIATING) {
            stop_dhcp();
            state.link = ASSOCIATING;
            link_timeout = now + 25000;
        }
        if (now >= link_timeout) {
            dprintf(1, "WIFI association=timeout\n");
            disconnect_wifi(AUTH_FAILED);
        }
        return;
    }
    if (state.link == ASSOCIATING) {
        dhcp = request_lease();
        state.link = DHCP;
        link_timeout = now + 24000;
        dprintf(1, "WIFI association=completed\n");
    }
    char address[INET_ADDRSTRLEN];
    if (!running(dhcp)) {
        dhcp = 0;
        dprintf(1, "WIFI lease=stopped\n");
        disconnect_wifi(DHCP_FAILED);
    } else if (!get("/run/lease", address, sizeof address) &&
               inet_pton(AF_INET, address, state.ipv4) == 1) {
        if (state.link != CONNECTED)
            dprintf(1, "WIFI lease=ipv4\n");
        state.link = CONNECTED;
    } else if (state.link == CONNECTED) {
        state.link = DHCP;
        link_timeout = now + 24000;
        memset(state.ipv4, 0, sizeof state.ipv4);
    } else if (now >= link_timeout) {
        dprintf(1, "WIFI lease=timeout\n");
        disconnect_wifi(DHCP_FAILED);
    }
}

static void wifi_tick(long now) {
    if (wpa < 0)
        return;
    if (access("/sys/class/net/wlan0", F_OK)) {
        if (wpa > 0) {
            disconnect_wifi(RADIO_ERROR);
            stop_client(wpa);
            wpa = -1;
        }
        return;
    }
    if (!wpa) {
        wpa = service((char *[]){"/bin/wpa_supplicant", "-Dnl80211", "-iwlan0", "-c/etc/wpa.conf", NULL});
        state.link = SEARCHING;
        next_scan = now + 1000;
        return;
    }
    if (!running(wpa)) {
        dprintf(1, "WIFI supplicant=0\n");
        wpa = -1;
        disconnect_wifi(RADIO_ERROR);
        return;
    }
    check_link(now);
    if (wpa < 1 || (state.link == CONNECTED && !state.scanning && next_scan) ||
        now < next_scan || state.link == ASSOCIATING || state.link == DHCP)
        return;
    char reply[8192];
    if (!state.scanning) {
        next_scan = now + 2000;
        if (!wpa_ok("SCAN"))
            return;
        dprintf(1, "WIFI supplicant=1 scan=started\n");
        state.scanning = 1;
        scan_ready = now + 12000;
        next_scan = now + 3000;
        return;
    }
    if (now < scan_ready && wpa_request("STATUS", reply, sizeof reply) &&
        station_field(reply, "wpa_state=SCANNING")) {
        next_scan = now + 500;
        return;
    }
    state.scanning = 0;
    next_scan = now + 90000;
    read_networks(reply, sizeof reply);
}
#endif
