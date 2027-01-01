/* Only the original session daemon authenticated by bus_ready and
 * up_published can be the parent of a retail activation babysitter. */
#include <limits.h>
#include <stddef.h>

static struct up_owner up_bus_first;
static int up_bus_authenticated;

struct up_owner up_bus_previous(void) {
    if (up_bus_first.inner == up_bus_authenticated &&
        up_bus_authenticated == session_bus_pid && session_bus_pid == up_owners[2])
        return up_bus_first;
    return (struct up_owner){0};
}

extern int up_checked_bus_listener(const char *, size_t);

/* Read only socket metadata. The pinned daemon forks before execve, so
 * its watcher retains the very same listening socket at the same fd. */
static int up_bus_listener_fd(int fd, const struct stat *child, int parent, const char *name) {
    int accepting;
    socklen_t len = sizeof accepting;
    struct stat st;
    if (fstat(fd, &st) || st.st_dev != child->st_dev || st.st_ino != child->st_ino ||
        getsockopt(fd, SOL_SOCKET, SO_ACCEPTCONN, &accepting, &len) || len != sizeof accepting)
        return -1;
    if (!accepting)
        return 0;
    struct sockaddr_un address;
    len = sizeof address;
    if (getsockname(fd, (struct sockaddr *)&address, &len))
        return -1;
    size_t prefix = offsetof(struct sockaddr_un, sun_path);
    if (len <= prefix || len > sizeof address || address.sun_family != AF_UNIX ||
        !up_checked_bus_listener(address.sun_path, len - prefix))
        return -2;
    if (fstatat(parent, name, &st, 0))
        return errno == ENOENT ? -2 : -1;
    return st.st_dev == child->st_dev && st.st_ino == child->st_ino ? 1 : -2;
}

/* Both PIDs are in the worker's inner /proc. Rust calls only for a
 * matching parent/child pair, never for a normal daemon or client.
 * Return 1 for one inherited listener, 0 for none, -2 for extra or
 * different listeners and -1 for incomplete evidence. */
int up_bus_inherited(int parent, int child) {
    int handle = syscall(SYS_pidfd_open, child, 0);
    if (handle < 0)
        return -1;
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/fd", parent);
    int source = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    snprintf(path, sizeof path, "/proc/%d/fd", child);
    DIR *dir = source < 0 ? NULL : opendir(path);
    int result = -1, listener = 0;
    while (dir) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            if (!errno)
                result = listener;
            break;
        }
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, ".."))
            continue;
        struct stat st;
        if (fstatat(dirfd(dir), name, &st, 0))
            break;
        if (!S_ISSOCK(st.st_mode))
            continue;
        char *end;
        long number = strtol(name, &end, 10);
        if (end == name || *end || number < 0 || number > INT_MAX)
            break;
        int fd = syscall(SYS_pidfd_getfd, handle, (int)number, 0);
        if (fd < 0)
            break;
        int kind = up_bus_listener_fd(fd, &st, source, name);
        close(fd);
        if (kind < 0 || (kind && listener)) {
            result = kind < 0 ? kind : -2;
            break;
        }
        listener |= kind;
    }
    if (dir)
        closedir(dir);
    if (source >= 0)
        close(source);
    close(handle);
    return result;
}
