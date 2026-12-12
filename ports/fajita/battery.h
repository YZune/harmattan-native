/* Local experiment limits. They are not a percentage estimator or battery calibration. */
#ifndef FAJITA_BATTERY_H
#define FAJITA_BATTERY_H
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

struct reading {
    int capacity, voltage_uv, current_ua, decicelsius, charging;
};
enum policy { STOP_SESSION, WAIT_ON_USB, ALLOW_SESSION };

static inline int number(const char *s, int *v) {
    if (!s || !*s || (*s != '-' && (*s < '0' || *s > '9')))
        return 0;
    char *end = NULL;
    errno = 0;
    long val = strtol(s, &end, 10);
    if (*end || end == s || errno || val > INT_MAX || val < INT_MIN)
        return 0;
    *v = (int)val;
    return 1;
}
static inline int input_ok(const struct reading *r) {
    return r && r->capacity >= 6 && r->capacity <= 100 && r->voltage_uv >= 3650000 &&
           r->voltage_uv <= 4400000 && r->decicelsius >= 50 && r->decicelsius < 380 &&
           r->current_ua >= -500000 && r->current_ua <= 1800000;
}
static inline enum policy decide(const struct reading *r, int wait) {
    if (!r || r->capacity < 0 || r->capacity > 100 || r->voltage_uv < 3500000 ||
        r->voltage_uv > 4500000 || r->decicelsius < 50 || r->decicelsius >= 420)
        return STOP_SESSION;
    if (r->capacity >= 9)
        return ALLOW_SESSION;
    if (!wait || !input_ok(r) || !r->charging || r->current_ua <= 0)
        return STOP_SESSION;
    return WAIT_ON_USB;
}

/* A higher target gives repeat experiments a reserve. It can only postpone
 * startup. Never change the battery's hardware charge limit here. */
static inline enum policy before_session(const struct reading *r, int target) {
    if (target < 9 || target > 40 || !r)
        return STOP_SESSION;
    if (r->capacity >= target)
        return decide(r, 0);
    return input_ok(r) && r->charging && r->current_ua > 0 ? WAIT_ON_USB : STOP_SESSION;
}
#endif
