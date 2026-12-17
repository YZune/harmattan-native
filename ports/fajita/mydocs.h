/* The parent is root-only and stays outside the bind mount. Never adopt
 * an existing Android directory or repair its owner, mode or contents. */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/syscall.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define DATA_NAME ".harmattan-mydocs"
#define DIR_FLAGS (O_RDONLY | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC)
#define MYDOCS_PATH "/home/user/MyDocs"

static inline int mydocs_publish(int dir, const char *from, const char *to) {
#ifdef __APPLE__
    return renameatx_np(dir, from, dir, to, RENAME_EXCL);
#else
    return syscall(SYS_renameat2, dir, from, dir, to, 1 /* RENAME_NOREPLACE */);
#endif
}

static inline int mydocs_owned(int fd, uid_t owner) {
    struct stat st;
    return fd >= 0 && !fstat(fd, &st) && S_ISDIR(st.st_mode) &&
           st.st_uid == owner && st.st_gid == (owner == geteuid() ? getegid() : owner) && (st.st_mode & 07777) == 0700;
}

static inline int mydocs_directory(int parent, const char *name, uid_t user, int create) {
    if (create && mkdirat(parent, name, 0700))
        return -1;
    int fd = openat(parent, name, DIR_FLAGS);
    if (fd >= 0 && ((create && user != geteuid() && fchown(fd, user, user)) || !mydocs_owned(fd, user))) {
        close(fd);
        return -1;
    }
    return fd;
}

static inline int mydocs_signature(int parent, const char *pin, int create) {
    int fd = openat(parent, "format-v1", O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK |
                    (create ? O_CREAT | O_EXCL | O_WRONLY : O_RDONLY), 0600);
    if (fd < 0)
        return 0;
    char data[65];
    struct stat st;
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == geteuid() && st.st_gid == getegid() &&
             (st.st_mode & 07777) == 0600 && st.st_nlink == 1 &&
             (create ? (write(fd, pin, 64) == 64 && !fsync(fd)) :
                       (read(fd, data, sizeof data) == 64 && !memcmp(data, pin, 64)));
    return !close(fd) && ok;
}

/* Publish the complete directory once. Interrupted provisioning leaves an
 * unexposed staging directory and requires inspection, never a silent reset. */
static inline int mydocs_open(int volume, const char *pin, uid_t user, int allow_new) {
    struct stat st;
    int create = fstatat(volume, DATA_NAME, &st, AT_SYMLINK_NOFOLLOW);
    if (create && (!allow_new || errno != ENOENT))
        return -1;
    const char *stage = DATA_NAME ".new";
    int base = mydocs_directory(volume, create ? stage : DATA_NAME, geteuid(), create);
    if (base < 0)
        return -1;
    int docs = mydocs_signature(base, pin, create) ?
               mydocs_directory(base, "MyDocs", user, create) : -1;
    const char *folders[] = {"Music", "Pictures", ".wallpapers"};
    int ok = docs >= 0;
    for (unsigned i = 0; ok && i < sizeof folders / sizeof *folders; ++i) {
        int sub = mydocs_directory(docs, folders[i], user, create);
        ok = sub >= 0 && (!create || !fsync(sub));
        if (sub >= 0)
            close(sub);
    }
    if (ok && create)
        ok = !fsync(docs) && !fsync(base) && !mydocs_publish(volume, stage, DATA_NAME) && !fsync(volume);
    close(base);
    if (!ok && docs >= 0) {
        close(docs);
        return -1;
    }
    return docs;
}
