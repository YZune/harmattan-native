/* Numeric, monotonic observations for the offline Upstart media replay.
 * The host joins these to the invoker, launcher and window receipts. */
#include <fcntl.h>
#include <time.h>

static void gallery_trace(const char *event, int pid, int peer, int code) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        return;
    int fd = open("/tmp/boost-check", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    if (fd >= 0) {
        char b[112];
        int n = snprintf(b, sizeof b, "GALLERY %s=%d peer=%d code=%d ms=%ld\n",
                         event, pid, peer, code, t.tv_sec*1000L + t.tv_nsec/1000000L);
        if (n > 0 && n < (int)sizeof b)
            write(fd, b, n);
        close(fd);
    }
}
