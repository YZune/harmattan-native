/* SPDX-License-Identifier: GPL-2.0-only */
/* Synthetic parent only. Exercise the read-only survey as an ordinary user. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include "../mydocs.h"
#include "../companion_files.h"

int main(void) {
    int volume = open(".", DIR_FLAGS);
    assert(volume >= 0);
    assert(share_capacity(8ULL << 30) == UINT32_MAX);
    char pin[65], other[65];
    memset(pin, 'a', 64);
    memset(other, 'b', 64);
    pin[64] = other[64] = 0;
    uid_t user = geteuid();
    assert(mydocs_open(volume, pin, user) == -1);
    assert(!mkdirat(volume, "untouched", 0700));
    assert(!symlinkat("untouched", volume, DATA_NAME));
    assert(mydocs_open(volume, pin, user) == -1);
    assert(!unlinkat(volume, DATA_NAME, 0));
    assert(!mkdirat(volume, DATA_NAME, 0700));
    int tag = openat(volume, DATA_NAME "/format-v1", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(tag >= 0 && write(tag, pin, 64) == 64 && !close(tag));
    assert(!mkdirat(volume, DATA_NAME "/MyDocs", 0700));
    assert(!mkdirat(volume, DATA_NAME "/MyDocs/Pictures", 0700));
    assert(!mkdirat(volume, DATA_NAME "/MyDocs/Music", 0700));
    assert(mydocs_open(volume, pin, user) == -1);
    assert(!mkdirat(volume, DATA_NAME "/MyDocs/.wallpapers", 0700));
    int docs = mydocs_open(volume, pin, user);
    assert(docs >= 0);
    unsigned char payload[] = "media";
    const char *paths[] = {"Pictures/photo.jpg", "Music/song.mp3"};
    for (unsigned i = 0; i < 2; ++i) {
        unsigned char buf[128];
        unsigned size, n = strlen(paths[i]);
        memcpy(buf, paths[i], n);
        memcpy(buf+n, payload, sizeof payload);
        assert(!share_files(docs, SHARE_PUT, buf, n, n+sizeof payload, buf, &size));
    }
    close(docs);
    close(volume);
    volume = open(".", DIR_FLAGS);
    assert(mydocs_open(volume, other, user) == -1);
    docs = mydocs_open(volume, pin, user);
    assert(docs >= 0);
    for (unsigned i = 0; i < 2; ++i) {
        unsigned char buf[128];
        unsigned size, n = strlen(paths[i]);
        assert(!share_files(docs, SHARE_GET, (const unsigned char *)paths[i], n, n, buf, &size));
        assert(size == sizeof payload && !memcmp(buf, payload, sizeof payload));
    }
    assert(!renameat(docs, "Music", docs, "Saved"));
    assert(!symlinkat("Saved", docs, "Music"));
    assert(mydocs_open(volume, pin, user) == -1);
    assert(!unlinkat(docs, "Music", 0));
    assert(!renameat(docs, "Saved", docs, "Music"));
    assert(!fchmod(docs, 0755));
    assert(mydocs_open(volume, pin, user) == -1);
    assert(!fchmod(docs, 0700));
    assert(!unlinkat(volume, DATA_NAME "/format-v1", 0));
    assert(mydocs_open(volume, pin, user) == -1);
    close(docs);
    close(volume);
}
