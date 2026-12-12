/* Offline integration of the actual station state machine. No socket,
 * subprocess, real network or secret. Test strings never go to stdout. */
#define _POSIX_C_SOURCE 200809L
#include <arpa/inet.h>
#include <assert.h>
#include <stdarg.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "../controls.h"

enum { CLIENT = 123, LEASE = 124 };
static struct controls state;
static int alive, leased, requests, selects, additions, forgets, disconnected;
static int key_sent, derive, fail_remove, fail_psk, refuse_auth;
static const char *status = "wpa_state=SCANNING\n";
static const char *address;
static long clock_ms;
static char trace[4096];

static long now_ms(void) { return clock_ms; }
#ifdef WITH_WIFI_JOIN
#include "../networks.h"
#define IFF_UP 1
static int scan_window, station_started, station_up, join_requested;
static int selected_carrier, permit = 1, valid_address = 1, events_ok = 1, scans, finished;
static int host_token(void) { return permit; }
static int observe_station(void) { return 1; }
static enum station_fault station_events(struct station_observation *seen) {
    if (!events_ok)
        return station_event("<3>CTRL-EVENT-DISCONNECTED reason=2", join_requested, seen);
    if (finished && !seen->results) {
        assert(station_event("<3>CTRL-EVENT-SCAN-RESULTS ", join_requested, seen) == ST_OK);
        return station_event("<3>CTRL-EVENT-NETWORK-NOT-FOUND ", join_requested, seen);
    }
    return ST_OK;
}
static int flags_match(const char *path, unsigned mask, unsigned expected) {
    assert(!strcmp(path, "/sys/class/net/wlan0/flags") && mask == IFF_UP && expected == IFF_UP);
    return 1;
}
static int attr_is(const char *path, const char *value) {
    assert(!strcmp(path, "/sys/class/net/wlan0/carrier"));
    return !strcmp(value, selected_carrier ? "1" : "0");
}
static int address_present(const void *ip) {
    assert(ip);
    return valid_address;
}
#else
static int available = 1;
static int present(const char *name, int how) {
    assert(!strcmp(name, "/sys/class/net/wlan0") && how == F_OK);
    return available ? 0 : -1;
}
#endif

static pid_t service(char *const args[]) {
    assert(!strcmp(args[0], "/bin/wpa_supplicant") && !strcmp(args[2], "-iwlan0"));
    assert(!alive);
    alive = 1;
    return CLIENT;
}

static int running(pid_t pid) {
    return pid == CLIENT ? alive : pid == LEASE && leased;
}

static void stop_client(pid_t pid) {
    if (pid == LEASE)
        leased = 0;
    else if (pid == CLIENT)
        alive = 0;
    else
        assert(!pid);
}

static pid_t request_lease(void) {
    assert(!leased && alive);
    requests++;
    leased = 1;
    return LEASE;
}

static void withdraw_lease(void) {
    assert(!leased);
    address = NULL;
}

static int get(const char *path, char *buf, size_t size) {
    assert(!strcmp(path, "/run/lease"));
    if (!address)
        return -1;
    assert(strlen(address) < size);
    strcpy(buf, address);
    return 0;
}

static int event(int fd, const char *format, ...) {
    assert(fd == 1);
    va_list args;
    va_start(args, format);
    size_t room = sizeof trace - strlen(trace);
    int length = vsnprintf(trace + strlen(trace), room, format, args);
    assert(length > 0 && (size_t)length < room);
    va_end(args);
    return length;
}

static int wpa_request(const char *command, char *reply, size_t size) {
    assert(alive && !strstr(command, "test-key") && !strstr(command, "TestNet"));
    const char *value = "OK\n";
#ifdef WITH_WIFI_JOIN
    if (!strcmp(command, "PING"))
        value = "PONG\n";
    else if (!strcmp(command, "SCAN"))
        assert(++scans == 1);
    else if (!strcmp(command, "STA_AUTOCONNECT 0"))
        assert(!scans);
    else
#endif
    if (!strcmp(command, "SCAN_RESULTS"))
        value = "bssid / frequency / signal level / flags / ssid\n"
                "02:00:00:00:00:01\t2437\t-52\t[WPA2-PSK-CCMP][ESS]\tTestNet\n"
                "02:00:00:00:00:02\t2437\t-76\t[ESS]\tOther\n";
    else if (!strcmp(command, "STATUS"))
        value = status;
    else if (!strcmp(command, "ADD_NETWORK")) {
        additions++;
        value = "41\n";
    } else if (!strcmp(command, "DISCONNECT"))
        disconnected++;
    else if (!strcmp(command, "REMOVE_NETWORK all")) {
        forgets++;
        if (fail_remove)
            return 0;
    } else if (!strncmp(command, "SET_NETWORK 41 psk ", 19)) {
        assert(strlen(command+19) == 64 && strspn(command+19, "ab") == 64);
        key_sent++;
        if (fail_psk)
            value = "FAIL\n";
    } else if (!strcmp(command, "SELECT_NETWORK 41")) {
        assert(key_sent);
        selects++;
    } else {
        assert(!strcmp(command, "SCAN") ||
               !strcmp(command, "SET_NETWORK 41 ssid 546573744e6574") ||
               !strcmp(command, "SET_NETWORK 41 proto RSN") ||
               !strcmp(command, "SET_NETWORK 41 key_mgmt WPA-PSK") ||
               !strcmp(command, "SET_NETWORK 41 pairwise CCMP") ||
               !strcmp(command, "SET_NETWORK 41 group CCMP") ||
               !strcmp(command, "SET_NETWORK 41 ieee80211w 1"));
    }
    assert(strlen(value) < size);
    strcpy(reply, value);
    return 1;
}

