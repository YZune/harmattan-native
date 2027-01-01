/* Keep the real nonblocking pipe, monitor loop and event parser. Simulate
 * the loader's wait status without running hardware or touching /run. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

static int port = -1, completed;
static pid_t hardware_service;

static pid_t loader_status(pid_t pid, int *status, int options) {
    assert(pid == 17 && options == WNOHANG);
    *status = 0;
    return completed ? pid : 0;
}

#define WITH_RETAIL_UI 1
#define PR13_LAYER_SECONDS 120
#define UI_SECONDS_TEXT "120"
#define RADIO_TEXT "0"
#define LIFETIME 150
#define say printf
#define module(path) 0
#define pipe2(fds, flags) (abort(), -1)
#define ms() 1
#define kill(pid, sig) abort()
#define waitpid loader_status
#ifndef TEST_QT_OK
#define TEST_QT_OK 1
#endif
#define check_qt() (puts("qt-check"), TEST_QT_OK)
#define start_buses() (puts("bus-start"), 1)
#define open(path, flags, mode) dup(1)
#define fork() (puts("hardware-start"), 23)
#define access(path, mode) (-1)
#define launch(path, ...) 0
#define child_status(pid, label) ((void)(pid))
#include "../extension.h"

static void queue(const char *s) {
    assert(write(events[1], s, strlen(s)) == (ssize_t)strlen(s));
}

int main(void) {
    assert(!pipe(events) && !fcntl(events[0], F_SETFL, O_NONBLOCK));
    loader = 17;
    pack_deadline = 100;
    queue("PR13 request=1\nPR13 loader_");
    monitor_hardware();
    assert(loader == 17 && !hardware_service);

    /* The last mount records span more than one read. A child cannot
     * insert its own successful bus receipt into the status stream. */
    queue("kib=42\n");
    for (int i = 0; i < 75; ++i)
        queue("SESSION_BUS=PASS\n");
    queue("PR13 ext4=ro pages=300\nPR13 overlay=1 pages=300\n");
    completed = 1;
    monitor_hardware();
    assert(loader == -1 && hardware_service == (TEST_QT_OK ? 23 : 0));
    monitor_hardware();
    close(events[1]);
    close(events[0]);
    return 0;
}
