/* Application log length must never control a stack write in PID 1. */
#define _POSIX_C_SOURCE 200809L
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#endif
#include <assert.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int lines, lengths[2];
static void say(const char *format, ...) {
    va_list args;
    va_start(args, format);
    if (!lines)
        (void)va_arg(args, const char *);
    const char *text = va_arg(args, const char *);
    va_end(args);
    assert(lines < 2 && strspn(text, "z") == strlen(text));
    lengths[lines++] = (int)strlen(text);
}

#include "../diagnostic_log.h"

int main(void) {
    char name[] = "sample-XXXXXX";
    int fd = mkstemp(name);
    assert(fd >= 0);
    char buf[5000];
    memset(buf, 'z', sizeof buf);
    readlog(name, 99);
    assert(!lines);
    assert(write(fd, buf, 1660) == 1660);
    readlog(name, -2);
    readlog(name, 0);
    assert(!lines);
    readlog(name, 1700);
    assert(lines == 2 && lengths[0] == 1129 && lengths[1] == 1050);
    assert(write(fd, buf, sizeof buf) == sizeof buf);
    lines = 0;
    readlog(name, INT_MAX);
    assert(lines == 2 && lengths[0] == 1129 && lengths[1] == 1050);
    lines = 0;
    readlog(name, 550);
    assert(lines == 2 && lengths[0] == 550 && lengths[1] == 1050);
    assert(ftruncate(fd, 1129) == 0);
    lines = 0;
    readlog(name, 1130);
    assert(lines == 1 && lengths[0] == 1129);
    char path[64];
    snprintf(path, sizeof path, "%s.link", name);
    lines = 0;
    assert(symlink(name, path) == 0);
    readlog(path, INT_MAX);
    assert(!lines && unlink(path) == 0);
    assert(mkfifo(path, 0600) == 0);
    readlog(path, INT_MAX);
    assert(!lines && unlink(path) == 0);
    assert(close(fd) == 0 && unlink(name) == 0);
    return 0;
}
