/* Unprivileged local timer for the 32-bit SDK iphb_internal.h protocol.
 * The only inputs are AF_UNIX wait requests and the two Linux clocks.
 * No RTC, watchdog, hardware power control or system-wide signals. */
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include "heartbeat.h"

enum { CLIENTS = 16 };
struct request {
    uint32_t command;
    uint16_t low, high;
    int32_t pid;
    uint8_t reserved[56];
};
_Static_assert(sizeof(struct request) == 68, "PR1.3 libiphb request");
struct timer {
    struct wait_window wait;
    struct request request;
    size_t bytes;
    pid_t pid;
};
static struct timer timers[CLIENTS + 1];
static struct pollfd clients[CLIENTS + 1];

static int64_t millis(int which) {
    struct timespec t;
    if (clock_gettime(which, &t))
        _exit(5);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void drop(int i) {
    close(clients[i].fd);
    clients[i].fd = -1;
    memset(&timers[i], 0, sizeof timers[i]);
}

static int respond(int i, const void *value, size_t n) {
    return send(clients[i].fd, value, n, MSG_NOSIGNAL) == (ssize_t)n;
}

static int read_request(int i) {
    struct timer *t = &timers[i];
    struct request *r = &t->request;
    ssize_t n = recv(clients[i].fd, (char *)r + t->bytes, sizeof *r - t->bytes, 0);
    if (n < 0 && (errno == EINTR || errno == EAGAIN))
        return 1;
    if (n <= 0)
        return 0;
    t->bytes += n;
    if (t->bytes != sizeof *r)
        return 1;
    t->bytes = 0;
    int64_t now = millis(CLOCK_MONOTONIC);
    if (r->command == 1) {
        uint32_t stats[3] = {0};
        int64_t next = 0;
        for (int j = 1; j <= CLIENTS; ++j) {
            stats[0] += clients[j].fd >= 0;
            int64_t due = timers[j].wait.deadline;
            if (due) {
                stats[1]++;
                if (!next || due < next)
                    next = due;
            }
        }
        stats[2] = next > now ? (next - now + 999) / 1000 : 0;
        return respond(i, stats, sizeof stats);
    }
    if (r->command != 0 || !schedule(&t->wait, r->low, r->high, now, millis(CLOCK_REALTIME)))
        return 0;
    if (r->high)
        printf("WAIT pid=%d earliest=%u latest=%u\n", t->pid, r->low, r->high);
    return 1;
}

static void new_client(void) {
    int fd = accept4(clients[0].fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (fd < 0)
        return;
    struct ucred cred;
    socklen_t size = sizeof cred;
    if (!getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &size) && cred.uid == getuid()) {
        for (int i = 1; i <= CLIENTS; ++i) {
            if (clients[i].fd >= 0)
                continue;
            timers[i].pid = cred.pid;
            clients[i] = (struct pollfd){fd, POLLIN, 0};
            return;
        }
    }
    close(fd);
}

int main(void) {
    if (getuid() != 1000 || getgid() != 1000)
        return 1;
    setvbuf(stdout, NULL, _IONBF, 0);
    umask(0077);
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/dev/shm/iphb"};
    int sock = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (sock < 0 || bind(sock, (struct sockaddr *)&addr, sizeof addr) || listen(sock, CLIENTS))
        return 2;
    clients[0] = (struct pollfd){sock, POLLIN, 0};
    for (int i = 1; i <= CLIENTS; ++i)
        clients[i].fd = -1;
    printf("TIMER ready uid=%d\n", (int)getuid());
    for (;;) {
        int64_t now = millis(CLOCK_MONOTONIC);
        int due = 0;
        for (int i = 1; i <= CLIENTS; ++i)
            due |= ready_to_wake(&timers[i].wait, now, 0);
        int timeout = 1000;
        for (int i = 1; i <= CLIENTS; ++i) {
            struct wait_window *w = &timers[i].wait;
            if (ready_to_wake(w, now, due)) {
                int32_t seconds = (now - w->start) / 1000;
                if (respond(i, &seconds, sizeof seconds))
                    printf("WAKE pid=%d elapsed_ms=%lld\n", timers[i].pid,
                           (long long)(now - w->start));
                else
                    drop(i);
                w->deadline = 0;
            }
            if (w->deadline && w->deadline - now < timeout)
                timeout = w->deadline - now;
        }
        if (poll(clients, CLIENTS + 1, timeout) < 0) {
            if (errno == EINTR)
                continue;
            return 3;
        }
        for (int i = 1; i <= CLIENTS; ++i) {
            int events = clients[i].revents;
            if ((events & (POLLHUP | POLLERR | POLLNVAL)) ||
                ((events & POLLIN) && !read_request(i)))
                drop(i);
        }
        if (clients[0].revents & POLLIN)
            new_client();
    }
}
