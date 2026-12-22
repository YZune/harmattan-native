/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

static int ramfs_mode;
static int test_ramfs(int dir) {
    (void)dir;
    return ramfs_mode;
}
#define SHARE_TEST_RAMFS test_ramfs
#include "../companion_files.h"

static int root;
static unsigned char data[SHARE_LIST];
static unsigned length;

static int request(unsigned op, const char *name, const char *extra) {
    unsigned n = strlen(name), total = n + strlen(extra);
    assert(total < sizeof data);
    memcpy(data, name, n);
    memcpy(data + n, extra, total - n);
    return share_files(root, op, data, n, total, data, &length);
}

static int call(int dir, unsigned op, const char *path, const void *extra, unsigned extra_n) {
    unsigned n = strlen(path);
    assert(n + extra_n < sizeof data);
    memcpy(data, path, n);
    if (extra_n)
        memcpy(data + n, extra, extra_n);
    return share_files(dir, op, data, n, n + extra_n, data, &length);
}

static void write_file(const char *path, size_t size, int byte) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    assert(fd >= 0);
    unsigned char block[4096];
    memset(block, byte, sizeof block);
    for (size_t done = 0; done < size;) {
        size_t part = size - done < sizeof block ? size - done : sizeof block;
        assert(write(fd, block, part) == (ssize_t)part);
        done += part;
    }
    assert(!close(fd));
}

static void sparse_file(const char *path, uint64_t size) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    assert(fd >= 0);
    assert(!ftruncate(fd, (off_t)size));
    assert(!close(fd));
}

static uint64_t cost(uint64_t size) {
    uint64_t pages = size / SHARE_PAGE + (size % SHARE_PAGE != 0);
    return pages * SHARE_PAGE + SHARE_META;
}

static uint64_t expected_space(uint64_t used, unsigned entries) {
    if (entries >= SHARE_SCAN_ENTRIES || used > SHARE_RAMFS_BUDGET)
        return 0;
    uint64_t left = SHARE_RAMFS_BUDGET - used;
    if (left <= SHARE_META)
        return 0;
    return left - SHARE_META;
}

static void test_legacy_operations(void) {
    assert(share_capacity(110ULL << 30, 0) == UINT32_MAX);
    assert(share_capacity((110ULL << 30) + 1023, 1) == (110U << 20));
    assert(share_capacity(33011, 0) == 33011);
    ramfs_mode = 0;
    assert(!mkdir("MyDocs", 0700));
    root = share_dir(AT_FDCWD, "MyDocs");
    assert(root >= 0);
    assert(!request(SHARE_LS, "", "") && !length);
    assert(!request(SHARE_MKDIR, "Music", "") && request(SHARE_DELETE, "Music", "") == EACCES);
    assert(request(SHARE_RENAME, "Music", "renamed") == EACCES);
    assert(!unlinkat(root, "Music", AT_REMOVEDIR));
    assert(!request(SHARE_MKDIR, "a", ""));
    assert(!request(SHARE_PUT, "a/一", "bytes"));
    assert(request(SHARE_PUT, "a/一", "overwrite") == EEXIST);
    close(root);
    root = share_dir(AT_FDCWD, "MyDocs");
    assert(root >= 0 && !request(SHARE_GET, "a/一", ""));
    assert(length == 5 && !memcmp(data, "bytes", 5));
    assert(!request(SHARE_PUT, "a/b", ""));
    assert(request(SHARE_RENAME, "a/一", "b") == EEXIST);
    assert(request(SHARE_RENAME, "a/一", "../escape") == EINVAL);
    assert(!request(SHARE_RENAME, "a/一", "c"));
    assert(!request(SHARE_GET, "a/c", "") && length == 5 && !memcmp(data, "bytes", 5));
    assert(!request(SHARE_LS, "a", "") && length == 22);
    assert(request(SHARE_DELETE, "a", ""));
    assert(!request(SHARE_DELETE, "a/c", ""));
    assert(!request(SHARE_DELETE, "a/b", ""));
    assert(!request(SHARE_DELETE, "a", ""));
    assert(!symlink("..", "MyDocs/link") && !mkfifo("MyDocs/fifo", 0600));
    assert(!request(SHARE_LS, "", "") && !length);
    assert(request(SHARE_GET, "fifo", "") == EACCES);
    assert(request(SHARE_PUT, "link/escape", "bytes") && access("escape", F_OK));
    const char *bad[] = {"", ".", "..", ".private", "a/../b", "/abs", "a\\b", "a\nb", "link"};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; i++)
        assert(request(SHARE_DELETE, bad[i], ""));
    assert(share_files(root, SHARE_LS, (const unsigned char *)"a\0", 2, 2, data, &length) == EINVAL);
    close(root);
}

