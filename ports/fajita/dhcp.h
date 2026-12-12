/* IPv4 on one compile-time interface. udhcpc calls this binary directly, never sh. */
#include <net/if.h>
#include <net/route.h>
#include "lease.h"

static int configure(int operation, struct in_addr ip) {
    struct ifreq r = {0};
    strcpy(r.ifr_name, NET_INTERFACE);
    struct sockaddr_in value = {.sin_family = AF_INET, .sin_addr = ip};
    memcpy(&r.ifr_addr, &value, sizeof value);
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int rc = ioctl(fd, operation, &r);
    close(fd);
    return !rc;
}

static int with_route(struct in_addr router, int operation) {
    struct rtentry route = {0};
    route.rt_dst.sa_family = route.rt_genmask.sa_family = AF_INET;
    struct sockaddr_in value = {.sin_family = AF_INET, .sin_addr = router};
    memcpy(&route.rt_gateway, &value, sizeof value);
    route.rt_flags = RTF_UP | RTF_GATEWAY;
    route.rt_dev = (char *)NET_INTERFACE;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int rc = ioctl(fd, operation, &route);
    close(fd);
    return !rc;
}

#ifdef WITH_USB_NET
static int usb_interface(int up) {
    struct ifreq r = {0};
    strcpy(r.ifr_name, NET_INTERFACE);
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int ok = !ioctl(fd, SIOCGIFFLAGS, &r);
    if (ok) {
        if (up)
            r.ifr_flags |= IFF_UP;
        else
            r.ifr_flags &= ~IFF_UP;
        ok = !ioctl(fd, SIOCSIFFLAGS, &r);
    }
    close(fd);
    return ok;
}
#endif

#define NET_ROOT ""
#include "lease_files.h"
#include <sys/file.h>

/* A bound/renew callback may outlive udhcpc. Serialize changes with
 * disconnect and accept only direct children of the currently permitted
 * client. The marker is private to root and never sent to the host. */
static int lock_client(void) {
    int fd = open("/run/dhcp-client", O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd >= 0 && flock(fd, LOCK_EX)) {
        close(fd);
        fd = -1;
    }
    return fd;
}

static int client_event(const char *event) {
    int fd = lock_client();
    pid_t client = 0;
    if (fd < 0)
        return 1;
    int rc = 1;
    if (read(fd, &client, sizeof client) == sizeof client && client > 1 && client == getppid())
        rc = dhcp_event(event);
    close(fd);
    return rc;
}

static pid_t request_lease(void) {
    int fd = lock_client();
    if (fd < 0)
        return -1;
    pid_t client = service((char *[]){"udhcpc", "-f", "-R", "-i", NET_INTERFACE, "-s", "/bin/hardware", NULL});
    if (client > 1 && write(fd, &client, sizeof client) != sizeof client) {
        kill(client, SIGKILL);
        waitpid(client, NULL, 0);
        client = -1;
    }
    close(fd);
    return client;
}

static void withdraw_lease(void) {
    int fd = lock_client();
    if (fd >= 0) {
        if (ftruncate(fd, 0))
            unlink("/run/dhcp-client");
        clear_lease();
        close(fd);
    } else {
        unlink("/run/dhcp-client");
        clear_lease();
    }
}
