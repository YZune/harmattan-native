/* File publication and mock wlan0 operations in an isolated test directory. */
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../lease.h"
#include "../sysread.h"

enum { SIOCDELRT, SIOCADDRT, SIOCSIFADDR, SIOCSIFNETMASK };
static int added, removed, fail;
static struct in_addr current;

static int configure(int operation, struct in_addr ip) {
    if (operation == SIOCSIFADDR)
        current = ip;
    return 1;
}

static int with_route(struct in_addr router, int operation) {
    assert(router.s_addr == inet_addr("192.0.2.1"));
    if (operation == SIOCADDRT)
        ++added;
    else
        ++removed;
    return !fail;
}

#define NET_ROOT "."
#include "../lease_files.h"

static void empty(void) {
    assert(access(ADDRESS_FILE, F_OK) && access(ROUTER_FILE, F_OK) && access(RESOLVER_FILE, F_OK));
    assert(!current.s_addr);
}

int main(void) {
    assert(!mkdir("run", 0700) && !mkdir("etc", 0700));
    assert(!unsetenv("interface"));
    assert(dhcp_event("bound") == 1 && dhcp_event("renew") == 1);
    setenv("interface", "", 1);
    assert(dhcp_event("bound") == 1);
    empty();
    setenv("interface", "other", 1);
    assert(dhcp_event("bound") == 1);
#ifdef WITH_USB_NET
    setenv("interface", "wlan0", 1);
    assert(dhcp_event("bound") == 1);
    setenv("interface", "usb0", 1);
#else
    setenv("interface", "usb0", 1);
    assert(dhcp_event("bound") == 1);
    setenv("interface", "wlan0", 1);
#endif
    setenv("ip", "192.0.2.40", 1);
    setenv("subnet", "255.255.255.0", 1);
    setenv("router", "192.0.2.1", 1);
    setenv("dns", "192.0.2.1 198.51.100.5", 1);
    assert(!dhcp_event("bound") && added == 1 && !removed);
    char value[96];
    assert(!get(ADDRESS_FILE, value, sizeof value) && !strcmp(value, "192.0.2.40"));
    assert(current.s_addr == inet_addr(value));
    /* A stale callback for a different or missing interface cannot replace
     * or tear down the current lease. */
    assert(!unsetenv("interface"));
    assert(dhcp_event("deconfig") == 1);
    setenv("interface", NET_INTERFACE "1", 1);
    assert(dhcp_event("nak") == 1 && dhcp_event("renew") == 1);
    assert(!removed && current.s_addr == inet_addr(value));
    assert(!get(ADDRESS_FILE, value, sizeof value) && !strcmp(value, "192.0.2.40"));
    setenv("interface", NET_INTERFACE, 1);
    assert(!get(RESOLVER_FILE, value, sizeof value) && !strcmp(value, "nameserver 192.0.2.1"));
    struct stat st;
    assert(!stat(RESOLVER_FILE, &st) && (st.st_mode & 0777) == 0644);
    setenv("dns", "203.0.113.5", 1);
    assert(!dhcp_event("renew") && added == 1 && !removed);
    assert(!get(RESOLVER_FILE, value, sizeof value) && !strcmp(value, "nameserver 203.0.113.5"));
    setenv("subnet", "255.255.255.128", 1);
    assert(!dhcp_event("renew") && added == 2 && removed == 1);
    setenv("dns", "bad", 1);
    assert(dhcp_event("renew") == 2 && removed == 2);
    empty();
    setenv("dns", "192.0.2.1", 1);
    fail = 1;
    assert(dhcp_event("bound") == 3);
    empty();
    fail = 0;
    assert(!dhcp_event("bound") && !dhcp_event("deconfig"));
    empty();
    assert(!dhcp_event("bound") && !dhcp_event("nak"));
    empty();
}
