/* Descriptor-relative ABI for the PR1.3 store. The parent volume is private to
 * the supervisor. All path components below it are opened without following links. */
#include <dirent.h>
#include "mydocs.h"

/* Called by the outer PID 1 after the session worker has exited. Reaping
 * namespace init also waits for its remaining descendants to go away. */
int store_retire_child(int pid) {
    int status;
    pid_t result;
    do {
        result = waitpid(pid, &status, WNOHANG);
    } while (result < 0 && errno == EINTR);
    if (result)
        return result == pid;
    if (kill(pid, SIGKILL) && errno != ESRCH)
        return 0;
    do {
        result = waitpid(pid, &status, 0);
    } while (result < 0 && errno == EINTR);
    return result == pid;
}

int store_sync_home(void) {
    int fd = open("/home", DIR_FLAGS);
    if (fd < 0)
        return 0;
    int ok = !syncfs(fd);
    return !close(fd) && ok;
}

int store_open(int parent, const char *name, unsigned uid, unsigned mode) {
    int fd = openat(parent, name, DIR_FLAGS);
    if (fd < 0)
        return errno == ENOENT ? -2 : -1;
    struct stat st;
    if (!fstat(fd, &st) && st.st_uid == uid && st.st_gid == uid && (st.st_mode & 07777) == mode)
        return fd;
    close(fd);
    return -1;
}

int store_create(int parent, const char *name, unsigned uid, unsigned mode) {
    if (mkdirat(parent, name, mode))
        return -1;
    int fd = openat(parent, name, DIR_FLAGS);
    if (fd >= 0 && (fchown(fd, uid, uid) || fchmod(fd, mode))) {
        close(fd);
        return -1;
    }
    return fd;
}

int store_file(int parent, const char *name, unsigned uid, int create) {
    int flags = create ? O_WRONLY | O_CREAT | O_EXCL : O_RDONLY;
    int fd = openat(parent, name, flags | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
    struct stat st;
    if (fd >= 0 && (!create || !fchown(fd, uid, uid)) && !fstat(fd, &st) &&
        S_ISREG(st.st_mode) && st.st_nlink == 1 && (st.st_mode & 07777) == 0600 &&
        st.st_uid == uid && st.st_gid == uid)
        return fd;
    if (fd >= 0)
        close(fd);
    return -1;
}

int store_source(const char *name) {
    return open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
}

int store_bind(int fd, const char *dest) {
    char src[48];
    snprintf(src, sizeof src, "/proc/self/fd/%d", fd);
    struct stat st, target;
    return !fstat(fd, &st) && !lstat(dest, &target) && S_ISDIR(target.st_mode) &&
           !mount(src, dest, NULL, MS_BIND, NULL) &&
           !mount(NULL, dest, NULL, MS_BIND | MS_REMOUNT | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL) &&
           !lstat(dest, &target) && st.st_dev == target.st_dev && st.st_ino == target.st_ino;
}

#ifdef PR13_DATA_CLEAN
/* No guest has started. Only this dedicated offline build links the
 * directory iterator and unlink operations used to discard an isolated test. */
void *store_entries(int fd) {
    int copy = dup(fd);
    DIR *dir = copy < 0 ? NULL : fdopendir(copy);
    if (!dir && copy >= 0)
        close(copy);
    return dir;
}

int store_next(DIR *dir, char *name) {
    errno = 0;
    struct dirent *entry = readdir(dir);
    if (!entry)
        return errno ? -1 : 0;
    size_t n = strlen(entry->d_name);
    if (n > 255)
        return -1;
    memcpy(name, entry->d_name, n + 1);
    return 1;
}

int store_subdir(int parent, const char *name) {
    struct stat st;
    if (fstatat(parent, name, &st, AT_SYMLINK_NOFOLLOW))
        return -1;
    return S_ISDIR(st.st_mode) ? openat(parent, name, DIR_FLAGS) : -2;
}

int store_remove(int parent, const char *name, int directory) {
    return unlinkat(parent, name, directory ? AT_REMOVEDIR : 0);
}
#endif

int store_same(const char *outer, const char *inner) {
    struct stat a, b;
    return !lstat(outer, &a) && !lstat(inner, &b) && S_ISDIR(a.st_mode) &&
           a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}

int store_publish(int dir, const char *from, const char *to) {
    return syscall(SYS_renameat2, dir, from, dir, to, RENAME_NOREPLACE);
}
