/* SPDX-License-Identifier: GPL-2.0-only */
/* MyDocs only. All operations run as the desktop account and resolve one
 * component at a time from an already open MyDocs directory. */
#include <dirent.h>
#include <stdint.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>

#define SHARE_LIMIT (48U << 20)
#define SHARE_RESERVE (24U << 20)
#define SHARE_PATH 1024
#define SHARE_LIST  (1U << 20)
/* PR1.3 temporary MyDocs is an independent ramfs mount without block
 * accounting. Only that volume uses a fixed file budget. Count page-rounded
 * file bytes and one metadata page per entry, including hidden and nested
 * entries, without following links or crossing into another filesystem.
 * Cap directories at the scan depth and entries at the scan limit before
 * creating them, so a successful request never leaves the root unscannable.
 * Available bytes are the data budget for the next new file after its
 * metadata page, matching upload admission. */
#define SHARE_RAMFS_TOTAL (96U << 20)
#define SHARE_RAMFS_BUDGET (SHARE_RAMFS_TOTAL - SHARE_RESERVE)
#define SHARE_PAGE 4096U
#define SHARE_META 4096U
#define SHARE_SCAN_DEPTH 16U
#define SHARE_SCAN_ENTRIES 4096U
enum share_op { SHARE_LS = 1, SHARE_GET, SHARE_PUT, SHARE_MKDIR, SHARE_RENAME, SHARE_DELETE,
                SHARE_PREVIEW, SHARE_SCREEN, SHARE_PHOTOS, SHARE_TRACKS };

#if defined(SHARE_TEST_RAMFS)
static int share_ramfs_volume(int dir) {
    return SHARE_TEST_RAMFS(dir);
}
#elif defined(__linux__)
#include <linux/magic.h>
#include <sys/statfs.h>
static int share_ramfs_volume(int dir) {
    struct statfs fs;
    return !fstatfs(dir, &fs) && fs.f_type == RAMFS_MAGIC && fs.f_blocks == 0;
}
#else
static int share_ramfs_volume(int dir) {
    (void)dir;
    return 0;
}
#endif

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

static uint64_t share_after_reserve(uint64_t free) {
    return free > SHARE_RESERVE ? free - SHARE_RESERVE : 0;
}

static uint64_t share_statvfs_space(int dir) {
    struct statvfs fs;
    if (fstatvfs(dir, &fs))
        return 0;
    return share_after_reserve(fs.f_bavail * (uint64_t)fs.f_frsize);
}

static int share_cost(uint64_t size, uint64_t *cost) {
    if (size > SHARE_RAMFS_BUDGET)
        return 0;
    uint64_t bytes = (size + SHARE_PAGE - 1) / SHARE_PAGE * SHARE_PAGE;
    *cost = bytes + SHARE_META;
    return 1;
}

struct share_usage {
    uint64_t used;
    unsigned entries;
};

static int share_scan_dir(int dir, dev_t device, unsigned depth, struct share_usage *usage) {
    if (depth > SHARE_SCAN_DEPTH)
        return 0;
    int scan = share_dir(dir, ".");
    if (scan < 0)
        return 0;
    DIR *stream = fdopendir(scan);
    if (!stream) {
        close(scan);
        return 0;
    }
    int ok = 1;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(stream);
        if (!entry) {
            if (errno)
                ok = 0;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
            continue;
        if (++usage->entries > SHARE_SCAN_ENTRIES) {
            ok = 0;
            break;
        }
        struct stat st;
        if (fstatat(dirfd(stream), entry->d_name, &st, AT_SYMLINK_NOFOLLOW) ||
            st.st_dev != device || (S_ISREG(st.st_mode) && st.st_size < 0)) {
            ok = 0;
            break;
        }
        uint64_t cost;
        uint64_t size = S_ISREG(st.st_mode) ? (uint64_t)st.st_size : 0;
        if (!share_cost(size, &cost) || cost > SHARE_RAMFS_BUDGET - usage->used) {
            ok = 0;
            break;
        }
        usage->used += cost;
        if (S_ISDIR(st.st_mode)) {
            int child = share_dir(dirfd(stream), entry->d_name);
            if (child < 0) {
                ok = 0;
                break;
            }
            struct stat child_st;
            if (fstat(child, &child_st) || !S_ISDIR(child_st.st_mode) ||
                child_st.st_dev != device || !share_ramfs_volume(child)) {
                close(child);
                ok = 0;
                break;
            }
            int more = share_scan_dir(child, device, depth + 1, usage);
            close(child);
            if (!more) {
                ok = 0;
                break;
            }
        }
    }
    closedir(stream);
    return ok;
}

static int share_ramfs_usage(int root, struct share_usage *usage) {
    struct stat st;
    usage->used = SHARE_META;
    usage->entries = 0;
    if (fstat(root, &st) || !S_ISDIR(st.st_mode) || usage->used > SHARE_RAMFS_BUDGET)
        return 0;
    return share_scan_dir(root, st.st_dev, 0, usage);
}

static uint64_t share_ramfs_space(int root) {
    struct share_usage usage;
    if (!share_ramfs_usage(root, &usage) || usage.entries >= SHARE_SCAN_ENTRIES)
        return 0;
    uint64_t left = SHARE_RAMFS_BUDGET - usage.used;
    if (left <= SHARE_META)
        return 0;
    return left - SHARE_META;
}

static inline uint64_t share_space_for(int root, int dir) {
    if (share_ramfs_volume(root))
        return share_ramfs_space(root);
    return share_statvfs_space(dir);
}

static inline uint64_t share_space(int dir) {
    return share_space_for(dir, dir);
}

static int share_ramfs_admit(int root, uint64_t size) {
    struct share_usage usage;
    uint64_t cost;
    if (size > SHARE_LIMIT || !share_ramfs_usage(root, &usage) ||
        usage.entries >= SHARE_SCAN_ENTRIES ||
        !share_cost(size, &cost) || cost > SHARE_RAMFS_BUDGET - usage.used)
        return 0;
    return 1;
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

static int share_put(int root, int dir, const char *name, const unsigned char *bytes, unsigned n) {
    if (n > SHARE_LIMIT)
        return ENOSPC;
    if (share_ramfs_volume(root)) {
        struct stat st;
        if (!fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW))
            return EEXIST;
        if (errno != ENOENT)
            return errno;
        if (!share_ramfs_admit(root, n))
            return ENOSPC;
    } else if (n > share_statvfs_space(dir)) {
        return ENOSPC;
    }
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

static int share_item(int root, int dir, unsigned depth, unsigned op, const char *name,
                      const unsigned char *extra, unsigned n, unsigned char *out, unsigned *length) {
    if (op == SHARE_PUT)
        return share_put(root, dir, name, extra, n);
    if (op == SHARE_MKDIR) {
        if (share_ramfs_volume(root)) {
            struct stat st;
            if (!fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW))
                return EEXIST;
            if (errno != ENOENT)
                return errno;
            if (depth >= SHARE_SCAN_DEPTH || !share_ramfs_admit(root, 0))
                return ENOSPC;
        }
        return mkdirat(dir, name, 0700) ? errno : 0;
    }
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
    unsigned depth = 0;
    while ((part = strsep(&cursor, "/"))) {
        if (!share_name(part)) {
            close(dir);
            return EINVAL;
        }
        if (!cursor && op != SHARE_LS) {
            int result = share_item(root, dir, depth, op, part, data + path_size,
                                    n - path_size, out, length);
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
        ++depth;
    }
    return share_list(dir, out, length);
}
