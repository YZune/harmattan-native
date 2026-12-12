/* Linux UAPI headers, simulated kernel. No real sockets, names or radio. */
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <net/if.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <linux/genetlink.h>
#include <linux/nl80211.h>
#include "../controls.h"
#include "../radio.h"

#ifndef __linux__
#define AF_NETLINK 16
#define SOL_NETLINK 270
#define SOCK_CLOEXEC 0x80000
#define SOCK_NONBLOCK 0x800
#endif

enum { NETLINK_FD = 42, IOCTL_FD, FAMILY = 34, GROUP = 12, IFACE = 5 };
static struct controls state;
static struct radio radio_state;
static int scan_link_open, scan_window, revoked;
static int host_token(void) { return !revoked; }
static int sends, opened, carrier, user_source, truncated, already_up;
static uint32_t queue[256];
static size_t used;
static char logbuf[1024];

static int capture(int fd, const char *fmt, ...) {
    assert(fd == 1);
    va_list args;
    va_start(args, fmt);
    size_t left = sizeof logbuf - strlen(logbuf);
    int n = vsnprintf(logbuf + strlen(logbuf), left, fmt, args);
    va_end(args);
    assert(n > 0 && (size_t)n < left);
    return n;
}
static int fake_socket(int family, int type, int protocol) {
    if (family == AF_INET) {
        assert(type == (SOCK_DGRAM | SOCK_CLOEXEC) && !protocol);
        return IOCTL_FD;
    }
    assert(family == AF_NETLINK && type == (SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK));
    assert(protocol == NETLINK_GENERIC);
    return NETLINK_FD;
}
static int fake_close(int fd) { assert(fd == NETLINK_FD || fd == IOCTL_FD); return 0; }
static int fake_bind(int fd, const struct sockaddr_nl *addr, socklen_t n) {
    assert(fd == NETLINK_FD && addr->nl_family == AF_NETLINK && n == sizeof *addr);
    return 0;
}
static int join_group(int fd, int level, int opt, const uint32_t *id, socklen_t n) {
    assert(fd == NETLINK_FD && level == SOL_NETLINK && opt == NETLINK_ADD_MEMBERSHIP);
    assert(*id == GROUP && n == sizeof *id);
    return 0;
}
static int fake_ioctl(int fd, unsigned long op, struct ifreq *req) {
    assert(fd == IOCTL_FD && !strcmp(req->ifr_name, "wlan0"));
    if (op == SIOCGIFFLAGS)
        req->ifr_flags = already_up ? IFF_UP : 0;
    else {
        assert(op == SIOCSIFFLAGS && req->ifr_flags == IFF_UP && !opened);
        ++opened;
    }
    return 0;
}
static unsigned iface_index(const char *name) { assert(!strcmp(name, "wlan0")); return IFACE; }
static int attr_is(const char *name, const char *value) {
    assert(!strcmp(name, "/sys/class/net/wlan0/carrier") && !strcmp(value, "0"));
    return !carrier;
}

static ssize_t send_request(int fd, const void *data, size_t n, int flags,
                            const struct sockaddr_nl *to, socklen_t len) {
    const struct nlmsghdr *h = data;
    assert(fd == NETLINK_FD && !flags && to->nl_family == AF_NETLINK && !to->nl_pid && len == sizeof *to);
    const struct genlmsghdr *g = NLMSG_DATA(h);
    const struct nlattr *a = (const void *)(g + 1);
    assert(n == h->nlmsg_len && n == NLMSG_LENGTH(GENL_HDRLEN + a->nla_len));
    assert(h->nlmsg_seq == (unsigned)++sends && sends <= 3);
    if (sends == 1) {
        assert(h->nlmsg_type == GENL_ID_CTRL && g->cmd == CTRL_CMD_GETFAMILY);
        assert(a->nla_type == CTRL_ATTR_FAMILY_NAME && !memcmp(a+1, "nl80211", sizeof "nl80211"));
    } else {
        assert(opened == 1 && !carrier && h->nlmsg_type == FAMILY);
        assert(g->cmd == (sends == 2 ? NL80211_CMD_TRIGGER_SCAN : NL80211_CMD_GET_SCAN));
        assert(h->nlmsg_flags == (NLM_F_REQUEST | (sends == 2 ? NLM_F_ACK : NLM_F_DUMP)));
        /* No extra attributes, including a wildcard SSID. */
        assert(a->nla_type == NL80211_ATTR_IFINDEX && a->nla_len == NLA_HDRLEN + sizeof(uint32_t));
        assert(!memcmp(a+1, &(uint32_t){IFACE}, sizeof(uint32_t)));
    }
    return n;
}

