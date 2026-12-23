/* Read-only kernel observations after the original driver registered.
 * Do not put interface addresses or AP identifiers on the status wire. */
#include <netinet/in.h>
struct wcn_lease_snapshot {
    unsigned char address[4], mask[4];
    char lease[128], routes[4096];
};
_Static_assert(sizeof(struct wcn_lease_snapshot) == 4232, "Rust lease ABI");
extern int wcn_lease(const struct wcn_lease_snapshot *);

static int wcn_listener, wcn_bound;

static int station_marker(const char *name) {
    struct stat st;
    return !lstat(name, &st) && S_ISREG(st.st_mode) && !(st.st_mode & 0077) &&
        !st.st_uid && st.st_nlink == 1 && !st.st_size;
}

static int station_authorized(void) {
#ifdef WCN739_RESIDENT
    /* Only the explicit on-device WLAN switch, created after a physical
     * contact and the MCE master/WLAN request, authorizes association. */
    return station_marker("/run/wcn-request");
#else
    return station_marker("/run/wcn-join-once");
#endif
}

/* A change from the original UI is possible only after the kernel and
 * libconic have independently confirmed the initial IAP. */
static int station_changing(void) {
#ifdef WCN739_SETTINGS
    return station_marker("/run/wcn-user") && station_marker("/run/wcn-connected");
#else
    return 0;
#endif
}

static int wlan_address(int fd, unsigned long operation, unsigned char addr[4]) {
    struct ifreq req = {.ifr_name = "wlan0"};
    if (ioctl(fd, operation, &req) || req.ifr_addr.sa_family != AF_INET)
        return 0;
    const struct sockaddr_in *ipv4 = (const struct sockaddr_in *)&req.ifr_addr;
    memcpy(addr, &ipv4->sin_addr, 4);
    return 1;
}

static int station_has_lease(void) {
    struct wcn_lease_snapshot snap = {0};
    if (get("/var/run/dhcp-params.conf", snap.lease, sizeof snap.lease))
        return 0;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int ok = wlan_address(fd, SIOCGIFADDR, snap.address) && wlan_address(fd, SIOCGIFNETMASK, snap.mask);
    close(fd);
    if (!ok)
        return 0;
    fd = open("/proc/net/route", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return 0;
    ssize_t size = read(fd, snap.routes, sizeof snap.routes);
    close(fd);
    return size > 0 && (size_t)size < sizeof snap.routes && wcn_lease(&snap);
}

static int station_sample(long elapsed) {
    int up = flags_match("/sys/class/net/wlan0/flags", IFF_UP, IFF_UP) == 1;
    int carrier = up && attr_is("/sys/class/net/wlan0/carrier", "1");
    int leased = carrier && station_authorized() && station_has_lease();
    if (wcn_bound && !leased && !station_changing())
        return 0;
    wcn_bound = leased;
    const char *phase = leased ? "lease" : carrier ? "carrier" : up ? "up" : "idle";
    dprintf(1, "WCN_LINK state=%s ms=%ld\n", phase, elapsed);
    return 1;
}
