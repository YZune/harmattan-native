/* Coordinate real children so both shutdown orders are deterministic. */
#define _POSIX_C_SOURCE 200809L
#define WITH_RETAIL_UI 1
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static pid_t bridge, screen_service;
static char output[256];
static void say(const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    size_t n = strlen(output);
    assert(vsnprintf(output + n, sizeof output - n, fmt, args) > 0);
    va_end(args);
}

#include "../session_exit.h"

static int start(pid_t *child, int code) {
    int gate[2];
    assert(!pipe(gate));
    *child = fork();
    assert(*child >= 0);
    if (!*child) {
        char byte;
        close(gate[1]);
        _exit(read(gate[0], &byte, 1) == 1 ? code : 99);
    }
    close(gate[0]);
    return gate[1];
}

static void release(int fd, pid_t *child) {
    assert(write(fd, "x", 1) == 1);
    close(fd);
    for (int i = 0; *child > 0 && i < 1000; ++i) {
        poll_display_exit();
        nanosleep(&(struct timespec){0, 1000000}, NULL);
    }
    assert(*child == -1);
}

int main(void) {
    for (int code = 0; code <= 1; ++code) {
        int draw = start(&bridge, code * 11), peer = start(&screen_service, 0);
        output[0] = 0;
        poll_display_exit();
        assert(!output[0]);
        release(peer, &screen_service);
        assert(bridge > 0 && !strcmp(output, "EXIT screen-service=0\n"));
        release(draw, &bridge);
        poll_display_exit();
        assert(!strcmp(output, code ? "EXIT screen-service=0\nEXIT bridge=11\n" :
                                      "EXIT screen-service=0\nEXIT bridge=0\n"));
    }
    for (int code = 0; code <= 1; ++code) {
        output[0] = 0;
        int draw = start(&bridge, 0), peer = start(&screen_service, code * 5);
        release(draw, &bridge);
        release(peer, &screen_service);
        poll_display_exit();
        assert(!strcmp(output, code ? "EXIT bridge=0\nEXIT screen-service=5\n" :
                                      "EXIT bridge=0\nEXIT screen-service=0\n"));
    }
    return 0;
}
