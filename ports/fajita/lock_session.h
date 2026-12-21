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
        if (event == SCREEN_CONTROLS)
            printf("PANEL controls=ready\n");
        else if (screen_delay(event))
            guard.delay = event;
        else
            lock_notify(&guard, event, now, wake);
        if (event == SCREEN_ON)
            printf("LOCK mode=locked delay=%d\n", guard.delay);
        if (event == SCREEN_ON || event == SCREEN_OFF)
            printf("LOCK request=%d\n", event == SCREEN_ON);
    }
    switch (lock_poll(&guard, now, ready != 0, wake)) {
    case LOCK_WAIT:
        break;
    case LOCK_VISIBLE:
        printf("LOCK visible=%d opens=%u closes=%u\n", guard.phase == LOCKED, guard.opens, guard.closes);
        break;
    case LOCK_STANDBY:
        printf("STANDBY request=%d cause=mode\n", guard.standby);
        printf("STANDBY visible=%d\n", guard.standby);
        break;
    case LOCK_DESKTOP:
        event = SCREEN_DESKTOP;
        if (send(0, &event, 1, MSG_NOSIGNAL) != 1)
            return 0;
        guard.first = 0;
        printf("MODE desktop=ready\n");
        break;
    case LOCK_UNMAPPED_TIMEOUT:
        printf("WM unlock=timeout\n");
        return 0;
    case LOCK_SURFACE_TIMEOUT:
        printf("LOCK timeout=%d surface=%d\n", guard.phase, !!guard.window);
        return 0;
    case LOCK_STANDBY_TIMEOUT:
        return 0;
    }
    return 1;
}
