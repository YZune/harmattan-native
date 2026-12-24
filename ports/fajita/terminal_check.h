/* Offline probe only. Inspect the shell attached to the original Qt window.
 * Never send commands to a PTY or read any terminal contents. */
static void inspect_terminal(void) {
    static int first, shell;
    char record[64], path[80], stage[24];
    int pid;
    if (get("/run/terminal-view", record, sizeof record) || unlink("/run/terminal-view"))
        return;
    if (sscanf(record, "%23s %d", stage, &pid) != 2 || pid <= 1) {
        say("UI_TEST failed=terminal-marker\n");
        return;
    }
    if (!strcmp(stage, "closed")) {
        say("TERMINAL closed=%d shell=%d gone=%d\n", first, shell,
            first > 1 && shell > 1 && process_gone(first) && process_gone(shell));
        return;
    }
    int child = 0;
    char extra;
    snprintf(path, sizeof path, "/proc/%d/task/%d/children", pid, pid);
    if (get(path, record, sizeof record) || sscanf(record, "%d %c", &child, &extra) != 1 || child <= 1) {
        say("UI_TEST failed=terminal-child\n");
        return;
    }
    int pts = -1;
    for (int fd = 0; fd < 3; ++fd) {
        int slave = -1;
        snprintf(path, sizeof path, "/proc/%d/fd/%d", child, fd);
        ssize_t n = readlink(path, record, sizeof record - 1);
        if (n < 0)
            n = 0;
        record[n] = 0;
        if (sscanf(record, "/dev/pts/%d%c", &slave, &extra) != 1 || slave < 0 || (fd && slave != pts)) {
            say("UI_TEST failed=terminal-pty\n");
            return;
        }
        pts = slave;
    }
    say("TERMINAL stage=%s pid=%d shell=%d pts=%d\n", stage, pid, child, pts);
    if (!strcmp(stage, "terminal") || !strcmp(stage, "fresh_shell"))
        run("PR1.3 Terminal owner", (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus.GetConnectionUnixProcessID", "com.nokia.meego-terminal", NULL}, NULL);
    if (!strcmp(stage, "terminal")) {
        first = pid;
        shell = child;
        process_report(pid, "Terminal", "libmeegotouchviews.so.0");
        process_report(pid, "TerminalInput", "libminputcontext.so");
        process_report(child, "Shell", "libc.so.6");
    } else if (!strcmp(stage, "fresh_shell")) {
        process_report(pid, "ReopenedTerminal", "libmeegotouchviews.so.0");
        process_report(child, "ReopenedShell", "libc.so.6");
    }
}
