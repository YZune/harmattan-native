// SPDX-License-Identifier: GPL-2.0-or-later
/* Run the actual GLib binding with a local socket pair and a GLib stand-in. */
#define _GNU_SOURCE
#include <assert.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 0
#endif

static int remote, sent, forwarded, reply;

static int make_pair(int domain, int type, int protocol) {
    int pair[2];
    assert(!socketpair(domain, type, protocol, pair));
    remote = pair[0];
    return pair[1];
}

static int request(int fd, const struct sockaddr *sa, socklen_t size) {
    const struct sockaddr_un *address = (const struct sockaddr_un *)sa;
    assert(fd >= 0 && size == sizeof *address && address->sun_family == AF_UNIX);
    assert(!strcmp(address->sun_path, "/run/up-ohm"));
    sent++;
    if (reply)
        assert(write(remote, &reply, sizeof reply) == sizeof reply);
    return close(remote);
}

static int forward(const char *cwd, char **args, char **env, int flags, void (*setup)(void *),
                   void *data, int *child, void **error) {
    (void)cwd; (void)args; (void)env; (void)flags; (void)setup; (void)data; (void)child; (void)error;
    forwarded++;
    return 1;
}

#define socket make_pair
#define connect request
#define dlsym(handle, name) (!strcmp(name, "g_spawn_async") ? (void *)forward : NULL)
#include "../ohm-event.c"

int main(void) {
    char *args[5] = {"/sbin/initctl", "emit", "ohm-running", NULL, NULL};
    int pid = 0;
    reply = 65;
    assert(g_spawn_async(NULL, args, NULL, 0, NULL, NULL, &pid, NULL));
    assert(sent == 1 && !forwarded && pid == reply);
    reply = 1;
    assert(!g_spawn_async(NULL, args, NULL, 0, NULL, NULL, &pid, NULL));
    reply = 0;
    assert(!g_spawn_async(NULL, args, NULL, 0, NULL, NULL, &pid, NULL));
    for (int i = 0; i < 4; i++) {
        char *original = args[i];
        args[i] = "other";
        assert(g_spawn_async(NULL, args, NULL, 0, NULL, NULL, &pid, NULL));
        args[i] = original;
    }
    assert(g_spawn_async(NULL, args, NULL, 1, NULL, NULL, &pid, NULL));
    assert(g_spawn_async(NULL, args, NULL, 0, NULL, NULL, NULL, NULL));
    assert(sent == 3 && forwarded == 6);
}
