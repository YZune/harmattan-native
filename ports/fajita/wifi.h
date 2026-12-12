/* Private wpa_supplicant control socket. No network is configured on boot. */
static int wpa_request(const char *command, char *reply, size_t size) {
    static unsigned sequence;
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 0;
    struct sockaddr_un local = {.sun_family = AF_UNIX};
    struct sockaddr_un peer = {.sun_family = AF_UNIX, .sun_path = "/run/wpa/wlan0"};
    /* A late response after a timeout must not satisfy the next request. */
    snprintf(local.sun_path, sizeof local.sun_path, "/run/wpa-client-%u", ++sequence);
    struct pollfd pollfd = {fd, POLLIN, 0};
    ssize_t n = 0;
    if (!bind(fd, (struct sockaddr *)&local, sizeof local) &&
        !connect(fd, (struct sockaddr *)&peer, sizeof peer) &&
        send(fd, command, strlen(command), MSG_NOSIGNAL) == (ssize_t)strlen(command) &&
        poll(&pollfd, 1, 750) == 1 && (pollfd.revents & POLLIN))
        n = recv(fd, reply, size - 1, MSG_TRUNC);
    close(fd);
    unlink(local.sun_path);
    if (n < 1 || (size_t)n >= size || memchr(reply, 0, n))
        return 0;
    reply[n] = 0;
    return 1;
}

#ifdef WITH_WIFI_JOIN
#include "networks.h"
/* A separate listener detects loss between STATUS polls. The event
 * bodies and assigned addresses never leave the handset. */
static int observer = -1;

static int observe_station(void) {
    struct sockaddr_un local = {.sun_family = AF_UNIX, .sun_path = "/run/wpa-observer"};
    struct sockaddr_un peer = {.sun_family = AF_UNIX, .sun_path = "/run/wpa/wlan0"};
    observer = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    struct pollfd p = {observer, POLLIN, 0};
    char answer[8];
    return observer >= 0 && !bind(observer, (struct sockaddr *)&local, sizeof local) &&
           !chmod(local.sun_path, 0600) && !connect(observer, (struct sockaddr *)&peer, sizeof peer) &&
           send(observer, "ATTACH", 6, MSG_NOSIGNAL) == 6 &&
           poll(&p, 1, 750) == 1 && (p.revents & POLLIN) &&
           recv(observer, answer, sizeof answer, MSG_TRUNC) == 3 && !memcmp(answer, "OK\n", 3);
}

static enum station_fault station_events(struct station_observation *seen) {
    for (int i = 0; i < 64; ++i) {
        char data[4096];
        ssize_t n = recv(observer, data, sizeof data - 1, MSG_TRUNC);
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            return ST_OK;
        if (n <= 0)
            return ST_RECEIVE;
        if ((size_t)n >= sizeof data || memchr(data, 0, n))
            return ST_TRUNCATED;
        data[n] = 0;
        enum station_fault fault = station_event(data, join_requested, seen);
        if (fault != ST_OK)
            return fault;
    }
    return ST_BACKLOG;
}

static int address_present(const void *ip) {
    struct ifreq req = {0};
    strcpy(req.ifr_name, NET_INTERFACE);
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int ok = !ioctl(fd, SIOCGIFADDR, &req);
    close(fd);
    struct sockaddr_in address;
    memcpy(&address, &req.ifr_addr, sizeof address);
    return ok && address.sin_family == AF_INET && unicast(address.sin_addr) &&
           !memcmp(&address.sin_addr, ip, sizeof address.sin_addr);
}
#endif

#include "station.h"

#ifdef WITH_WIFI
/* The stock sysuid subscribes through ContextKit. Never put SSIDs or
 * addresses in a public property. "connected" requires an active lease. */
static void publish_link(void) {
    static int last = -1;
    int status = wpa <= 0 || state.link == RADIO_ERROR || access("/run/wpa/wlan0", F_OK) ? 0 :
                 state.link == CONNECTED ? 3 :
                 (state.link == ASSOCIATING || state.link == DHCP) ? 2 : 1;
    if (last == status)
        return;
    const char *values[] = {"off", "disconnected", "connecting", "connected"};
    const char *value = values[status];
    int fd = open("/run/wifi-next", O_CREAT | O_WRONLY | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0)
        return;
    int ok = write(fd, value, strlen(value)) == (ssize_t)strlen(value) && !fchmod(fd, 0644);
    close(fd);
    if (ok && !rename("/run/wifi-next", "/run/wifi-state"))
        last = status;
}
#endif
