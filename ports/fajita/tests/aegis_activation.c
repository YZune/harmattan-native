// SPDX-License-Identifier: GPL-2.0-or-later
/* Real host forks, sockets, waits and Rust activation code. Stand in
 * for Linux-only credentials, the board's files, prctl and retail exec. */
#include <assert.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

extern int aegis_activate(int, const char *const *);
extern int aegis_prepare_relay(void);
extern int aegis_relay(void);

static int bus, listener, accepted, stale, calls, wlan, root, keep;
static unsigned permitted, ambient;
static pid_t session, receiver;
uid_t getuid(void) { return root ? 0 : bus ? 30007 : 1000; }
gid_t getgid(void) { return root ? 0 : bus ? 30015 : 1000; }
uid_t geteuid(void) { return getuid(); }
gid_t getegid(void) { return getgid(); }
int getgroups(int n, gid_t *ids) { assert(!n && !ids); return 0; }
int aegis_keep(int enabled) {
    assert(root == enabled && enabled != keep);
    keep = enabled;
    return 0;
}
int aegis_limit(unsigned mask) {
    assert(!root && !bus && !ambient && getpid() == session);
    assert(mask == (keep ? 0x3000u : 0));
    permitted = mask;
    return 0;
}
int aegis_raise(unsigned bit) {
    assert(!root && !bus && !keep && wlan && getpid() != session && getpid() != receiver);
    assert((bit == 12 || bit == 13) && permitted == 0x3000u);
    ambient |= 1u << bit;
    return 0;
}
pid_t getppid(void) {
    if (getpid() == session)
        return 1;
    if (getpid() == receiver)
        return session;
    /* Simulate the receiver dying before the third child is confined. */
    return calls == 3 ? 1 : receiver;
}

int aegis_read(const char *path, unsigned char *buf, size_t size) {
    if (!strcmp(path, "/tmp/dbus-info-pid"))
        return snprintf((char *)buf, size, "%d\n", (int)session);
    if (wlan) {
        if (!strcmp(path, "/usr/bin/eapd"))
            return snprintf((char *)buf, size, "#!/bin/sh\nif [ -f /tmp/session_bus_address.user ]; then\n"
                            "    source /tmp/session_bus_address.user\nfi\neapd.real\n");
        if (!strcmp(path, "/tmp/session_bus_address.user"))
            return snprintf((char *)buf, size, "export DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus\n");
        assert(!strcmp(path, "/usr/share/dbus-1/system-services/com.nokia.eap.service"));
        return snprintf((char *)buf, size, "# WLAN security application D-Bus activation file\n"
                        "[D-BUS Service]\nName=com.nokia.eap\nExec=/usr/bin/eapd\nUser=root\n");
    }
    assert(!strcmp(path, "/usr/share/dbus-1/system-services/com.nokia.SystemInfo.service"));
    return snprintf((char *)buf, size, "[D-BUS Service]\nName=com.nokia.SystemInfo\n"
                    "Exec=/usr/bin/sysinfo_service\nUser=root\n");
}

int aegis_confine(int keep) {
    alarm(5);
    if (keep >= 0) {
        receiver = getpid();
        assert(keep == listener && dup2(keep, 3) == 3);
        if (keep != 3)
            close(keep);
    } else {
        assert(getpid() != receiver && !close(3) && !close(accepted));
    }
    return 0;
}

int aegis_socket(int pid, int server, int eap) {
#ifndef DAILY_TEST
    assert(!eap);
#endif
    wlan = eap;
    assert(pid == session && server != bus);
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "activation.sock"};
    if (wlan)
        strcpy(addr.sun_path, "eap.sock");
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    assert(fd >= 3);
    if (server) {
        assert(!keep && !ambient && permitted == (wlan ? 0x3000u : 0));
        listener = fd;
        assert(!bind(fd, (struct sockaddr *)&addr, sizeof addr) && !listen(fd, 4));
    } else {
        assert(!connect(fd, (struct sockaddr *)&addr, sizeof addr));
    }
    return fd;
}
int aegis_peer(int fd, uint32_t *uid, uint32_t *gid) {
    assert(fd >= 3);
    *uid = bus ? 1000 : 30007;
    *gid = bus ? 1000 : 30015;
    return session + stale;
}
int aegis_receive(int fd, unsigned char *buf, size_t size, int timeout) {
    if (!buf) {
        assert(fd == 3 && !size && timeout == -1 && getpid() == receiver);
        if (calls == 4)
            return -1;
        accepted = accept(fd, NULL, NULL);
        assert(accepted >= 4);
        return accepted;
    }
    assert(timeout == (bus ? -1 : 1000));
    int n = (int)recv(fd, buf, size, MSG_WAITALL);
    if (!bus && n > 0)
        ++calls;
    return n;
}
int aegis_send(int fd, const unsigned char *buf, size_t size) {
    return (int)send(fd, buf, size, 0);
}

