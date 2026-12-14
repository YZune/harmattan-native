/* The original DSME socket policy uses one Aegis label. This board
 * has no Aegis. Accept only the exact unprivileged MCE started by init.
 * Keep the check local to dsme-server. No process gets a new credential. */
#define _GNU_SOURCE
#include <sys/creds.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

__attribute__((constructor)) static void local_only(void) { unsetenv("LD_PRELOAD"); }

long creds_str2creds(const char *label, creds_value_t *value) {
    long (*real)(const char *, creds_value_t *) = dlsym(RTLD_NEXT, "creds_str2creds");
    if (label && !strcmp(label, "dsme::DeviceStateControl"))
        label = "UID::user";
    return real ? real(label, value) : CREDS_BAD;
}

creds_t creds_getpeer(int fd) {
    struct ucred peer;
    socklen_t size = sizeof peer;
    if (getuid() != 1000 || geteuid() != 1000 || getgid() != 1000 || getegid() != 1000 ||
        getgroups(0, NULL) || getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) ||
        size != sizeof peer || peer.uid != 1000 || peer.gid != 1000 || peer.pid < 2)
        return NULL;
    char path[64];
    struct stat task, binary, marker;
    snprintf(path, sizeof path, "/proc/%d/exe", (int)peer.pid);
    if (stat(path, &task) || lstat("/sbin/mce", &binary) || binary.st_uid || !S_ISREG(binary.st_mode) ||
        (binary.st_mode & 0022) || task.st_dev != binary.st_dev || task.st_ino != binary.st_ino ||
        lstat("/run/mode-pid", &marker) || marker.st_uid || !S_ISREG(marker.st_mode) ||
        (marker.st_mode & 0022))
        return NULL;
    int pid = 0;
    FILE *f = fopen("/run/mode-pid", "r");
    if (!f)
        return NULL;
    int ok = fscanf(f, "%d", &pid) == 1 && pid == peer.pid;
    fclose(f);
    if (!ok)
        return NULL;
    creds_value_t value;
    long type = creds_str2creds("UID::user", &value);
    creds_t result = NULL;
    return type != CREDS_BAD && value == (long)peer.uid && !creds_add(&result, type, value) ? result : NULL;
}
