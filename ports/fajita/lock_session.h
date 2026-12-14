/* The boot observer sends one desktop-ready notification. For later
 * changes require both MCE's indication and the original sysuid surface. */
static int lock_tick(long now, int *wake) {
    *wake = 0;
    unsigned char event;
    for (int i = 0; i < 16; i++) {
        ssize_t n = recv(0, &event, 1, MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            break;
        if (n != 1)
            return 0;
        if (event == SCREEN_READY)
            guard.service = 1;
        else if (event == SCREEN_CONTROLS)
            printf("PANEL controls=ready\n");
        else if (screen_delay(event))
            guard.delay = event;
        else if (event == SCREEN_LOW || event == SCREEN_BRIGHT) {
            guard.dim = event == SCREEN_LOW;
            *wake = !guard.dim;
        } else if (event == SCREEN_ON || event == SCREEN_OFF) {
            int enable = event == SCREEN_ON;
            guard.phase = enable ? OPENING : CLOSING;
            guard.callback = 0;
            guard.switching = 0;
            guard.changed = now;
            guard.taps = (struct taps){0};
            guard.tapped = 0;
            if (enable)
                printf("LOCK mode=locked delay=%d\n", guard.delay);
            printf("LOCK request=%d\n", enable);
        } else if (event == SCREEN_DIMMED || event == SCREEN_AWAKE) {
            guard.switching = event;
            guard.changed = now;
        }
    }
    if (guard.phase == LOCKED && !guard.window) {
        if (!guard.unmapped)
            guard.unmapped = now;
        if (now - guard.unmapped > 1500)
            printf("WM unlock=timeout\n");
        return now - guard.unmapped <= 1500;
    }
    guard.unmapped = 0;
    if (guard.phase == OPENING || guard.phase == CLOSING) {
        if (((guard.phase == OPENING) == (guard.window != None))) {
            int opened = guard.phase == OPENING;
            guard.phase = opened ? LOCKED : UNLOCKED;
            guard.standby = 0;
            if (opened)
                guard.opens++;
            else
                guard.closes++;
            *wake = 1;
            printf("LOCK visible=%d opens=%u closes=%u\n", opened, guard.opens, guard.closes);
        } else if (now - guard.changed > 4000) {
            printf("LOCK timeout=%d surface=%d\n", guard.phase, !!guard.window);
            return 0;
        }
        return 1;
    }
    if (guard.switching) {
        if (guard.window) {
            guard.standby = guard.switching == SCREEN_DIMMED;
            printf("STANDBY request=%d cause=mode\n", guard.standby);
            guard.switching = 0;
            *wake = !guard.standby;
            printf("STANDBY visible=%d\n", guard.standby);
        } else if (now - guard.changed > 4000)
            return 0;
        return 1;
    }
    if (guard.first && ready && guard.service) {
        unsigned char event = SCREEN_DESKTOP;
        if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
            return 0;
        guard.first = 0;
        printf("MODE desktop=ready\n");
    }
    return 1;
}
