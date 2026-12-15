/* Private board socket. The PR1.3 clients are ordinary session users. */
#ifndef FAJITA_CONTROLS_CLIENT_H
#define FAJITA_CONTROLS_CLIENT_H
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include "controls.h"

static int control(const struct request *req, struct controls *reply) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = CONTROL_PATH};
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    struct pollfd wait = {fd, POLLIN, 0};
    int ok = !connect(fd, (struct sockaddr *)&addr, sizeof addr) &&
             send(fd, req, sizeof *req, MSG_NOSIGNAL) == sizeof *req &&
             poll(&wait, 1, 100) == 1 &&
             recv(fd, reply, sizeof *reply, MSG_TRUNC) == sizeof *reply &&
             reply->version == CONTROL_VERSION;
    close(fd);
    return ok;
}
#endif
