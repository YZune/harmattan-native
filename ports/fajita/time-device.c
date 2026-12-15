/* PR1.3 libtimed sets the wall clock with settimeofday(tv, NULL).
 * Only timed gets this adapter. The board service checks the session
 * range and RTC absence again before setting the RAM clock. */
#define _GNU_SOURCE
#include <errno.h>
#include <stdlib.h>
#include <sys/time.h>
#include "civil.h"
#include "controls_client.h"

__attribute__((constructor)) static void local_only(void) { unsetenv("LD_PRELOAD"); }

int settimeofday(const struct timeval *tv, const struct timezone *tz) {
    if (tz || tv->tv_usec < 0 || tv->tv_usec >= 1000000 || !session_time(tv->tv_sec)) {
        errno = EINVAL;
        return -1;
    }
    struct request req = {.version = CONTROL_VERSION, .action = SET_CLOCK, .utc = tv->tv_sec};
    struct controls state;
    if (getuid() != 1000 || !control(&req, &state) || state.clock_mode != CONFIRMED) {
        errno = EPERM;
        return -1;
    }
    return 0;
}
