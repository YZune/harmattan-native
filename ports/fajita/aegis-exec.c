/* Thin C binding for the Rust aegis-exec compatibility shim.
 * Drops credentials via standard Unix syscalls and execs the retail command. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <grp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern int aegis_parse(int argc, char **argv, uint32_t *uid, uint32_t *gid,
                       int *login_shell, int *cmd_index);

static void load_session_bus(void) {
    if (getenv("DBUS_SESSION_BUS_ADDRESS"))
        return;
    int fd = open("/tmp/session_bus_address.user", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return;
    char buf[256];
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0)
        return;
    buf[n] = '\0';
    const char *prefix = "export DBUS_SESSION_BUS_ADDRESS=";
    char *start = strstr(buf, prefix);
    start = start ? start + strlen(prefix) : buf;
    char *end = strpbrk(start, "\r\n");
    if (end)
        *end = '\0';
    if (*start == '\'' || *start == '"') {
        char q = *start++;
        size_t len = strlen(start);
        if (len && start[len - 1] == q)
            start[len - 1] = '\0';
    }
    if (*start)
        setenv("DBUS_SESSION_BUS_ADDRESS", start, 0);
}

int main(int argc, char **argv) {
    uint32_t uid = 0, gid = 0;
    int login_shell = 0, cmd_index = 0;
    int rc = aegis_parse(argc, argv, &uid, &gid, &login_shell, &cmd_index);
    if (rc)
        return 126;
    if (uid != 0) {
        if (setgroups(0, NULL) || setgid(gid) || setuid(uid))
            return 126;
        if (uid == 1000) {
            setenv("HOME", "/home/user", 1);
            setenv("USER", "user", 1);
            setenv("LOGNAME", "user", 1);
            load_session_bus();
        }
    }
    if (!getenv("PATH"))
        setenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", 1);
    if (login_shell) {
        if (cmd_index + 1 < argc) {
            /* Combine trailing words if caller split them across argv. */
            size_t total = 1;
            for (int i = cmd_index; i < argc; ++i)
                total += strlen(argv[i]) + 1;
            char *cmd = malloc(total);
            if (!cmd)
                return 127;
            cmd[0] = '\0';
            for (int i = cmd_index; i < argc; ++i) {
                if (i > cmd_index)
                    strcat(cmd, " ");
                strcat(cmd, argv[i]);
            }
            execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
        } else {
            execl("/bin/sh", "sh", "-c", argv[cmd_index], (char *)NULL);
        }
        return 127;
    }
    execvp(argv[cmd_index], &argv[cmd_index]);
    return 127;
}