#define access present
#define dprintf event
#include "../station.h"
#undef dprintf
#undef access

/* Stub only the external library call. Check byte lengths and parameters. */
int PKCS5_PBKDF2_HMAC_SHA1(const char *in, int n, const unsigned char *ssid, int length,
                           int iterations, int bytes, unsigned char *out) {
    assert(n == 8 && !memcmp(in, "test-key", 8));
    assert(length == 7 && !memcmp(ssid, "TestNet", 7));
    assert(iterations == 4096 && bytes == 32);
    derive++;
    memset(out, 0xab, bytes);
    return !refuse_auth;
}

static void tick(long delta) {
    clock_ms += delta;
    wifi_tick(clock_ms);
}

#ifdef WITH_WIFI_JOIN
int main(int argc, char **argv) {
    const char *fault = argc == 2 ? argv[1] : "";
    struct station_observation obs = {0};
    assert(station_event("<3>CTRL-EVENT-NETWORK-NOT-FOUND ", 0, &obs) == ST_OK);
    assert(obs.no_profile && !obs.results);
    assert(station_event("<3>CTRL-EVENT-SCAN-RESULTS", 0, &obs) == ST_OK && obs.results);
    assert(station_event("<3>CTRL-EVENT-NETWORK-NOT-FOUND", 0, &obs) == ST_OK && obs.results);
    assert(station_event("<3>CTRL-EVENT-NETWORK-NOT-FOUND ", 1, &obs) == ST_NO_TARGET);
    assert(station_event("<3>Trying 'CTRL-EVENT-ASSOC-REJECT'", 1, &obs) == ST_OK);
    assert(station_event("<3>CTRL-EVENT-ASSOC-REJECT status=1", 1, &obs) == ST_REJECT);
    assert(station_event("<3>CTRL-EVENT-DISCONNECTED reason=2", 1, &obs) == ST_DISCONNECT);
    assert(station_event("<3>CTRL-EVENT-SSID-TEMP-DISABLED id=41", 1, &obs) == ST_DISABLED);
    assert(station_event("<3>CTRL-EVENT-SCAN-FAILED ret=-1", 0, &obs) == ST_SCAN_FAILED);
    assert(station_event("<3>CTRL-EVENT-TERMINATING", 0, &obs) == ST_TERMINATED);
    assert(station_event("<3>CTRL-EVENT-INTERFACE-DISABLED", 0, &obs) == ST_INTERFACE);
    state.link = SEARCHING;
    tick(0);
    assert(!alive && !scans);
    scan_window = 1;
    tick(100);
    assert(alive && !scans);
    tick(100);
    assert(state.scanning && !state.count && !join_requested);
    tick(1000);
    assert(!state.count);
    finished = 1;
    tick(500);
    assert(state.link == DISCONNECTED && state.count == 2 && !state.scanning);
    assert(strstr(trace, "WIFI scan=no_profile\nWIFI scan=complete networks=2\n"));
    tick(90001);
    assert(scans == 1 && !join_requested && !requests);
    struct request req = {.action=JOIN, .length=8, .key="test-key", .ap=state.networks[0]};
    state.seconds_left = JOIN_MIN_SECONDS-1;
    join_network(&req);
    state.seconds_left++;
    req.ap = state.networks[1];
    join_network(&req);
    req.ap = state.networks[0];
    permit = 0;
    join_network(&req);
    permit = 1;
    assert(!join_requested && !selects && !additions && !derive);
    join_network(&req);
    join_network(&req);
    assert(join_requested && selects == 1 && derive == 1 && state.link == ASSOCIATING);
    if (!strcmp(fault, "timeout")) {
        tick(26000);
        assert(!requests && !alive && state.link == AUTH_FAILED);
        return 0;
    }
    selected_carrier = 1;
    status = "id=41\nwpa_state=COMPLETED\nkey_mgmt=WPA2-PSK\npairwise_cipher=CCMP\ngroup_cipher=CCMP\n";
    if (!strcmp(fault, "cipher")) {
        status = "id=41\nwpa_state=COMPLETED\nkey_mgmt=WPA2-PSK\npairwise_cipher=CCMP\ngroup_cipher=TKIP\n";
        tick(1000);
        assert(!requests && !alive && state.link == AUTH_FAILED);
        return 0;
    }
    tick(1000);
    assert(state.link == DHCP && requests == 1 && leased);
    address = "192.0.2.123";
    tick(1000);
    assert(state.link == CONNECTED && state.ipv4[3] == 123);
    for (int n = 0; n < 60; ++n)
        tick(1000);
    assert(strstr(trace, "WIFI monitor carrier=1 ipv4=1 ms=60000\n"));
    assert(!strstr(trace, "TestNet") && !strstr(trace, "test-key") && !strstr(trace, "192.0.2."));
    assert(!strstr(trace, "abababab") && !strstr(trace, "02:00:"));
    fputs(trace, stdout);
    if (!strcmp(fault, "event")) events_ok = 0;
    else if (!strcmp(fault, "lease")) address = NULL;
    else if (!strcmp(fault, "address")) valid_address = 0;
    else if (!strcmp(fault, "carrier")) selected_carrier = 0;
    else if (!strcmp(fault, "host")) permit = 0;
    else status = "wpa_state=DISCONNECTED\n";
    tick(1000);
    assert(!alive && !leased && !address && !state.selected.length && !state.ipv4[3]);
    assert(strstr(trace, "WIFI failed="));
    permit = 1;
    join_network(&req);
    tick(200000);
    assert(!alive && !leased && requests == 1 && scans == 1 && selects == 1 && forgets == 1);
}
#else
int main(void) {
    tick(0);
    tick(1000);
    assert(state.scanning && !state.count);
    tick(3000);
    assert(state.scanning && !state.count);
    status = "wpa_state=DISCONNECTED\n";
    tick(500);
    assert(state.link == DISCONNECTED && state.count == 2 && !state.scanning);
    assert(!selects && !additions && !requests && !key_sent);

    struct request req = {.action=JOIN, .length=8, .key="test-key", .ap=state.networks[1]};
    join_network(&req);
    req.ap.secure = 1;
    join_network(&req);
    req.ap = state.networks[0];
    req.length = 7;
    join_network(&req);
    assert(!selects && !additions && !requests && !derive);
    req.length = 8;
    join_network(&req);
    assert(selects == 1 && key_sent == 1 && derive == 1 && state.link == ASSOCIATING);
    status = "id=410\nwpa_state=COMPLETED\n";
    tick(1000);
    assert(!requests && !leased);
    status = "id=41\nssid=wpa_state=COMPLETED\n";
    tick(1000);
    assert(!requests && !leased);
    status = "id=41\nwpa_state=COMPLETED\n";
    tick(1000);
    assert(state.link == DHCP && requests == 1);
    address = "192.0.2.123";
    tick(1000);
    assert(state.link == CONNECTED && state.ipv4[3] == 123);
    address = NULL;
    tick(1000);
    assert(state.link == DHCP && !state.ipv4[3]);
    address = "192.0.2.88";
    tick(1000);
    assert(state.link == CONNECTED && state.ipv4[3] == 88);
    status = "wpa_state=DISCONNECTED\n";
    tick(1000);
    assert(!leased && !address && !state.ipv4[3] && state.link == ASSOCIATING);
    tick(25000);
    assert(!state.selected.length && state.link == AUTH_FAILED);
    assert(selects == 1 && forgets == 2 && disconnected == 2);
    tick(1000);
    assert(!leased && selects == 1);

    status = "id=41\nwpa_state=COMPLETED\n";
    join_network(&req);
    tick(1000);
    tick(24000);
    assert(state.link == DHCP_FAILED && !address && !leased);
    join_network(&req);
    tick(1000);
    leased = 0;
    tick(1000);
    assert(state.link == DHCP_FAILED && !state.selected.length);

    refuse_auth = 1;
    join_network(&req);
    assert(state.link == RADIO_ERROR && selects == 3);
    refuse_auth = 0;
    fail_psk = 1;
    join_network(&req);
    assert(state.link == RADIO_ERROR && selects == 3 && !state.selected.length);
    fail_psk = 0;
    req.length = 64;
    memset(req.key, 'a', 64);
    join_network(&req);
    assert(state.link == ASSOCIATING && selects == 4 && derive == 5);
    tick(1000);
    address = "192.0.2.1";
    tick(1000);
    disconnect_wifi(DISCONNECTED);
    assert(!address && !leased && !state.selected.length && !state.ipv4[3]);
    tick(1000);
    assert(selects == 4 && state.link == DISCONNECTED);
    join_network(&req);
    fail_remove = 1;
    disconnect_wifi(DISCONNECTED);
    assert(!alive && wpa < 0 && state.link == RADIO_ERROR);
    tick(200000);
    assert(!alive && !leased);
    assert(strstr(trace, "WIFI association=requested\nWIFI association=completed\nWIFI lease=ipv4\n"));
    assert(!strstr(trace, "TestNet") && !strstr(trace, "test-key") && !strstr(trace, "192.0.2."));
    assert(!strstr(trace, "abababab") && !strstr(trace, "02:00:"));
}
#endif
