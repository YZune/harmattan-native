/* Read only QRTR control notifications from the local kernel. */
#ifndef FAJITA_QRTR_WATCH_H
#define FAJITA_QRTR_WATCH_H
#include <endian.h>
#include <linux/qrtr.h>
#include "radio.h"

static int qrtr_fd = -1;
static uint32_t local_node;
static struct radio_services services;

/* Subscribe only to the six endpoints we need. Avoid a burst of unrelated
 * traffic while the synchronous MSS start holds up the service loop. */
static int watch_services(void) {
    qrtr_fd = socket(AF_QIPCRTR, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    struct sockaddr_qrtr ns;
    socklen_t size = sizeof ns;
    if (qrtr_fd < 0 || getsockname(qrtr_fd, (struct sockaddr *)&ns, &size) ||
        size != sizeof ns || ns.sq_family != AF_QIPCRTR || ns.sq_node == QRTR_NODE_BCAST)
        return 0;
    local_node = ns.sq_node;
    ns.sq_port = QRTR_PORT_CTRL;
    for (unsigned i = 0; i < RADIO_LOOKUPS; ++i) {
        struct qrtr_ctrl_pkt lookup = {.cmd = htole32(QRTR_TYPE_NEW_LOOKUP)};
        lookup.server.service = htole32(radio_lookups[i].service);
        lookup.server.instance = htole32(radio_lookups[i].instance);
        if (sendto(qrtr_fd, &lookup, sizeof lookup, 0, (struct sockaddr *)&ns, size) != sizeof lookup)
            return 0;
    }
    return 1;
}

static int read_services(void) {
    /* Never advance while a removal could still be queued. Bound the work
     * even if the name service is unexpectedly busy. */
    for (unsigned i = 0; i < 256; ++i) {
        struct sockaddr_qrtr from;
        struct qrtr_ctrl_pkt p;
        struct iovec buf = {&p, sizeof p};
        struct msghdr msg = {.msg_name = &from, .msg_namelen = sizeof from,
                             .msg_iov = &buf, .msg_iovlen = 1};
        ssize_t n = recvmsg(qrtr_fd, &msg, MSG_DONTWAIT);
        if (n < 0)
            return errno == EAGAIN;
        if (n != sizeof p || (msg.msg_flags & MSG_TRUNC) || msg.msg_namelen != sizeof from ||
            from.sq_family != AF_QIPCRTR || from.sq_node != local_node || from.sq_port != QRTR_PORT_CTRL)
            return 0;
        uint32_t cmd = le32toh(p.cmd);
        if ((cmd != QRTR_TYPE_NEW_SERVER && cmd != QRTR_TYPE_DEL_SERVER) ||
            le32toh(p.server.node) == QRTR_NODE_BCAST || le32toh(p.server.port) == QRTR_PORT_CTRL ||
            !radio_notice(&services, cmd == QRTR_TYPE_NEW_SERVER, local_node,
                          le32toh(p.server.service), le32toh(p.server.instance),
                          le32toh(p.server.node), le32toh(p.server.port)))
            return 0;
    }
    return 0;
}
#endif
