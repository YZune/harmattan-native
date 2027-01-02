/* Read-only directory checks shared by the survey and paired data mount. */
#ifndef FAJITA_MYDOCS_H
#define FAJITA_MYDOCS_H
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define DATA_NAME ".harmattan-mydocs"
#define DIR_FLAGS (O_RDONLY | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC)

static inline int mydocs_owned(int fd, uid_t owner) {
    struct stat st;
    return fd >= 0 && !fstat(fd, &st) && S_ISDIR(st.st_mode) &&
           st.st_uid == owner && st.st_gid == (owner == geteuid() ? getegid() : owner) && (st.st_mode & 07777) == 0700;
}

static inline int mydocs_directory(int parent, const char *name, uid_t user) {
    int fd = openat(parent, name, DIR_FLAGS);
    if (fd >= 0 && !mydocs_owned(fd, user)) {
        close(fd);
        return -1;
    }
    return fd;
}

static inline int mydocs_signature(int parent, const char *pin) {
    int fd = openat(parent, "format-v1", O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_RDONLY);
    if (fd < 0)
        return 0;
    char data[65];
    struct stat st;
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == geteuid() && st.st_gid == getegid() &&
             (st.st_mode & 07777) == 0600 && st.st_nlink == 1 &&
             read(fd, data, sizeof data) == 64 && !memcmp(data, pin, 64);
    return !close(fd) && ok;
}

static inline int mydocs_open(int volume, const char *pin, uid_t user) {
    int base = mydocs_directory(volume, DATA_NAME, geteuid());
    if (base < 0)
        return -1;
    int docs = mydocs_signature(base, pin) ?
               mydocs_directory(base, "MyDocs", user) : -1;
    const char *folders[] = {"Music", "Pictures", ".wallpapers"};
    int ok = docs >= 0;
    for (unsigned i = 0; ok && i < sizeof folders / sizeof *folders; ++i) {
        int sub = mydocs_directory(docs, folders[i], user);
        ok = sub >= 0;
        if (sub >= 0)
            close(sub);
    }
    close(base);
    if (!ok && docs >= 0) {
        close(docs);
        return -1;
    }
    return docs;
}
#endif