static ssize_t recv_reply(int fd, void *out, size_t n, int flags, struct sockaddr_nl *addr, socklen_t *len) {
    assert(fd == NETLINK_FD && flags == MSG_TRUNC && n >= used && *len == sizeof *addr);
    if (!used) {
        errno = EAGAIN;
        return -1;
    }
    addr->nl_family = AF_NETLINK;
    addr->nl_pid = user_source;
    memcpy(out, queue, used);
    size_t size = used;
    used = 0;
    return truncated ? n+1 : size;
}
#define socket fake_socket
#define bind fake_bind
#define setsockopt join_group
#define ioctl fake_ioctl
#define close fake_close
#define if_nametoindex iface_index
#define sendto send_request
#define recvfrom recv_reply
#define dprintf capture
#include "../wifi_scan.h"

static struct nlmsghdr *message(int type, int seq, int cmd) {
    struct nlmsghdr *h = (void *)((char *)queue + used);
    h->nlmsg_type = type;
    h->nlmsg_seq = seq;
    h->nlmsg_len = NLMSG_LENGTH(GENL_HDRLEN);
    *(struct genlmsghdr *)NLMSG_DATA(h) = (struct genlmsghdr){.cmd = cmd};
    used += h->nlmsg_len;
    return h;
}
static struct nlattr *attribute(struct nlmsghdr *h, int type, const void *value, size_t n) {
    struct nlattr *a = (void *)((char *)queue + used);
    a->nla_type = type;
    a->nla_len = NLA_HDRLEN + n;
    used += NLA_ALIGN(a->nla_len);
    assert(used <= sizeof queue);
    h->nlmsg_len += NLA_ALIGN(a->nla_len);
    if (n)
        memcpy(a+1, value, n);
    return a;
}
static void start(void) {
    memset(&scan, 0, sizeof scan);
    scan.fd = -1;
    memset(queue, 0, sizeof queue);
    used = sends = opened = carrier = user_source = truncated = already_up = 0;
    scan_link_open = revoked = 0;
    scan_window = 1;
    logbuf[0] = 0;
    state.link = SEARCHING;
    radio_state.stop_by = 120000;
    passive_scan_tick(0);
    assert(sends == 1 && !opened);
    struct nlmsghdr *h = message(GENL_ID_CTRL, FIND_FAMILY, CTRL_CMD_NEWFAMILY);
    attribute(h, CTRL_ATTR_FAMILY_NAME, "nl80211", sizeof "nl80211");
    attribute(h, CTRL_ATTR_FAMILY_ID, &(uint16_t){FAMILY}, 2);
    struct nlattr *groups = attribute(h, CTRL_ATTR_MCAST_GROUPS, NULL, 0);
    struct nlattr *item = attribute(h, 1, NULL, 0);
    attribute(h, CTRL_ATTR_MCAST_GRP_ID, &(uint32_t){GROUP}, 4);
    attribute(h, CTRL_ATTR_MCAST_GRP_NAME, "scan", sizeof "scan");
    item->nla_len = (char *)queue + used - (char *)item;
    groups->nla_len = NLA_HDRLEN + item->nla_len;
}
static void trigger(void) {
    start();
    passive_scan_tick(100);
    assert(!opened && sends == 1 && strstr(logbuf, "WIFI scan=opening\n"));
    passive_scan_tick(150);
    assert(opened && sends == 1);
    passive_scan_tick(200);
    assert(sends == 2 && scan.step == WAIT_SCAN);
}
static void result(int seq, int cmd, uint32_t index) {
    struct nlmsghdr *h = message(FAMILY, seq, cmd);
    attribute(h, NL80211_ATTR_IFINDEX, &index, sizeof index);
    if (seq)
        attribute(h, NL80211_ATTR_BSS, "discard", sizeof "discard");
}
static void count(void) {
    trigger();
    result(0, NL80211_CMD_TRIGGER_SCAN, IFACE);
    message(NLMSG_ERROR, WAIT_SCAN, 0);
    passive_scan_tick(300);
    assert(sends == 2 && scan.ack && !scan.done);
    result(0, NL80211_CMD_NEW_SCAN_RESULTS, IFACE);
    passive_scan_tick(400);
    assert(sends == 3 && scan.step == COUNT_BSS);
}
static void fail(long when) {
    int requests = sends;
    passive_scan_tick(when);
    assert(state.link == RADIO_ERROR && scan.fd == -1 && scan.step == SCAN_STOPPED);
    passive_scan_tick(when + 50000);
    assert(sends == requests && strstr(logbuf, "WIFI failed="));
}

