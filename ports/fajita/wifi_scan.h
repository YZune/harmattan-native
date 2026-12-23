/* One passive survey on an unassociated, newly created wlan0. Never
 * supply a scan SSID (even an empty one), an IE, a credential or an IP.
 * Keep the hardware loop free to monitor MSS and QRTR during the scan. */
#ifndef FAJITA_WIFI_SCAN_H
#define FAJITA_WIFI_SCAN_H
#include <linux/genetlink.h>
#include <linux/nl80211.h>

enum scan_step { SCAN_IDLE, FIND_FAMILY, WAIT_SCAN, COUNT_BSS, WATCH_LINK, SCAN_STOPPED };
static struct {
    enum scan_step step;
    int fd, ack, done, announced;
    uint16_t family;
    uint32_t index, count;
    long deadline, since;
} scan = {.fd = -1};

static void close_scan(void) {
    if (scan.fd >= 0)
        close(scan.fd);
    scan.fd = -1;
}

/* Each outgoing message has exactly one attribute. The two nl80211
 * commands only take an interface index. */
static int send_scan_request(enum scan_step step) {
    if (step != FIND_FAMILY && step != WAIT_SCAN && step != COUNT_BSS)
        return 0;
    if ((step == FIND_FAMILY && scan.step != SCAN_IDLE) ||
        (step == WAIT_SCAN && (scan.step != FIND_FAMILY || !scan_link_open)) ||
        (step == COUNT_BSS && (scan.step != WAIT_SCAN || !scan.ack || !scan.done)) ||
        host_token() != 1)
        return 0;
    struct {
        struct nlmsghdr h;
        struct genlmsghdr g;
        struct nlattr a;
        char value[sizeof "nl80211"];
    } req = {0};
    req.h.nlmsg_flags = NLM_F_REQUEST;
    req.h.nlmsg_seq = step;
    req.g.version = 1;
    if (step == FIND_FAMILY) {
        req.h.nlmsg_type = GENL_ID_CTRL;
        req.g.cmd = CTRL_CMD_GETFAMILY;
        req.a.nla_type = CTRL_ATTR_FAMILY_NAME;
        req.a.nla_len = NLA_HDRLEN + sizeof "nl80211";
        memcpy(req.value, "nl80211", sizeof "nl80211");
    } else {
        req.h.nlmsg_type = scan.family;
        req.g.cmd = step == WAIT_SCAN ? NL80211_CMD_TRIGGER_SCAN : NL80211_CMD_GET_SCAN;
        req.h.nlmsg_flags |= step == WAIT_SCAN ? NLM_F_ACK : NLM_F_DUMP;
        req.a.nla_type = NL80211_ATTR_IFINDEX;
        req.a.nla_len = NLA_HDRLEN + sizeof scan.index;
        memcpy(req.value, &scan.index, sizeof scan.index);
    }
    req.h.nlmsg_len = NLMSG_HDRLEN + GENL_HDRLEN + req.a.nla_len;
    struct sockaddr_nl kernel = {.nl_family = AF_NETLINK};
    scan.step = step;
    scan.done = 0;
    return sendto(scan.fd, &req, req.h.nlmsg_len, 0, (void *)&kernel, sizeof kernel) == req.h.nlmsg_len;
}

struct attrs {
    const unsigned char *p;
    unsigned left;
};

static int next_attr(struct attrs *a, struct attrs *value) {
    if (!a->left)
        return 0;
    const struct nlattr *h = (const void *)a->p;
    if (a->left < NLA_HDRLEN || h->nla_len < NLA_HDRLEN || (unsigned)NLA_ALIGN(h->nla_len) > a->left ||
        !(h->nla_type & NLA_TYPE_MASK))
        return -1;
    *value = (struct attrs){a->p + NLA_HDRLEN, h->nla_len - NLA_HDRLEN};
    a->p += NLA_ALIGN(h->nla_len);
    a->left -= NLA_ALIGN(h->nla_len);
    return h->nla_type & NLA_TYPE_MASK;
}

