/* The address file is the commit marker observed by the UI. Publish it
 * after the route and resolver, and withdraw it first on deconfiguration.
 * The caller defines NET_ROOT as the root of the private RAM filesystem. */
#define ROUTER_FILE NET_ROOT "/run/router"
#define ADDRESS_FILE NET_ROOT "/run/lease"
#define RESOLVER_FILE NET_ROOT "/etc/resolv.conf"

static int replace_text(const char *path, const char *temporary, const char *value, mode_t mode) {
    unlink(temporary);
    int fd = open(temporary, O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_EXCL, 0600);
    if (fd < 0)
        return 0;
    size_t length = strlen(value);
    int complete = write(fd, value, length) == (ssize_t)length && !fchmod(fd, mode);
    if (!close(fd) && complete && !rename(temporary, path))
        return 1;
    unlink(temporary);
    return 0;
}

static void clear_lease(void) {
    unlink(ADDRESS_FILE);
    unlink(RESOLVER_FILE);
    struct in_addr zero = {0}, router;
    char route[2 * INET_ADDRSTRLEN + 1];
    if (!get(ROUTER_FILE, route, sizeof route)) {
        route[strcspn(route, " ")] = 0;
        if (inet_pton(AF_INET, route, &router) == 1)
            with_route(router, SIOCDELRT);
    }
    unlink(ROUTER_FILE);
    configure(SIOCSIFADDR, zero);
}

static int dhcp_event(const char *event) {
    const char *interface_name = getenv("interface");
    if (!interface_name || strcmp(interface_name, NET_INTERFACE))
        return 1;
    if (!strcmp(event, "deconfig") || !strcmp(event, "nak")) {
        clear_lease();
        return 0;
    }
    if (strcmp(event, "bound") && strcmp(event, "renew"))
        return 1;
    struct lease l = {0};
    if (!parse_lease(&l, getenv("ip"), getenv("subnet"), getenv("router"), getenv("dns"))) {
        clear_lease();
        return 2;
    }
    char ip[INET_ADDRSTRLEN], gw[INET_ADDRSTRLEN], mask[INET_ADDRSTRLEN];
    char route[2 * INET_ADDRSTRLEN + 1], previous[INET_ADDRSTRLEN], old_route[sizeof route];
    if (!inet_ntop(AF_INET, &l.ip, ip, sizeof ip) || !inet_ntop(AF_INET, &l.router, gw, sizeof gw) ||
        !inet_ntop(AF_INET, &l.mask, mask, sizeof mask))
        goto fail;
    snprintf(route, sizeof route, "%s %s", gw, mask);
    if (get(ADDRESS_FILE, previous, sizeof previous) || strcmp(previous, ip) ||
        get(ROUTER_FILE, old_route, sizeof old_route) || strcmp(old_route, route)) {
        clear_lease();
        if (!configure(SIOCSIFADDR, l.ip) || !configure(SIOCSIFNETMASK, l.mask) ||
            !replace_text(ROUTER_FILE, ROUTER_FILE ".new", route, 0600) ||
            !with_route(l.router, SIOCADDRT))
            goto fail;
    }
    char dns[80] = {0}, ns[INET_ADDRSTRLEN];
    for (unsigned i = 0; i < l.servers; ++i) {
        if (!inet_ntop(AF_INET, &l.dns[i], ns, sizeof ns))
            goto fail;
        size_t offset = strlen(dns);
        snprintf(dns + offset, sizeof dns - offset, "nameserver %s\n", ns);
    }
    if (replace_text(RESOLVER_FILE, RESOLVER_FILE ".new", dns, 0644) &&
        replace_text(ADDRESS_FILE, ADDRESS_FILE ".new", ip, 0600))
        return 0;
fail:
    clear_lease();
    return 3;
}
