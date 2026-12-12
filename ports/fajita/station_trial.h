/* One empty station, one list, one local selection. No polling for new
 * networks or recovery loop. A loss ends this particular RAM test. */
static void stop_trial(enum station_fault failure) {
    disconnect_wifi(failure == ST_ASSOC ? AUTH_FAILED :
                    failure == ST_DHCP || failure == ST_ADDRESS ? DHCP_FAILED : RADIO_ERROR);
    stop_client(wpa);
    wpa = -1;
    dprintf(1, "WIFI failed=%d\n", failure);
}

static void monitor_connection(long now) {
    static long since, next;
    char status[4096], id[32];
    snprintf(id, sizeof id, "id=%d", selected_id);
    if (selected_id < 0 || !wpa_request("STATUS", status, sizeof status)) {
        stop_trial(ST_ASSOC);
        return;
    }
    if (!station_field(status, "wpa_state=COMPLETED")) {
        if (state.link != ASSOCIATING || now >= link_timeout)
            stop_trial(ST_ASSOC);
        return;
    }
    if (!station_field(status, id) || !station_field(status, "key_mgmt=WPA2-PSK") ||
        !station_field(status, "pairwise_cipher=CCMP") || !station_field(status, "group_cipher=CCMP") ||
        !attr_is("/sys/class/net/wlan0/carrier", "1") || host_token() != 1) {
        stop_trial(ST_ASSOC);
        return;
    }
    if (state.link == ASSOCIATING) {
        dprintf(1, "WIFI association=completed\n");
        dhcp = request_lease();
        state.link = DHCP;
        link_timeout = now + 24000;
    }
    if (!running(dhcp)) {
        dhcp = 0;
        stop_trial(ST_DHCP);
        return;
    }
    char address[INET_ADDRSTRLEN];
    struct in_addr ip;
    if (get("/run/lease", address, sizeof address)) {
        if (state.link != DHCP || now >= link_timeout)
            stop_trial(ST_DHCP);
        return;
    }
    if (inet_pton(AF_INET, address, &ip) != 1 || !address_present(&ip) ||
        (state.link == CONNECTED && memcmp(&ip, state.ipv4, sizeof ip))) {
        stop_trial(ST_ADDRESS);
        return;
    }
    if (state.link == DHCP) {
        memcpy(state.ipv4, &ip, sizeof ip);
        state.link = CONNECTED;
        since = next = now;
        dprintf(1, "WIFI lease=ipv4\n");
    }
    if (now >= next) {
        dprintf(1, "WIFI monitor carrier=1 ipv4=1 ms=%ld\n", now - since);
        next = now + 10000;
    }
}

static void wifi_tick(long now) {
    static struct station_observation seen;
    if (!scan_window || wpa < 0 || state.link == RADIO_OFF || state.link == RADIO_ERROR)
        return;
    if (host_token() != 1) {
        stop_trial(ST_HOST);
        return;
    }
    if (!station_started) {
        station_started = 1;
        dprintf(1, "WIFI station=starting\n");
        wpa = service((char *[]){"/bin/wpa_supplicant", "-Dnl80211", "-iwlan0", "-c/etc/wpa.conf", NULL});
        link_timeout = now + 10000;
        if (wpa <= 0)
            stop_trial(ST_START);
        return;
    }
    if (!running(wpa)) {
        wpa = -1;
        stop_trial(ST_START);
        return;
    }
    if (!station_up) {
        char reply[32];
        if (now >= link_timeout) {
            stop_trial(ST_START);
            return;
        }
        if (!wpa_request("PING", reply, sizeof reply) || strcmp(reply, "PONG\n") ||
            flags_match("/sys/class/net/wlan0/flags", IFF_UP, IFF_UP) != 1)
            return;
        if (!attr_is("/sys/class/net/wlan0/carrier", "0") || !observe_station() ||
            !wpa_ok("STA_AUTOCONNECT 0")) {
            stop_trial(ST_LISTENER);
            return;
        }
        station_up = 1;
        if (host_token() != 1 || !wpa_ok("SCAN")) {
            stop_trial(ST_SCAN);
            return;
        }
        state.scanning = 1;
        link_timeout = now + 18000;
        dprintf(1, "WIFI supplicant=1 scan=started\n");
        return;
    }
    int reported = seen.no_profile;
    enum station_fault fault = station_events(&seen);
    if (fault != ST_OK) {
        stop_trial(fault);
        return;
    }
    if (seen.no_profile && !reported)
        dprintf(1, "WIFI scan=no_profile\n");
    if (state.scanning) {
        char reply[8192];
        if (now >= link_timeout || (seen.results && !read_networks(reply, sizeof reply))) {
            stop_trial(ST_SCAN);
            return;
        }
        if (seen.results)
            state.scanning = 0;
    } else if (join_requested && now >= next_status) {
        next_status = now + 1000;
        monitor_connection(now);
    }
}
