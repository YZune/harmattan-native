#ifdef SCREEN_REPLAY_DRAIN
/* Read one complete SOCK_SEQPACKET record or a confirmed peer EOF.
 * An unread notification at close would reset the service's receive side. */
static int lock_last_packet(int timeout) {
    struct pollfd peer = {.fd = 0, .events = POLLIN};
    if (poll(&peer, 1, timeout) != 1 || (peer.revents & (POLLERR | POLLNVAL)))
        return -1;
    unsigned char packet[2];
    ssize_t n = recv(0, packet, sizeof packet, MSG_DONTWAIT);
    if (!n && (peer.revents & POLLHUP))
        return 0;
    return n == 1 && packet[0] ? packet[0] : -1;
}

static bool lock_finish(long (*now)(void)) {
    extern bool lock_drain(long (*)(void), int (*)(int), int (*)(int));
    return !shutdown(0, SHUT_WR) && lock_drain(now, lock_last_packet, screen_delay);
}
#endif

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
#ifdef WCN739_SETTINGS
        /* PR1.3's connection dialog WindowTracker also tests the
         * boot marker when it sees the focused window. Publish it
         * once, with the same first visible desktop as MCE. */
        {
            int fd = open("/var/run/boot-desktop-visible",
                          O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0644);
            if (fd < 0 || close(fd))
                return 0;
        }
#endif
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
