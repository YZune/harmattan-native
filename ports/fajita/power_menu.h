/* Only PID 1 and the dedicated, unprivileged Qt client hold the endpoints.
 * A launcher request opens the menu. It never specifies an action. */
#ifndef FAJITA_POWER_MENU_H
#define FAJITA_POWER_MENU_H
#define POWER_PROGRAM "/usr/bin/fajita-power"
#define POWER_SHOW_FILE "/tmp/fajita-show-power"
enum power_action { P_CANCEL, P_OFF, P_RESTART, P_FASTBOOT };
enum power_message {
    P_ACCEPT = 16, P_RAISE = 32, P_TRIAL, P_LIVE, P_PREVIEW, P_BUSY, P_FAILED, P_RESET, P_PERSISTENT
};
enum { POWER_MIN_MS = 450, POWER_TIMEOUT_MS = 12000 };

struct power_prompt {
    long since;
    unsigned char action;
};

static inline int power_action_valid(int code) {
    return code >= P_OFF && code <= P_FASTBOOT;
}

/* An unexpected, duplicated, stale or cross-action reply disarms the
 * prompt. A second choice always needs its own confirmation interval. */
static inline int power_command(struct power_prompt *p, int command, long now) {
    int old = p->action;
    long since = p->since;
    p->action = P_CANCEL;
    if (power_action_valid(command)) {
        p->since = now;
        p->action = (unsigned char)command;
    } else if (power_action_valid(old) && command == (P_ACCEPT | old) &&
               now >= since && now-since >= POWER_MIN_MS && now-since < POWER_TIMEOUT_MS)
        return old;
    return P_CANCEL;
}
#endif
