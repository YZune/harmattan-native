/* Thin C binding for the Rust aegis-exec compatibility shim.
 * Drops credentials via standard Unix syscalls and execs the retail command. */
#define _GNU_SOURCE
#include <errno.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>
#include "session_graphics.h"

extern int aegis_parse(int argc, char **argv, uint32_t *uid, uint32_t *gid,
                       const char **shell_argv0, int *cmd_index, int *relay);
extern int aegis_activate(int argc, char **argv);
extern int aegis_prepare_relay(void);
extern int aegis_relay(void);
extern int prctl(int, ...);
extern int capset(void *header, const void *data);

/* The PR1.3 headers predate ambient capabilities. No effective bits in
 * the listener. Only the final exec child requests ambient bits. */
int aegis_keep(int enable) {
    return prctl(8 /* PR_SET_KEEPCAPS */, (unsigned long)enable, 0L, 0L, 0L);
}
int aegis_limit(uint32_t mask) {
    struct { uint32_t version; int pid; } header = {0x20080522u, 0};
    struct { uint32_t effective, permitted, inheritable; } data[2] = {{0, mask, mask}, {0, 0, 0}};
    return capset(&header, data);
}
int aegis_raise(unsigned bit) {
    return prctl(47 /* PR_CAP_AMBIENT */, 2L /* RAISE */, (unsigned long)bit, 0L, 0L);
}

/* ARM EABI numbers for the pinned 7.3.9 kernel. The PR1.3 SDK predates
 * close_range and PR_SET_NO_NEW_PRIVS. Preserve at most the listener in
 * addition to stdio, never the session bus's publication descriptors. */
int aegis_confine(int keep) {
    if (prctl(1 /* PR_SET_PDEATHSIG */, SIGKILL, 0, 0, 0) ||
        prctl(38 /* PR_SET_NO_NEW_PRIVS */, 1, 0, 0, 0))
        return -1;
    if (keep >= 0 && (dup2(keep, 3) != 3 || fcntl(3, F_SETFD, FD_CLOEXEC)))
        return -1;
    int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
    if (fd < 0 || dup2(fd, 0) != 0 || dup2(fd, 1) != 1 || dup2(fd, 2) != 2)
        return -1;
    return syscall(436 /* close_range */, keep < 0 ? 3u : 4u, ~0u, 0);
}

/* Abstract name scoped to the current session daemon. Listening before
 * fork makes SO_PEERCRED identify the published daemon PID on connect. */
int aegis_socket(int pid, int server, int eap) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    int len = snprintf(addr.sun_path + 1, sizeof addr.sun_path - 1, "fajita.dbus.%d.%d", pid, eap);
    if (len <= 0 || len >= (int)sizeof addr.sun_path - 1)
        return -1;
    socklen_t size = sizeof addr.sun_family + 1 + len;
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd >= 0 && (server ? (bind(fd, (struct sockaddr *)&addr, size) || listen(fd, 1))
                           : connect(fd, (struct sockaddr *)&addr, size))) {
        close(fd);
        return -1;
    }
    return fd;
}

int aegis_peer(int fd, uint32_t *uid, uint32_t *gid) {
    struct ucred peer;
    socklen_t n = sizeof peer;
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &n) || n != sizeof peer)
        return -1;
    *uid = peer.uid;
    *gid = peer.gid;
    return peer.pid;
}

int aegis_receive(int fd, unsigned char *bytes, size_t len, int timeout) {
    struct pollfd event = {fd, POLLIN, 0};
    if (poll(&event, 1, timeout) != 1 || !(event.revents & POLLIN))
        return -1;
    if (!bytes)
        return accept(fd, NULL, NULL);
    return recv(fd, bytes, len, MSG_TRUNC);
}

int aegis_send(int fd, const unsigned char *bytes, size_t len) {
    return send(fd, bytes, len, MSG_NOSIGNAL);
}

