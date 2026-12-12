#include <sys/socket.h>
#include <sys/un.h>
static int logger = -1;
#ifndef PANEL_REPORT
static char logs[1550];
#endif
static void start_log(void) {
    struct sockaddr_un sa = {.sun_family = AF_UNIX, .sun_path = "/dev/log"};
    logger = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (logger < 0 || bind(logger, (struct sockaddr *)&sa, sizeof sa) || chmod("/dev/log", 0666))
        say("Local log unavailable\n");
}
static void pump_log(void) {
    char line[660];
    if (logger < 0)
        return;
    for (int i = 0; i < 50; i++) {
        int n = recv(logger, line, sizeof line - 2, 0);
        if (n <= 0)
            break;
#ifndef PANEL_REPORT
        line[n] = 0;
        if (!strstr(line, "notes") && !strstr(line, "keyboard") && !strstr(line, "calc") &&
            !strstr(line, "style") && !strstr(line, "Style") && !strstr(line, "theme") &&
            !strstr(line, "Theme"))
            continue;
        line[n++] = '\n';
        line[n] = 0;
        size_t sz = strlen(logs), len = strlen(line);
        if (sz + len >= sizeof logs) {
            size_t delta = sz + len - sizeof logs + 1;
            memmove(logs, logs + delta, sz - delta + 1);
        }
        strcat(logs, line);
#endif
    }
}
#ifndef PANEL_REPORT
static void printlog(void) {
    for (size_t offset = 0; offset < strlen(logs); offset += 700)
        say("%.700s", logs + offset);
    *logs = 0;
}
#endif