int main(void) {
    count();
    result(COUNT_BSS, NL80211_CMD_NEW_SCAN_RESULTS, IFACE);
    result(COUNT_BSS, NL80211_CMD_NEW_SCAN_RESULTS, IFACE);
    message(NLMSG_DONE, COUNT_BSS, 0);
    for (long now = 500; now <= 60500; now += 100)
        passive_scan_tick(now);
    assert(scan.fd == -1 && state.link == SCAN_COMPLETE && sends == 3 && state.scan_bss == 2);
    assert(!strstr(logbuf, "discard") && strstr(logbuf, "WIFI scan=complete bss=2\n"));
    assert(strstr(logbuf, "WIFI monitor carrier=0 ms=60000\n"));
    puts(logbuf);
    carrier = 1;
    fail(60600);
    start(); already_up = 1; passive_scan_tick(100); fail(150);
    start(); scan_window = 0; fail(100); assert(!opened);
    start(); passive_scan_tick(100); revoked = 1; fail(150); assert(!opened);
    start(); passive_scan_tick(100); radio_state.stop_by = 91000; fail(150); assert(!opened);
    start(); passive_scan_tick(100); passive_scan_tick(150); revoked = 1; fail(200);
    start(); passive_scan_tick(100); passive_scan_tick(150); carrier = 1; fail(200);
    start(); passive_scan_tick(100); passive_scan_tick(150); radio_state.stop_by = 88000; fail(200);
    start(); message(GENL_ID_CTRL, FIND_FAMILY, CTRL_CMD_NEWFAMILY); fail(100); assert(!opened);
    start(); ((char *)queue)[NLMSG_HDRLEN+GENL_HDRLEN+NLA_HDRLEN] = 'x'; fail(100); assert(!opened);
    trigger(); assert(!send_scan_request(WAIT_SCAN) && !send_scan_request(COUNT_BSS));
    trigger(); revoked = 1; fail(300);
    start(); truncated = 1; fail(100);
    start(); user_source = 1; fail(100);
    start(); ((struct nlmsghdr *)queue)->nlmsg_len = 2; fail(100);
    trigger(); fail(24200);
    trigger(); message(NLMSG_ERROR, WAIT_SCAN, 1); fail(300);
    trigger(); result(0, NL80211_CMD_SCAN_ABORTED, IFACE); fail(300);
    trigger(); result(0, NL80211_CMD_NEW_SCAN_RESULTS, IFACE+1); fail(300);
    trigger(); result(0, NL80211_CMD_TRIGGER_SCAN, IFACE); result(0, NL80211_CMD_TRIGGER_SCAN, IFACE); fail(300);
    trigger(); result(0, NL80211_CMD_NEW_SCAN_RESULTS, IFACE); passive_scan_tick(300);
    assert(scan.done && !scan.ack && sends == 2);
    message(NLMSG_ERROR, WAIT_SCAN, 0); passive_scan_tick(400); assert(sends == 3);
    count(); message(NLMSG_DONE, COUNT_BSS, 0)->nlmsg_flags = NLM_F_DUMP_INTR; fail(500);
    count(); result(COUNT_BSS, NL80211_CMD_NEW_SCAN_RESULTS, IFACE+1); fail(500);
    count(); fail(4400);
    return 0;
}
