/* No sockets, interfaces, system routes, subprocesses or files outside the
 * temporary test directory. Simulate loss during each stage of a lease. */
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#define WITH_USB_NET 1
#define NET_ROOT "."
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../controls.h"
#include "../sysread.h"
#include "../lease.h"
enum { SIOCDELRT, SIOCADDRT, SIOCSIFADDR, SIOCSIFNETMASK };
static int configure(int op, struct in_addr a) {
    (void)op;
    (void)a;
    return 1;
}
static int with_route(struct in_addr a, int op) {
    (void)a;
    (void)op;
    return 1;
}
#include "../lease_files.h"
static struct controls state;
static int alive, requests, up, refused;
static int usb_interface(int value) {
    up = value;
    return !refused;
}
static pid_t request_lease(void) {
    assert(up && !alive);
    ++requests;
    return alive = 100;
}
static void stop_client(pid_t id) {
    assert(id == alive);
    alive = 0;
}
static void withdraw_lease(void) {
    assert(!alive);
    clear_lease();
}
static int running(pid_t id) {
    return alive == id;
}
#include "../usb_network.h"

static void inactive(void) {
    assert(!alive && !up && !usb_client && access(ADDRESS_FILE, F_OK) &&
           access(USB_ONLINE, F_OK) && access(RESOLVER_FILE, F_OK) && access(ROUTER_FILE, F_OK));
    assert(!memcmp(state.ipv4, (unsigned char[4]){0}, 4));
}
static void write_value(const char *path, const char *text) {
    FILE *f = fopen(path, "w");
    assert(f && fprintf(f, "%s\n", text) > 0 && !fclose(f));
}
static void lease(const char *address) {
    setenv("interface", "usb0", 1);
    setenv("ip", address, 1);
    setenv("subnet", "255.255.255.0", 1);
    setenv("router", "192.0.2.1", 1);
    setenv("dns", "198.51.100.1", 1);
    assert(!dhcp_event("bound"));
}
int main(void) {
    char path[] = USB_IFNAME;
    for (int i = 0; i < 2; i++) {
        if (i)
            strcpy(path, USB_CARRIER);
        for (char *p = path+2; *p; ++p)
            if (*p == '/') {
                *p = 0;
                assert(!mkdir(path, 0700));
                *p = '/';
            }
    }
    assert(!mkdir("run", 0700) && !mkdir("etc", 0700));
    state.seconds_left = 120;
    write_value(USB_IFNAME, "wlan0");
    init_usb_network();
    assert(state.link == UNAVAILABLE);
    start_usb_network(1);
    inactive();
    write_value(USB_IFNAME, "usb0");
    init_usb_network();
    write_value(USB_CARRIER, "1");
    for (long t = 0; t < 50000; t += 250)
        usb_network_tick(t);
    assert(state.link == DISCONNECTED && !requests);
    inactive();
    state.seconds_left = 34;
    start_usb_network(1);
    inactive();
    state.seconds_left = 120;
    write_value(USB_CARRIER, "0");
    start_usb_network(100);
    usb_network_tick(200);
    assert(state.link == DHCP && up && !alive);
    usb_network_tick(25100);
    inactive();
    assert(state.link == DHCP_FAILED && !requests);
    start_usb_network(26000);
    write_value(USB_CARRIER, "1");
    usb_network_tick(26100);
    assert(alive && requests == 1 && state.link == DHCP);
    start_usb_network(26500);
    lease("192.0.2.22");
    usb_network_tick(27000);
    assert(!access(USB_ONLINE, F_OK) && state.link == CONNECTED && state.ipv4[3] == 22);
    lease("192.0.2.23");
    usb_network_tick(28000);
    assert(state.link == CONNECTED && state.ipv4[3] == 23 && requests == 1);
    end_usb_network(DISCONNECTED);
    inactive();
    for (int failure = 0; failure < 3; failure++) {
        long t = 30000 + failure * 5000;
        start_usb_network(t);
        usb_network_tick(t);
        lease("192.0.2.35");
        usb_network_tick(t + 500);
        assert(state.link == CONNECTED);
        if (!failure)
            write_value(USB_CARRIER, "0");
        else if (failure == 1)
            assert(!dhcp_event("nak"));
        else
            alive = 0;
        usb_network_tick(t + 1000);
        assert(state.link == DHCP_FAILED);
        inactive();
        write_value(USB_CARRIER, "1");
        usb_network_tick(t + 1500);
        inactive();
        assert(requests == 2 + failure);
    }
    start_usb_network(50000);
    usb_network_tick(50000);
    usb_network_tick(75000);
    inactive();
    refused = 1;
    start_usb_network(80000);
    assert(state.link == UNAVAILABLE);
    inactive();
}
