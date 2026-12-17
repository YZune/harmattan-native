/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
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

int main(void) {
    assert(share_capacity(110ULL << 30, 0) == UINT32_MAX);
    assert(share_capacity((110ULL << 30) + 1023, 1) == (110U << 20));
    assert(share_capacity(33011, 0) == 33011);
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
    return 0;
}