int execv(const char *path, char *const args[]) {
    assert(bus && !strcmp(path, "/usr/lib/dbus-1.0/dbus-daemon-launch-helper"));
    assert(!strcmp(path, args[0]) && !strcmp(args[1], "org.gnome.GConf") && !args[2]);
    _exit(23);
}

int execve(const char *path, char *const args[], char *const env[]) {
    assert(!bus && getpid() != receiver && getpid() != session);
    assert(!strcmp(path, wlan ? "/usr/bin/eapd.real" : "/usr/bin/sysinfo_service") && !strcmp(path, args[0]) && !args[1]);
    assert(!keep && permitted == ambient && ambient == (wlan ? 0x3000u : 0));
    assert(!strcmp(env[0], "DBUS_STARTER_BUS_TYPE=system"));
    assert(!strcmp(env[1], "DBUS_STARTER_ADDRESS=unix:path=/var/run/dbus/system_bus_socket"));
    assert(!strcmp(env[2], "DBUS_SYSTEM_BUS_ADDRESS=unix:path=/var/run/dbus/system_bus_socket"));
    if (wlan) {
        assert(!strcmp(env[5], "DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus") && !env[6]);
    } else {
        assert(!env[5]);
    }
    if (calls == 2)
        return -1;
    _exit(calls == 1 ? 17 : 0);
}

int aegis_wait(int child) {
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status));
    return WEXITSTATUS(status);
}

/* The other entry point of the same Rust static archive. */
int aegis_publish(char *a, int b, char *c, int d, int e) {
    (void)a; (void)b; (void)c; (void)d; (void)e;
    _exit(101);
}

int main(void) {
    const char *info[] = {"/usr/bin/aegis-dbus-launch", "com.nokia.SystemInfo", NULL};
    const char *other[] = {info[0], "org.gnome.GConf", NULL};
    alarm(7);
    session = getpid();
#ifdef DAILY_TEST
    assert(aegis_prepare_relay() == 126 && !keep);
#endif
    root = 1;
    assert(!aegis_prepare_relay());
    root = 0;
    assert(!aegis_relay() && fcntl(listener, F_GETFD) < 0);
    assert(!permitted && !ambient && !keep);
    assert(aegis_activate(2, info) == 126);
    bus = 1;
    stale = 1;
    assert(aegis_activate(2, info) == 126);
    stale = 0;
#ifdef DAILY_TEST
    const char *eap[] = {info[0], "com.nokia.eap", NULL};
    assert(aegis_activate(2, eap) == 17);
    assert(aegis_activate(2, eap) == 126);
    assert(aegis_activate(2, eap) == 126);
#endif
    assert(aegis_activate(2, info) == 17);
    assert(aegis_activate(2, info) == 126); /* failed exec */
    assert(aegis_activate(2, info) == 126); /* orphan */
    assert(!aegis_activate(2, info));       /* later activation */
#ifdef DAILY_TEST
    assert(!aegis_activate(2, eap));
#endif
    pid_t child = fork();
    assert(child >= 0);
    if (!child)
        _exit(aegis_activate(2, other));
    assert(aegis_wait(child) == 23);
    /* The receiver stops if its listener is closed. */
    int status;
#ifdef DAILY_TEST
    assert(waitpid(-1, &status, 0) > 1 && WIFEXITED(status) && WEXITSTATUS(status) == 126);
#endif
    assert(waitpid(-1, &status, 0) > 1 && WIFEXITED(status) && WEXITSTATUS(status) == 126);
    return 0;
}
