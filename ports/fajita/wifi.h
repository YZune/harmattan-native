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

#include "station.h"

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