static int scan_group(struct attrs groups, uint32_t *id) {
    struct attrs group, v;
    int type;
    while ((type = next_attr(&groups, &group)) > 0) {
        int name = 0;
        uint32_t number = 0;
        while ((type = next_attr(&group, &v)) > 0) {
            if (type == CTRL_ATTR_MCAST_GRP_NAME)
                name = v.left == sizeof "scan" && !memcmp(v.p, "scan", sizeof "scan");
            if (type == CTRL_ATTR_MCAST_GRP_ID && v.left == sizeof number)
                memcpy(&number, v.p, sizeof number);
        }
        if (type < 0)
            return 0;
        if (name && (*id || !number))
            return 0;
        if (name)
            *id = number;
    }
    return !type && *id;
}

static int scan_family(struct attrs a) {
    struct attrs v;
    int type, named = 0;
    uint32_t id = 0;
    while ((type = next_attr(&a, &v)) > 0) {
        if (type == CTRL_ATTR_FAMILY_NAME) {
            if (named || v.left != sizeof "nl80211" || memcmp(v.p, "nl80211", sizeof "nl80211"))
                return 0;
            named = 1;
        }
        if (type == CTRL_ATTR_FAMILY_ID) {
            if (scan.family || v.left != sizeof scan.family)
                return 0;
            memcpy(&scan.family, v.p, sizeof scan.family);
        }
        if (type == CTRL_ATTR_MCAST_GROUPS && !scan_group(v, &id))
            return 0;
    }
    if (type || !named || scan.family <= GENL_ID_CTRL || !id || if_nametoindex("wlan0") != scan.index ||
        setsockopt(scan.fd, SOL_NETLINK, NETLINK_ADD_MEMBERSHIP, &id, sizeof id))
        return 0;
    return 1;
}

/* Leave the interface down until the whole family response has passed
 * validation. Do not turn a malformed second message into an RF start. */
static int open_scan_link(void) {
    if (scan_link_open || !scan_window || if_nametoindex("wlan0") != scan.index)
        return 0;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    struct ifreq iface = {.ifr_name = "wlan0"};
    int ok = !ioctl(fd, SIOCGIFFLAGS, &iface) && !(iface.ifr_flags & (IFF_UP | IFF_RUNNING));
    iface.ifr_flags |= IFF_UP;
    ok = ok && host_token() == 1 && !ioctl(fd, SIOCSIFFLAGS, &iface);
    close(fd);
    scan_link_open = ok;
    return ok;
}

/* A successful ACK is not scan completion. Require the independent
 * multicast result on this interface before requesting the BSS dump. */
static int scan_message(const struct nlmsghdr *h) {
    if ((h->nlmsg_flags & NLM_F_DUMP_INTR) ||
        (h->nlmsg_seq && h->nlmsg_seq != (unsigned)scan.step))
        return 0;
    if (h->nlmsg_type == NLMSG_ERROR || h->nlmsg_type == NLMSG_DONE) {
        int error;
        if (h->nlmsg_len < NLMSG_LENGTH(sizeof error) || !h->nlmsg_seq)
            return 0;
        memcpy(&error, NLMSG_DATA(h), sizeof error);
        if (error)
            return 0;
        if (h->nlmsg_type == NLMSG_ERROR && scan.step == WAIT_SCAN && !scan.ack) {
            scan.ack = 1;
            dprintf(1, "WIFI scan=ack\n");
        } else if (h->nlmsg_type == NLMSG_DONE && scan.step == COUNT_BSS && !scan.done)
            scan.done = 1;
        else
            return 0;
        return 1;
    }
    if (h->nlmsg_len < NLMSG_LENGTH(GENL_HDRLEN))
        return 0;
    const struct genlmsghdr *g = NLMSG_DATA(h);
    struct attrs a = {(const unsigned char *)g + GENL_HDRLEN, h->nlmsg_len - NLMSG_LENGTH(GENL_HDRLEN)}, v;
    if (scan.step == FIND_FAMILY)
        return h->nlmsg_type == GENL_ID_CTRL && h->nlmsg_seq == FIND_FAMILY &&
               g->cmd == CTRL_CMD_NEWFAMILY && !scan.family && scan_family(a);
    if (h->nlmsg_type != scan.family)
        return 0;
    uint32_t index = 0;
    int type, bss = 0;
    while ((type = next_attr(&a, &v)) > 0) {
        if (type == NL80211_ATTR_IFINDEX) {
            if (index || v.left != sizeof index)
                return 0;
            memcpy(&index, v.p, sizeof index);
        }
        if (type == NL80211_ATTR_BSS && v.left)
            ++bss; /* Skip the entire nested record, including BSSID and IEs. */
    }
    if (type || index != scan.index)
        return 0;
    if (!h->nlmsg_seq && scan.step == WAIT_SCAN && !scan.done) {
        if (g->cmd == NL80211_CMD_TRIGGER_SCAN && !scan.announced) {
            scan.announced = 1;
            return 1;
        }
        if (g->cmd == NL80211_CMD_NEW_SCAN_RESULTS) {
            scan.done = 1;
            dprintf(1, "WIFI scan=results\n");
            return 1;
        }
    }
    if (scan.step != COUNT_BSS || h->nlmsg_seq != COUNT_BSS || scan.done || bss != 1 ||
        g->cmd != NL80211_CMD_NEW_SCAN_RESULTS || scan.count >= 65535)
        return 0;
    ++scan.count;
    return 1;
}

