// SPDX-License-Identifier: GPL-2.0-or-later
/* The writer only signals a wait under output.mutex. The display thread
 * polls the input without reading it. Only physical() may consume evdev. */
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

struct wait_pipe { int reader, writer; };
struct input_wait { uint32_t opaque[7]; };
struct wait_totals { uint32_t polls, notifications, interrupted, failed; };
_Static_assert(sizeof(struct input_wait) == 28 && _Alignof(struct input_wait) == 4 &&
               sizeof(struct wait_pipe) == 8 && sizeof(struct wait_totals) == 16, "Rust input wait layout");
int input_wait_arm(struct input_wait *, const struct scanout_queue *, struct wait_pipe (*)(void));
void input_wait_notify(struct input_wait *, bool (*)(int));
bool input_wait_finish(struct input_wait *, bool, bool, bool (*)(int));
struct wait_totals input_wait_close(struct input_wait *, int (*)(int));
int input_wait_timeout(long);

static struct input_wait contact_wait;

static struct wait_pipe make_wait_pipe(void) {
    int p[2];
    if (pipe2(p, O_NONBLOCK | O_CLOEXEC))
        return (struct wait_pipe){-1, -1};
    return (struct wait_pipe){p[0], p[1]};
}

static bool notify_slot(int fd) {
    return write(fd, "x", 1) == 1;
}

static bool receive_slot(int fd) {
    char byte;
    return read(fd, &byte, 1) == 1;
}

static bool input_before_slot(int input) {
    pthread_mutex_lock(&output.mutex);
    int reader = input_wait_arm(&contact_wait, &output.queue, make_wait_pipe);
    pthread_mutex_unlock(&output.mutex);
    if (reader < 0)
        return false;
    long start = frame_us(), deadline = -1;
#ifdef DESKTOP_CHECK
    deadline = keyboard_wait_us(start);
#endif
    struct pollfd fds[] = {{input, POLLIN, 0}, {reader, POLLIN, 0}};
    int rc = poll(fds, 2, input_wait_timeout(deadline));
    bool failed = rc < 0 ? errno != EINTR : (fds[1].revents & (POLLERR | POLLHUP | POLLNVAL)) != 0;
    pthread_mutex_lock(&output.mutex);
    bool pending = input_wait_finish(&contact_wait, rc > 0 && fds[0].revents, failed, receive_slot);
    pthread_mutex_unlock(&output.mutex);
    totals.block_us += frame_us() - start;
    return pending;
}
