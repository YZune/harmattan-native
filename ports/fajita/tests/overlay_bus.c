/* Exercise the target fd binding on host Unix sockets without accepting
 * connections. Substitute procfs, pidfd and absent host socket options. */
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

struct up_owner { int outer, inner; };
static pid_t session_bus_pid, up_owners[3];
static int parent, bus, denied, mismatch;

static int parent_dir(const char *path, int flags) {
    assert(!strcmp(path, "/proc/34/fd"));
    return parent = open(".", flags);
}

static DIR *child_dir(const char *path) {
    assert(!strcmp(path, "/proc/45/fd"));
    return opendir("child");
}

static int metadata(int dir, const char *name, struct stat *st, int flags) {
    assert(!flags);
    int fd = atoi(name);
    if (fstat(fd, st))
        return -1;
    if (dir == parent) {
        if (fd != bus)
            return errno = ENOENT, -1;
        if (mismatch == 1)
            ++st->st_ino;
        if (mismatch == 2)
            ++st->st_dev;
    }
    return 0;
}

enum { SYS_pidfd_open = 1, SYS_pidfd_getfd = 2 };
static int pidfd(const int *args) {
    if (args[0] == SYS_pidfd_open) {
        assert(args[1] == 45 && !args[2]);
        return dup(bus);
    }
    assert(args[0] == SYS_pidfd_getfd && !args[3]);
    return denied ? -1 : dup(args[2]);
}

#ifdef __APPLE__
/* Darwin returns ENOPROTOOPT for SO_ACCEPTCONN. The test fixtures below
 * are either a connected socketpair or sockets that passed listen(). */
static int host_accepting(int fd, int level, int option, void *value, socklen_t *len) {
    assert(level == SOL_SOCKET && option == SO_ACCEPTCONN && *len == sizeof(int));
    struct sockaddr_un peer;
    socklen_t size = sizeof peer;
    int rc = getpeername(fd, (struct sockaddr *)&peer, &size);
    assert(!rc || errno == ENOTCONN);
    *(int *)value = !!rc;
    return 0;
}
#define getsockopt host_accepting
#endif

#define open parent_dir
#define opendir child_dir
#define fstatat metadata
#define syscall(...) pidfd((int[]){__VA_ARGS__})
#include "../upstart_bus.h"
#undef open

int up_checked_bus_listener(const char *path, size_t len) {
    /* Relative path local to the test's private working directory. */
    return len >= 3 && !strncmp(path, "bus", len);
}

static int listener(const char *name) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    strcpy(address.sun_path, name);
    assert(fd >= 0 && !bind(fd, (struct sockaddr *)&address, sizeof address));
    assert(!listen(fd, 1));
    return fd;
}

static void entry(int fd, int present) {
    char name[64];
    snprintf(name, sizeof name, "child/%d", fd);
    if (present) {
        int file = open(name, O_CREAT | O_EXCL | O_WRONLY, 0600);
        assert(file >= 0 && !close(file));
    } else {
        assert(!unlink(name));
    }
}

static void expect(int result) {
    int first = dup(bus);
    assert(first >= 0 && !close(first));
    assert(up_bus_inherited(34, 45) == result);
    for (int i = first; i < first + 4; i++)
        assert(fcntl(i, F_GETFD) < 0 && errno == EBADF);
}

int main(void) {
    up_bus_first = (struct up_owner){219, 34};
    up_owners[2] = session_bus_pid = 34;
    assert(!up_bus_previous().outer);
    up_bus_authenticated = 34;
    assert(up_bus_previous().outer == 219 && up_bus_previous().inner == 34);
    session_bus_pid++;
    assert(!up_bus_previous().inner);
    session_bus_pid--;
    up_owners[2]++;
    assert(!up_bus_previous().inner);
    assert(!mkdir("child", 0700));
    bus = listener("bus");
    int other = listener("other"), duplicate = dup(bus), connected[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, connected));
    int regular = open(".", O_RDONLY);
    entry(regular, 1);
    entry(connected[0], 1);
    expect(0);
    entry(bus, 1);
    expect(1);
    denied = 1;
    expect(-1);
    denied = 0;
    mismatch = 1;
    expect(-2);
    mismatch = 2;
    expect(-2);
    mismatch = 0;
    entry(other, 1);
    expect(-2);
    entry(other, 0);
    entry(duplicate, 1);
    expect(-2);
    entry(bus, 0);
    expect(-2);
    close(regular);
    close(connected[0]);
    close(connected[1]);
    close(duplicate);
    close(other);
    close(bus);
    return 0;
}
