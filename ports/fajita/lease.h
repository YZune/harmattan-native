/* Only accept plain IPv4 addresses from the DHCP helper. Ignore host names,
 * search domains, additional routes and all other server-supplied text. */
#ifndef FAJITA_LEASE_H
#define FAJITA_LEASE_H
#include <arpa/inet.h>
#include <string.h>

#ifdef WITH_USB_NET
#define NET_INTERFACE "usb0"
#else
#define NET_INTERFACE "wlan0"
#endif

struct lease {
    struct in_addr ip, mask, router, dns[2];
    unsigned servers;
};

static inline int unicast(struct in_addr a) {
    uint32_t v = ntohl(a.s_addr);
    return v >= 0x01000000 && v < 0xe0000000 && (v >> 24) != 127;
}

static inline int address_list(const char *input, struct in_addr *out, int max) {
    int used = 0;
    if (!input)
        return 0;
    while (used < max && *input) {
        char value[INET_ADDRSTRLEN];
        size_t n = strcspn(input, " ");
        if (!n || n >= sizeof value)
            return 0;
        memcpy(value, input, n);
        value[n] = 0;
        if (inet_pton(AF_INET, value, &out[used]) != 1 || !unicast(out[used]))
            return 0;
        ++used;
        input += n;
        input += strspn(input, " ");
    }
    return used;
}

static inline int parse_lease(struct lease *l, const char *ip, const char *mask, const char *router,
                              const char *dns) {
    if (!ip || !mask || inet_pton(AF_INET, ip, &l->ip) != 1 || !unicast(l->ip) ||
        inet_pton(AF_INET, mask, &l->mask) != 1 || !address_list(router, &l->router, 1))
        return 0;
    uint32_t host = ~ntohl(l->mask.s_addr);
    uint32_t a = ntohl(l->ip.s_addr), g = ntohl(l->router.s_addr);
    if (host < 3 || host >= 0x1000000 || (host & (host + 1)) || ((a ^ g) & ~host) ||
        !(a & host) || (a & host) == host || !(g & host) || (g & host) == host || a == g)
        return 0;
    l->servers = address_list(dns, l->dns, 2);
    return l->servers > 0;
}
#endif
