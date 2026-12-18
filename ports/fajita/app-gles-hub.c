/* ARM64 broker for unprivileged ARM32 GLES applications. Each accepted
 * client receives its own sealed shared channel and an independent M
 * booster worker with the Adreno render node. No host pointer or XID
 * crosses the broker protocol. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>
#include "gles_wire.h"

#define SOCKET_PATH "/tmp/fajita-app-gles.sock"
#define WORKER "/bin/gles-worker"
#define WORKERS 64

struct worker {
    pid_t pid, app;
};
static struct worker workers[WORKERS];
static unsigned worker_count;
static volatile sig_atomic_t child_signal;

static void child_handler(int signal) {
    (void)signal;
    child_signal = 1;
}

static void reap_children(void) {
    if (!child_signal)
        return;
    child_signal = 0;
    for (;;) {
        int status = 0;
        pid_t pid = waitpid(-1, &status, WNOHANG);
        if (pid <= 0)
            return;
        pid_t app = 0;
        for (unsigned i = 0; i < worker_count; ++i) {
            if (workers[i].pid == pid) {
                app = workers[i].app;
                workers[i] = workers[--worker_count];
                break;
            }
        }
        int code = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        fprintf(stderr, "APPGLES exit worker=%d app=%d status=%d\n", (int)pid, (int)app, code);
    }
}

static int pass_fd(int sock, int fd) {
    char byte = 1;
    struct iovec iov = { .iov_base = &byte, .iov_len = 1 };
    char control[CMSG_SPACE(sizeof(int))];
    memset(control, 0, sizeof control);
    struct msghdr msg = {0};
    msg.msg_iov = &iov;
    msg.msg_iovlen = 1;
    msg.msg_control = control;
    msg.msg_controllen = sizeof control;
    struct cmsghdr *head = CMSG_FIRSTHDR(&msg);
    head->cmsg_level = SOL_SOCKET;
    head->cmsg_type = SCM_RIGHTS;
    head->cmsg_len = CMSG_LEN(sizeof(int));
    memcpy(CMSG_DATA(head), &fd, sizeof fd);
    return sendmsg(sock, &msg, MSG_NOSIGNAL) == 1;
}

static void serve(int client, int render) {
    struct ucred peer;
    socklen_t peer_size = sizeof peer;
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &peer_size) ||
        peer_size != sizeof peer || peer.uid != getuid() || peer.pid < 2) {
        fprintf(stderr, "APPGLES reject peer errno=%d\n", errno);
        return;
    }
    if (worker_count >= WORKERS) {
        fprintf(stderr, "APPGLES reject busy=%u\n", worker_count);
        return;
    }
    int ram = memfd_create("fajita-app-gles", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (ram < 0 || ftruncate(ram, sizeof(struct gl_channel)) ||
        fcntl(ram, F_ADD_SEALS, F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) ||
        !pass_fd(client, ram)) {
        fprintf(stderr, "APPGLES reject channel errno=%d\n", errno);
        if (ram >= 0)
            close(ram);
        return;
    }
    pid_t pid = fork();
    if (pid == 0) {
        if (dup2(client, 0) < 0 || fcntl(0, F_SETFD, 0))
            _exit(125);
        if (client != 0)
            close(client);
        int channel = fcntl(ram, F_DUPFD, 3);
        char value[16], app[16];
        if (channel < 0 || snprintf(value, sizeof value, "%d", channel) <= 0 ||
            snprintf(app, sizeof app, "%d", (int)peer.pid) <= 0 ||
            setenv("FAJITA_GLES_RAM", value, 1) || setenv("FAJITA_APP_PID", app, 1) ||
            setenv("GBM_BACKENDS_PATH", "/xl/lib", 1) ||
            setenv("GBM_BACKEND", "dri", 1) ||
            fcntl(render, F_SETFD, 0))
            _exit(125);
        execl(WORKER, WORKER, NULL);
        _exit(127);
    }
    close(ram);
    if (pid < 0) {
        fprintf(stderr, "APPGLES reject fork errno=%d\n", errno);
        return;
    }
    workers[worker_count++] = (struct worker){pid, peer.pid};
    fprintf(stderr, "APPGLES worker=%d app=%d\n", (int)pid, (int)peer.pid);
}

int main(void) {
    const char *render_env = getenv("FAJITA_RENDER_FD");
    int render = render_env ? atoi(render_env) : -1;
    if (render < 3 || fcntl(render, F_SETFD, 0) < 0) {
        fprintf(stderr, "APPGLES render fd missing errno=%d\n", errno);
        return 2;
    }
    struct sigaction action = {0};
    action.sa_handler = child_handler;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGCHLD, &action, NULL))
        return 2;
    unlink(SOCKET_PATH);
    int listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    if (listener < 0 || strlen(SOCKET_PATH) >= sizeof addr.sun_path)
        return 3;
    strcpy(addr.sun_path, SOCKET_PATH);
    if (bind(listener, (struct sockaddr *)&addr, sizeof addr) || chmod(SOCKET_PATH, 0600) ||
        listen(listener, 16)) {
        fprintf(stderr, "APPGLES listen errno=%d\n", errno);
        return 4;
    }
    fprintf(stderr, "APPGLES hub=1\n");
    for (;;) {
        reap_children();
        int client = accept4(listener, NULL, NULL, SOCK_CLOEXEC);
        if (client < 0) {
            if (errno == EINTR) {
                reap_children();
                continue;
            }
            return 5;
        }
        serve(client, render);
        close(client);
        reap_children();
    }
}
