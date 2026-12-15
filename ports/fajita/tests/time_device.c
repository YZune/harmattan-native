/* Exercise only the clock adapter, with an in-process board stub. */
#define _GNU_SOURCE
#include <assert.h>
#include <sys/time.h>
#include <unistd.h>
#include "../controls.h"

static unsigned requests;
static uid_t session_user = 1000;
static int ok = 1;
static enum session_clock mode = CONFIRMED;

static int control(const struct request *req, struct controls *reply) {
    assert(req->version == CONTROL_VERSION && req->action == SET_CLOCK);
    assert(req->utc == 1797323000);
    ++requests;
    reply->clock_mode = mode;
    return ok;
}

#define FAJITA_CONTROLS_CLIENT_H
#define getuid() session_user
#define settimeofday test_set_time
#include "../time-device.c"

int main(void) {
    struct timeval time = {.tv_sec = 1797323000, .tv_usec = 999999};
    assert(test_set_time(&time, NULL) == 0 && requests == 1);
    mode = NEEDS_TIME;
    assert(test_set_time(&time, NULL) == -1 && errno == EPERM);
    mode = CONFIRMED;
    ok = 0;
    assert(test_set_time(&time, NULL) == -1 && errno == EPERM);
    ok = 1;
    session_user = 0;
    assert(test_set_time(&time, NULL) == -1 && errno == EPERM);
    session_user = 1000;
    struct timezone zone = {0};
    assert(test_set_time(&time, &zone) == -1 && errno == EINVAL);
    time.tv_usec = 1000000;
    assert(test_set_time(&time, NULL) == -1 && errno == EINVAL);
    time.tv_usec = -1;
    assert(test_set_time(&time, NULL) == -1 && errno == EINVAL);
    time.tv_usec = 0;
    time.tv_sec = 2145888000;
    assert(test_set_time(&time, NULL) == -1 && errno == EINVAL);
    time.tv_sec = 1735660799;
    assert(test_set_time(&time, NULL) == -1 && errno == EINVAL);
    assert(requests == 3);
    return 0;
}