static int read_scan(void) {
    for (int i = 0; i < 8; ++i) {
        uint32_t buf[16384];
        struct sockaddr_nl src = {0};
        socklen_t len = sizeof src;
        ssize_t n = recvfrom(scan.fd, buf, sizeof buf, MSG_TRUNC, (void *)&src, &len);
        if (n < 0)
            return errno == EAGAIN;
        if (!n || n > (ssize_t)sizeof buf || len != sizeof src || src.nl_family != AF_NETLINK || src.nl_pid)
            return 0;
        struct nlmsghdr *h = (void *)buf;
        while (NLMSG_OK(h, n)) {
            if (!scan_message(h))
                return 0;
            h = NLMSG_NEXT(h, n);
        }
        if (n)
            return 0;
    }
    return 1;
}

static int scan_link_down(void) {
    return scan.index == if_nametoindex("wlan0") && attr_is("/sys/class/net/wlan0/carrier", "0");
}

static int step_scan(long now) {
    if (!scan_window || host_token() != 1)
        return 0;
    if (scan.step == SCAN_IDLE) {
        struct sockaddr_nl local = {.nl_family = AF_NETLINK};
        scan.index = if_nametoindex("wlan0");
        scan.fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_GENERIC);
        scan.deadline = now + 3000;
        return scan.index && scan.fd >= 0 && radio_state.stop_by - now >= 96000 &&
               !bind(scan.fd, (void *)&local, sizeof local) && send_scan_request(FIND_FAMILY);
    }
    if (scan_link_open && !scan_link_down())
        return 0;
    if (scan.step != WATCH_LINK && now >= scan.deadline)
        return 0;
    if (scan.step == FIND_FAMILY && scan.family) {
        if (!scan_link_open) {
            if (radio_state.stop_by - now < 93000 || !open_scan_link())
                return 0;
            scan.deadline = now + 8000;
            return 1;
        }
        /* Opening wlan0 may sleep. Start the scan on the next hardware
         * tick, after rechecking the modem, service list and time budget. */
        if (radio_state.stop_by - now < 89000)
            return 0;
        dprintf(1, "WIFI scan=up carrier=0\n");
        if (!send_scan_request(WAIT_SCAN))
            return 0;
        dprintf(1, "WIFI scan=passive api=nl80211\n");
        scan.deadline = now + 24000;
        return 1;
    }
    if (scan.step != WATCH_LINK && !read_scan())
        return 0;
    if (scan.step == FIND_FAMILY && scan.family)
        dprintf(1, "WIFI scan=opening\n");
    if (scan.step == WAIT_SCAN && scan.ack && scan.done) {
        scan.deadline = now + 4000;
        return send_scan_request(COUNT_BSS);
    } else if (scan.step == COUNT_BSS && scan.done) {
        close_scan();
        scan.step = WATCH_LINK;
        scan.since = scan.deadline = now;
        dprintf(1, "WIFI scan=complete bss=%u\n", scan.count);
        state.scan_bss = scan.count;
        state.link = SCAN_COMPLETE;
    }
    if (scan.step == WATCH_LINK && now >= scan.deadline) {
        dprintf(1, "WIFI monitor carrier=0 ms=%ld\n", now - scan.since);
        scan.deadline = now + 10000;
    }
    return 1;
}

static void passive_scan_tick(long now) {
    if (scan.step != SCAN_STOPPED && !step_scan(now)) {
        dprintf(1, "WIFI failed=%d\n", scan.step);
        close_scan();
        scan.step = SCAN_STOPPED;
        state.link = RADIO_ERROR;
    }
}
#endif
