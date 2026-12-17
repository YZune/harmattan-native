/* SPDX-License-Identifier: GPL-2.0-only */
/* MyDocs only. All operations run as the desktop account and resolve one
 * component at a time from an already open MyDocs directory. */
#include <dirent.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>

#define SHARE_LIMIT (48U << 20)
#define SHARE_RESERVE (24U << 20)
#define SHARE_PATH 1024
#define SHARE_LIST  (1U << 20)
enum share_op { SHARE_LS = 1, SHARE_GET, SHARE_PUT, SHARE_MKDIR, SHARE_RENAME, SHARE_DELETE,
                SHARE_PREVIEW, SHARE_SCREEN, SHARE_PHOTOS, SHARE_TRACKS };

static int share_name(const char *name) {
    if (!*name || *name == '.' || strlen(name) > 255)
        return 0;
    for (const unsigned char *p = (const unsigned char *)name; *p; ++p)
        if (*p < 32 || *p == 127 || *p == '/' || *p == '\\')
            return 0;
    return 1;
}

static int share_dir(int dir, const char *name) {
    return openat(dir, name, O_DIRECTORY | O_NOFOLLOW | O_RDONLY | O_CLOEXEC);
}

static int share_rename(int dir, const char *from, const char *to) {
#ifdef __APPLE__
    return renameatx_np(dir, from, dir, to, RENAME_EXCL);
#else
    return syscall(SYS_renameat2, dir, from, dir, to, 1 /* RENAME_NOREPLACE */);
#endif
}

static uint64_t share_space(int dir) {
    struct statvfs fs;
    if (fstatvfs(dir, &fs))
        return 0;
    uint64_t free = fs.f_bavail * (uint64_t)fs.f_frsize;
    return free > SHARE_RESERVE ? free - SHARE_RESERVE : 0;
}

/* Existing clients read bytes from a 32-bit field. New clients explicitly
 * negotiate KiB on persistent volumes, keeping even large disks in range. */
static unsigned share_capacity(uint64_t available, int kib) {
    if (kib)
        available >>= 10;
    return available > UINT32_MAX ? UINT32_MAX : (unsigned)available;
}

/* Each record is kind, name length, size in little endian, then the name.
 * Never expose hidden entries, links, devices, pipes or sockets. */
static int share_list(int dir, unsigned char *out, unsigned *length) {
    DIR *stream = fdopendir(dir);
    if (!stream) {
        close(dir);
        return EIO;
    }
    int result = 0;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(stream);
        if (!entry) {
            result = errno;
            break;
        }
        const char *name = entry->d_name;
        struct stat st;
        if (!share_name(name) || fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW) ||
            !(S_ISDIR(st.st_mode) || (S_ISREG(st.st_mode) && st.st_nlink == 1)))
            continue;
        unsigned n = strlen(name);
        if (*length + 10 + n > SHARE_LIST) {
            result = EFBIG;
            break;
        }
        unsigned char *p = out + *length;
        p[0] = !!S_ISDIR(st.st_mode);
        p[1] = n;
        uint64_t size = p[0] ? 0 : st.st_size;
        memcpy(p + 2, &size, 8);
        memcpy(p + 10, name, n);
        *length += 10 + n;
    }
    closedir(stream);
    return result;
}

static int share_put(int dir, const char *name, const unsigned char *bytes, unsigned n) {
    if (n > SHARE_LIMIT || n > share_space(dir))
        return ENOSPC;
    /* An interrupted upload must not leave a name blocking the next
     * transfer after a reboot. Publish the synced inode without replacing
     * an existing file. Both pinned Linux filesystems support O_TMPFILE. */
#ifdef __linux__
    int fd = openat(dir, ".", O_TMPFILE | O_WRONLY | O_CLOEXEC, 0600);
#else
    const char *pending = ".fajita-incoming";
    int fd = openat(dir, pending, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
#endif
    if (fd < 0)
        return errno;
    int result = 0;
    for (unsigned done = 0; done < n;) {
        ssize_t count = write(fd, bytes + done, n - done);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0) {
            result = count < 0 ? errno : EIO;
            break;
        }
        done += count;
    }
    if (!result && fsync(fd))
        result = errno;
#ifdef __linux__
    char path[48];
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    if (!result && (linkat(AT_FDCWD, path, dir, name, AT_SYMLINK_FOLLOW) || fsync(fd)))
        result = errno;
#endif
    if (close(fd))
        result = EIO;
#ifndef __linux__
    if (!result && share_rename(dir, pending, name))
        result = errno;
    if (result)
        unlinkat(dir, pending, 0);
#endif
    return result;
}

static int share_item(int dir, unsigned op, const char *name, const unsigned char *extra,
                      unsigned n, unsigned char *out, unsigned *length) {
    if (op == SHARE_PUT)
        return share_put(dir, name, extra, n);
    if (op == SHARE_MKDIR)
        return mkdirat(dir, name, 0700) ? errno : 0;
    struct stat st;
    if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW))
        return errno;
    if (!(S_ISDIR(st.st_mode) || (S_ISREG(st.st_mode) && st.st_nlink == 1)))
        return EACCES;
    if (op == SHARE_DELETE)
        return unlinkat(dir, name, S_ISDIR(st.st_mode) ? AT_REMOVEDIR : 0) ? errno : 0;
    if (op == SHARE_RENAME) {
        char dst[256];
        if (!n || n >= sizeof dst || memchr(extra, 0, n))
            return EINVAL;
        memcpy(dst, extra, n);
        dst[n] = 0;
        if (!share_name(dst))
            return EINVAL;
        return share_rename(dir, name, dst) ? errno : 0;
    }
    if (op != SHARE_GET || !S_ISREG(st.st_mode))
        return EINVAL;
    int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return errno;
    int result = EIO;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1) {
        if (st.st_size > SHARE_LIMIT)
            result = EFBIG;
        else if (read(fd, out, st.st_size) == st.st_size) {
            *length = st.st_size;
            result = 0;
        }
    }
    close(fd);
    return result;
}

static int share_files(int root, unsigned op, const unsigned char *data, unsigned path_size,
                       unsigned n, unsigned char *out, unsigned *length) {
    char path[SHARE_PATH + 1];
    *length = 0;
    if (path_size > n || path_size > SHARE_PATH || memchr(data, 0, path_size) ||
        (op != SHARE_PUT && op != SHARE_RENAME && n != path_size))
        return EINVAL;
    memcpy(path, data, path_size);
    path[path_size] = 0;
    int dir = share_dir(root, ".");
    if (dir < 0)
        return errno;
    if (!path_size && op == SHARE_LS)
        return share_list(dir, out, length);
    if ((op == SHARE_RENAME || op == SHARE_DELETE) &&
        (!strcmp(path, "Pictures") || !strcmp(path, "Music"))) {
        close(dir);
        return EACCES;
    }
    char *cursor = path, *part;
    while ((part = strsep(&cursor, "/"))) {
        if (!share_name(part)) {
            close(dir);
            return EINVAL;
        }
        if (!cursor && op != SHARE_LS) {
            int result = share_item(dir, op, part, data + path_size, n - path_size, out, length);
            if (!result && op != SHARE_GET && fsync(dir))
                result = errno;
            close(dir);
            return result;
        }
        int next = share_dir(dir, part);
        close(dir);
        if (next < 0)
            return ENOTDIR;
        dir = next;
    }
    return share_list(dir, out, length);
}
