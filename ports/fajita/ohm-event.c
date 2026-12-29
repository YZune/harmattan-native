// SPDX-License-Identifier: GPL-2.0-or-later
/* The unprivileged PR1.3 initctl uses a system bus name absent at cold
 * boot. Route only the plugin's asynchronous argv to the board's original
 * initctl. Never pass arbitrary commands, file descriptors or privileges. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

__attribute__((constructor)) static void local_only(void) { unsetenv("LD_PRELOAD"); }

typedef void (*Setup)(void *);
typedef int (*Spawn)(const char *, char **, char **, int, Setup, void *, int *, void **);

int g_spawn_async(const char *cwd, char **argv, char **env, int flags, Setup setup,
                  void *data, int *child, void **error) {
    if (cwd || env || flags || setup || data || !child || error || !argv || !argv[0] ||
        strcmp(argv[0], "/sbin/initctl") || !argv[1] || strcmp(argv[1], "emit") ||
        !argv[2] || strcmp(argv[2], "ohm-running") || argv[3]) {
        Spawn original = (Spawn)dlsym(RTLD_NEXT, "g_spawn_async");
        return original && original(cwd, argv, env, flags, setup, data, child, error);
    }
    const struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = "/run/up-ohm"};
    const struct timeval timeout = {.tv_sec = 3};
    int fd = socket(AF_UNIX, SOCK_STREAM|SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    int ok = !setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout) &&
             !connect(fd, (const struct sockaddr *)&address, sizeof address) &&
             recv(fd, child, sizeof *child, MSG_WAITALL) == sizeof *child && *child > 1;
    close(fd);
    return ok;
}