int aegis_wait(int pid) {
    int status;
    pid_t result;
    do {
        result = waitpid(pid, &status, 0);
    } while (result < 0 && errno == EINTR);
    return result == pid && WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

/* The publishing job opens both output files as root. Never follow a
 * replacement link, wait on a pipe or read a partial record. */
int aegis_read(const char *path, unsigned char *buf, size_t size) {
    struct stat st;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return errno == ENOENT ? 0 : -1;
    ssize_t n = -1;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid &&
        !(st.st_mode & 0022) && st.st_size > 0 && (size_t)st.st_size < size) {
        n = read(fd, buf, size);
        if (n != st.st_size)
            n = -1;
    }
    close(fd);
    return (int)n;
}

/* The merged guest has a private /var/run. Keep the target's open flags,
 * stat layout, mode_t and off_t on the C side of the ABI. */
int aegis_settings_open(int modify, int create) {
    int flags = (modify ? O_RDWR : O_RDONLY) | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK;
    int fd = open("/var/run/aegis-session", flags | (create ? O_CREAT | O_EXCL : 0), 0644);
    return fd < 0 ? -errno : fd;
}
int aegis_settings_lock(int fd) {
    return flock(fd, LOCK_EX | LOCK_NB);
}
int aegis_settings_stat(int fd, uint64_t fields[5]) {
    struct stat st;
    if (fstat(fd, &st))
        return -1;
    fields[0] = st.st_mode;
    fields[1] = st.st_uid;
    fields[2] = st.st_gid;
    fields[3] = st.st_nlink;
    fields[4] = st.st_size;
    return 0;
}
int aegis_settings_mode(int fd, unsigned mode) {
    return fchmod(fd, mode);
}
int aegis_settings_truncate(int fd) {
    return ftruncate(fd, 0);
}

int aegis_publish(char *address, int n, char *pid, int m, int print) {
    if (print)
        return printf("export DBUS_SESSION_BUS_ADDRESS=%.*s DBUS_SESSION_BUS_PID=%.*s "
                      "DBUS_SESSION_BUS_WINDOWID=12345\n", n, address, m, pid) < 0 ? 126 : 0;
    char value[160];
    if (snprintf(value, sizeof value, "%.*s", n, address) != n ||
        setenv("DBUS_SESSION_BUS_ADDRESS", value, 0))
        return 126;
    return 0;
}

extern int aegis_environment(int argc, char **argv);

int main(int argc, char **argv) {
    const char *name = argc ? strrchr(argv[0], '/') : NULL;
    name = name ? name + 1 : argc ? argv[0] : "";
    if (!strcmp(name, "aegis-session"))
        return aegis_environment(argc - 1, argv + 1);
    if (!strcmp(name, "aegis-dbus-launch"))
        return aegis_activate(argc, argv);
    uint32_t uid = 0, gid = 0;
    const char *shell_argv0 = NULL;
    int cmd_index = 0, relay = 0;
    int rc = aegis_parse(argc, argv, &uid, &gid, &shell_argv0, &cmd_index, &relay);
    if (rc)
        return 126;
    if (uid != 0) {
        if (relay && aegis_prepare_relay())
            return 126;
        if (setgroups(0, NULL) || setgid(gid) || setuid(uid))
            return 126;
        if (relay && aegis_relay())
            return 126;
        if (uid == 1000) {
            setenv("HOME", "/home/user", 1);
            setenv("USER", "user", 1);
            setenv("LOGNAME", "user", 1);
            if (!getenv("DBUS_SESSION_BUS_ADDRESS") && aegis_environment(0, NULL))
                return 126;
        }
    }
    if (!getenv("PATH"))
        setenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", 1);
    /* Only the exact user xsession/dbus command gets this flag. The
     * separate system-service receiver has already forked by this point. */
    if (relay && session_graphics(1))
        return 126;
    if (shell_argv0) {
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
            execl("/bin/sh", shell_argv0, "-c", cmd, (char *)NULL);
        } else {
            execl("/bin/sh", shell_argv0, "-c", argv[cmd_index], (char *)NULL);
        }
        return 127;
    }
    execvp(argv[cmd_index], &argv[cmd_index]);
    return 127;
}