static void test_ramfs_accounting(void) {
    ramfs_mode = 1;
    assert(!mkdir("BudgetDocs", 0700));
    root = share_dir(AT_FDCWD, "BudgetDocs");
    assert(root >= 0);
    uint64_t used = SHARE_META;
    unsigned entries = 0;
    assert(share_space(root) == expected_space(used, entries));
    assert(share_space(root) == SHARE_RAMFS_BUDGET - 2 * SHARE_META);
    assert(!mkdir("Outside", 0700));
    sparse_file("Outside/large", 50ULL << 20);
    assert(!mkdir("BudgetDocs/a", 0700));
    assert(!mkdir("BudgetDocs/a/b", 0700));
    assert(!mkdir("BudgetDocs/.hidden", 0700));
    used += 3 * SHARE_META;
    entries += 3;
    write_file("BudgetDocs/a/b/data", 8192, 'd');
    write_file("BudgetDocs/.hidden/.secret", 5000, 's');
    write_file("BudgetDocs/.hiddenfile", 1, 'h');
    used += cost(8192) + cost(5000) + cost(1);
    entries += 3;
    assert(!symlink("../Outside/large", "BudgetDocs/linkfile"));
    assert(!symlink("../Outside", "BudgetDocs/linkdir"));
    used += 2 * SHARE_META;
    entries += 2;
    assert(share_space(root) == expected_space(used, entries));

    unsigned char *payload = malloc(10000);
    assert(payload);
    for (unsigned i = 0; i < 10000; ++i)
        payload[i] = (unsigned char)(i * 17 + 3);
    assert(!call(root, SHARE_PUT, "a/upload.bin", payload, 10000));
    used += cost(10000);
    ++entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(call(root, SHARE_PUT, "a/upload.bin", "other", 5) == EEXIST);
    assert(!call(root, SHARE_GET, "a/upload.bin", NULL, 0));
    assert(length == 10000 && !memcmp(data, payload, 10000));
    assert(share_space(root) == expected_space(used, entries));

    assert(!mkdir("BudgetDocs/z", 0700));
    used += SHARE_META;
    ++entries;
    uint64_t large_cost = SHARE_RAMFS_BUDGET - SHARE_META - used;
    assert(large_cost > SHARE_META);
    sparse_file("BudgetDocs/z/large", large_cost - SHARE_META);
    used += large_cost;
    ++entries;
    assert(share_space(root) == 0);
    assert(expected_space(used, entries) == 0);
    assert(call(root, SHARE_PUT, "a/blocked", "x", 1) == ENOSPC);
    assert(call(root, SHARE_GET, "a/upload.bin", NULL, 0) == 0 &&
           length == 10000 && !memcmp(data, payload, 10000));
    assert(!call(root, SHARE_PUT, "a/empty", NULL, 0));
    used += SHARE_META;
    ++entries;
    assert(share_space(root) == 0);
    assert(call(root, SHARE_PUT, "a/nope", "x", 1) == ENOSPC);
    assert(call(root, SHARE_MKDIR, "a/nope2", NULL, 0) == ENOSPC);
    assert(!call(root, SHARE_DELETE, "a/empty", NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == 0);
    assert(!call(root, SHARE_MKDIR, "a/fits", NULL, 0));
    used += SHARE_META;
    ++entries;
    assert(share_space(root) == 0);
    assert(call(root, SHARE_MKDIR, "a/nope3", NULL, 0) == ENOSPC);
    assert(!unlink("BudgetDocs/z/large"));
    used -= large_cost;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_DELETE, "a/upload.bin", NULL, 0));
    used -= cost(10000);
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_DELETE, "a/fits", NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    free(payload);
    close(root);
}

