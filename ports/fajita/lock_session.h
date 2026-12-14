/* Change only the lock view. The lock still owns focus and edge swipes. */
static int change_view(int standby, long now, const char *cause) {
    unsigned char event = standby ? SCREEN_STANDBY : SCREEN_WAKE;
    if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
        return 0;
    guard.switching = standby ? SCREEN_DIMMED : SCREEN_AWAKE;
    guard.confirmed = 0;
    guard.changed = now;
    guard.taps = (struct taps){0};
    guard.tapped = 0;
    printf("STANDBY request=%d cause=%s\n", standby, cause);
    return 1;
}

/* The panel stays active. Hold back input during transitions, and require
 * both the D-Bus reply and the original X window before accepting a swipe. */
static int lock_tick(long now, int idle, int *wake) {
    *wake = 0;
    if (!guard.activity || !idle)
        guard.activity = now;
    unsigned char event;
    for (int i = 0; i < 16; i++) {
        ssize_t n = recv(0, &event, 1, MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            break;
        if (n != 1 || event == SCREEN_ERROR)
            return 0;
        if (event == SCREEN_READY)
            guard.service = 1;
        else if (event == SCREEN_KEY)
            guard.pending_key = 1;
        else if (screen_delay(event))
            guard.delay = event;
        else if ((event & ~(SHOW_CLOCK | DOUBLE_TAP)) == SCREEN_OPTIONS)
            guard.options = event;
        else if (guard.switching && event == guard.switching)
            guard.confirmed = 1;
        else if ((event == SCREEN_ON && guard.phase == OPENING) ||
                 (event == SCREEN_OFF && guard.phase == CLOSING))
            guard.confirmed = 1;
#ifdef WITH_MCOMPOSITOR
        else if (event == SCREEN_CALLBACK && guard.phase == LOCKED && !guard.switching &&
                 (!guard.standby || swipe_origin))
            guard.callback = 1;
#else
        else if (event == SCREEN_CALLBACK && lock_is_ready() && !guard.standby && idle) {
            if (!lock_request(0, now))
                return 0;
        }
#endif
    }
#ifdef WITH_MCOMPOSITOR
    /* Swipe iconifies Screen Lock. Its X unmap and the verified sysuid
     * callback can arrive in either order. Until the close reply arrives
     * no input can be routed to an underlying app. */
    if (guard.phase == LOCKED && !guard.switching) {
        if (guard.callback && idle) {
            printf("WM unlock=callback\n");
            return lock_request(0, now);
        }
        if (!guard.window) {
            if (!guard.unmapped)
                guard.unmapped = now;
            if (now - guard.unmapped > 1500)
                printf("WM unlock=timeout\n");
            return now - guard.unmapped <= 1500;
        }
        guard.unmapped = 0;
    }
#endif
    if (guard.switching) {
        if (guard.confirmed && guard.window) {
            guard.standby = guard.switching == SCREEN_DIMMED;
            guard.switching = 0;
            guard.activity = now;
            *wake = !guard.standby;
            printf("STANDBY visible=%d\n", guard.standby);
        } else if (now - guard.changed > 4000)
            return 0;
        return 1;
    }
    if (guard.phase == OPENING || guard.phase == CLOSING) {
        if (guard.confirmed && ((guard.phase == OPENING) == (guard.window != None))) {
            int opened = guard.phase == OPENING;
            guard.phase = opened ? LOCKED : UNLOCKED;
            guard.standby = 0;
            if (opened)
                guard.opens++;
            else {
                guard.closes++;
                focus = None;
                activate(win[front]);
            }
            guard.activity = now;
            *wake = 1;
            printf("LOCK visible=%d opens=%u closes=%u\n", opened, guard.opens, guard.closes);
        } else if (now - guard.changed > 4000) {
            printf("LOCK timeout=%d reply=%d surface=%d\n", guard.phase, guard.confirmed, !!guard.window);
            return 0;
        }
        return 1;
    }
    if (guard.phase == LOCKED && !guard.window)
        return 0;
    if (guard.easing)
        return lock_settle(now);
    if (!ready || !idle || now - ready < 2500)
        return 1;
    int power = guard.pending_key;
    guard.pending_key = 0;
    if (power) {
        guard.activity = now;
        *wake = 1;
    }
    if (guard.phase == LOCKED) {
        if (guard.standby && (power || guard.tapped || !(guard.options & SHOW_CLOCK)))
            return change_view(0, now, power ? "key" : guard.tapped ? "double" : "setting");
        if (!guard.standby && (guard.options & SHOW_CLOCK) && now - guard.activity >= STANDBY_MS)
            return change_view(1, now, "idle");
    }
    if (guard.phase == UNLOCKED && (guard.first || power || now - guard.activity >= 1000L * guard.delay)) {
        printf("LOCK cause=%s delay=%d\n", guard.first ? "initial" : power ? "key" : "idle", guard.delay);
        return lock_request(1, now);
    }
    return 1;
}
