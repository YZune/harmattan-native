/* PR1.3's device supervisor sends one '*' every 12 seconds. The stock
 * heartbeat module acknowledges it on stdout and wakes the DSME modules.
 * Keep this a private socket. The port has no Nokia hardware watchdog. */
#ifndef FAJITA_MODE_HEARTBEAT_H
#define FAJITA_MODE_HEARTBEAT_H
#include <errno.h>
#include <sys/socket.h>

enum { PULSE_MS = 12000 };
struct pulse_source {
    long last;
    unsigned sent, replies;
};

static int pulse_step(struct pulse_source *p, int fd, long now, int final) {
    char ack[2];
    ssize_t n = recv(fd, ack, sizeof ack, MSG_DONTWAIT);
    if (n >= 0) {
        if (n != 1 || ack[0] != '*' || p->replies == p->sent)
            return 0;
        ++p->replies;
    } else if (errno != EAGAIN && errno != EINTR)
        return 0;
    if (now < p->last)
        return 0;
    if (now - p->last < PULSE_MS)
        return 1;
    if (p->replies != p->sent)
        return 0;
    if (final)
        return 1;
    if (send(fd, "*", 1, MSG_DONTWAIT | MSG_NOSIGNAL) != 1)
        return 0;
    ++p->sent;
    p->last = now;
    return 1;
}
#endif