static void test_limits_and_errors(void) {
    ramfs_mode = 1;
    assert(!mkdir("LimitDocs", 0700));
    root = share_dir(AT_FDCWD, "LimitDocs");
    assert(root >= 0);
    sparse_file("LimitDocs/full", SHARE_RAMFS_BUDGET - 2 * SHARE_META);
    assert(share_space(root) == 0);
    assert(call(root, SHARE_PUT, "zero", NULL, 0) == ENOSPC);
    assert(!unlink("LimitDocs/full"));
    uint64_t used = SHARE_META;
    assert(share_space(root) == expected_space(used, 0));
    sparse_file("LimitDocs/huge", SHARE_RAMFS_TOTAL);
    assert(share_space(root) == 0);
    assert(!unlink("LimitDocs/huge"));
    assert(share_space(root) == expected_space(used, 0));
    close(root);

    assert(!mkdir("UnreadableDocs", 0700));
    assert(!mkdir("UnreadableDocs/locked", 0700));
    assert(!chmod("UnreadableDocs/locked", 0));
    root = share_dir(AT_FDCWD, "UnreadableDocs");
    assert(root >= 0);
    if (geteuid() != 0)
        assert(share_space(root) == 0);
    assert(!chmod("UnreadableDocs/locked", 0700));
    close(root);
}

