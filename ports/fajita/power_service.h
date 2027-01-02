/* Fixed-function PID 1 endpoint. No user-supplied argv, paths or shell.
 * The menu is a normal user process. Its channel lasts for one launch.
 * The bridge owns the foreground/lock signal under root-owned /run. */
static struct power_prompt prompt;
static pid_t power_client;
static int power_fd = -1;
static int power_reply(unsigned char code) {
    return power_fd >= 0 && send(power_fd, &code, 1, MSG_NOSIGNAL) == 1;
}
static void power_disarm(void) {
    if (prompt.action)
        power_reply(P_RESET);
    prompt.action = P_CANCEL;
}
static void open_power_menu(void) {
    power_disarm();
    if (power_client > 0) {
        power_reply(P_RAISE);
        return;
    }
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, pair))
        return;
    menu_input = pair[1];
    power_client = launch("/dev/null", (char *[]){POWER_PROGRAM, NULL});
    close(menu_input);
    menu_input = -1;
    if (power_client <= 0) {
        close(pair[0]);
        return;
    }
    power_fd = pair[0];
#ifdef PR13_DATA_RESIDENT
    power_reply(data_active ? P_PERSISTENT : P_LIVE);
#elif defined(WITH_STANDALONE)
    power_reply(P_LIVE);
#else
    power_reply(P_TRIAL);
#endif
}

static void poll_power_menu(void) {
    if (power_client > 0) {
        child_status(&power_client, "power-menu");
        if (power_client <= 0) {
            close(power_fd);
            power_fd = -1;
            prompt.action = P_CANCEL;
        }
    }
    if (!unlink(POWER_SHOW_FILE))
        open_power_menu();
    if (power_client <= 0)
        return;
    long now = ms();
    int foreground = !access("/run/power-active", F_OK);
    if (prompt.action && (!foreground || now - prompt.since >= POWER_TIMEOUT_MS))
        power_disarm();
    unsigned char data[2];
    ssize_t n = recv(power_fd, data, sizeof data, MSG_DONTWAIT);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return;
    if (n != 1 || !foreground) {
        prompt.action = P_CANCEL;
        power_reply(P_RESET);
        return;
    }
    int action = power_command(&prompt, data[0], now);
    if (!action) {
        if (!power_action_valid(data[0]) && data[0] != P_CANCEL)
            power_reply(P_RESET);
        return;
    }
#ifdef WITH_STANDALONE
    power_reply(P_BUSY);
#ifdef PR13_DATA_RESIDENT
    if (data_active)
        up_shutdown(0);
#endif
    if (action == P_FASTBOOT)
        reboot_loader();
    installed_power(action);
    power_reply(P_FAILED);
#else
    /* All actions including entry to the bootloader are previews. */
    say("POWER_MENU preview=%d\n", action);
    power_reply(P_PREVIEW);
#endif
}