static void test_depth_and_entry_limits(void) {
    ramfs_mode = 1;
    assert(!mkdir("DepthDocs", 0700));
    root = share_dir(AT_FDCWD, "DepthDocs");
    assert(root >= 0);
    uint64_t used = SHARE_META;
    unsigned entries = 0;
    char path[256] = "";
    for (unsigned level = 1; level <= SHARE_SCAN_DEPTH; ++level) {
        size_t len = strlen(path);
        int n = snprintf(path + len, sizeof path - len, "%sd%u", level == 1 ? "" : "/", level);
        assert(n > 0 && len + (size_t)n < sizeof path);
        assert(!call(root, SHARE_MKDIR, path, NULL, 0));
        used += SHARE_META;
        ++entries;
        assert(share_space(root) == expected_space(used, entries));
    }
    char rel[320];
    int n = snprintf(rel, sizeof rel, "%s/overflow", path);
    assert(n > 0 && (size_t)n < sizeof rel);
    assert(call(root, SHARE_MKDIR, rel, NULL, 0) == ENOSPC);
    struct stat st;
    assert(fstatat(root, rel, &st, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT);
    assert(share_space(root) == expected_space(used, entries));
    assert(share_space(root) > 0);
    char file[320];
    n = snprintf(file, sizeof file, "%s/file", path);
    assert(n > 0 && (size_t)n < sizeof file);
    assert(!call(root, SHARE_PUT, file, "data", 4));
    used += cost(4);
    ++entries;
    assert(call(root, SHARE_GET, file, NULL, 0) == 0 && length == 4 && !memcmp(data, "data", 4));
    assert(share_space(root) == expected_space(used, entries));
    char renamed[320];
    n = snprintf(renamed, sizeof renamed, "%s/renamed", path);
    assert(n > 0 && (size_t)n < sizeof renamed);
    assert(!call(root, SHARE_RENAME, file, "renamed", 7));
    assert(call(root, SHARE_GET, renamed, NULL, 0) == 0 && length == 4 && !memcmp(data, "data", 4));
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_DELETE, renamed, NULL, 0));
    used -= cost(4);
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_DELETE, path, NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_MKDIR, path, NULL, 0));
    used += SHARE_META;
    ++entries;
    assert(share_space(root) == expected_space(used, entries));
    close(root);

    assert(!mkdir("TooDeepDocs", 0700));
    char host[256] = "TooDeepDocs";
    for (unsigned level = 0; level <= SHARE_SCAN_DEPTH; ++level) {
        size_t len = strlen(host);
        int k = snprintf(host + len, sizeof host - len, "/d%u", level);
        assert(k > 0 && len + (size_t)k < sizeof host);
        assert(!mkdir(host, 0700));
    }
    root = share_dir(AT_FDCWD, "TooDeepDocs");
    assert(root >= 0 && share_space(root) == 0);
    close(root);

    assert(!mkdir("CountDocs", 0700));
    root = share_dir(AT_FDCWD, "CountDocs");
    assert(root >= 0);
    char name[32];
    for (unsigned i = 0; i < SHARE_SCAN_ENTRIES; ++i) {
        int k = snprintf(name, sizeof name, "f%04u", i);
        assert(k > 0 && (size_t)k < sizeof name);
        int fd = openat(root, name, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        assert(fd >= 0);
        assert(!close(fd));
    }
    used = SHARE_META + (uint64_t)SHARE_SCAN_ENTRIES * SHARE_META;
    entries = SHARE_SCAN_ENTRIES;
    assert(share_space(root) == 0);
    assert(call(root, SHARE_MKDIR, "extra", NULL, 0) == ENOSPC);
    assert(call(root, SHARE_PUT, "new", NULL, 0) == ENOSPC);
    assert(fstatat(root, "extra", &st, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT);
    assert(fstatat(root, "new", &st, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT);
    assert(share_space(root) == 0);
    assert(!call(root, SHARE_RENAME, "f0000", "g0000", 5));
    assert(call(root, SHARE_GET, "g0000", NULL, 0) == 0 && length == 0);
    assert(share_space(root) == 0);
    assert(!call(root, SHARE_DELETE, "g0000", NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_PUT, "new", NULL, 0));
    used += SHARE_META;
    ++entries;
    assert(share_space(root) == 0);
    assert(call(root, SHARE_MKDIR, "extra", NULL, 0) == ENOSPC);
    assert(!call(root, SHARE_DELETE, "new", NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    assert(!call(root, SHARE_MKDIR, "extra", NULL, 0));
    used += SHARE_META;
    ++entries;
    assert(share_space(root) == 0);
    assert(call(root, SHARE_PUT, "after", NULL, 0) == ENOSPC);
    assert(!call(root, SHARE_DELETE, "extra", NULL, 0));
    used -= SHARE_META;
    --entries;
    assert(share_space(root) == expected_space(used, entries));
    close(root);
}

static void test_non_ramfs_uses_statvfs(void) {
    assert(share_after_reserve(0) == 0);
    assert(share_after_reserve(SHARE_RESERVE) == 0);
    assert(share_after_reserve(SHARE_RESERVE + 12345) == 12345);
    ramfs_mode = 0;
    assert(!mkdir("DiskDocs", 0700));
    assert(!mkdir("DiskDocs/locked", 0700));
    assert(!chmod("DiskDocs/locked", 0));
    root = share_dir(AT_FDCWD, "DiskDocs");
    assert(root >= 0);
    struct statvfs fs;
    assert(!fstatvfs(root, &fs));
    uint64_t raw = fs.f_bavail * (uint64_t)fs.f_frsize;
    uint64_t space = share_space(root);
    if (geteuid() != 0) {
        assert(raw > SHARE_RESERVE);
        assert(space > 0);
        assert(share_capacity(space, 0) <= UINT32_MAX);
    }
    assert(!chmod("DiskDocs/locked", 0700));
    close(root);
}

int main(void) {
    test_legacy_operations();
    test_ramfs_accounting();
    test_limits_and_errors();
    test_depth_and_entry_limits();
    test_non_ramfs_uses_statvfs();
    return 0;
}
