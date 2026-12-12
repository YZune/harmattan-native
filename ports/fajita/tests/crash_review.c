/* Simulated pstore mount. All data comes from an isolated temporary directory. */
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#include <assert.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>

#ifndef __linux__
#define MS_RDONLY MNT_RDONLY
#define MS_NOSUID MNT_NOSUID
#define MS_NODEV MNT_NODEV
#define MS_NOEXEC MNT_NOEXEC
#define MS_NOATIME MNT_NOATIME
#define MNT_DETACH 2
#endif

static int mount_test(const char *name, const char *dir, const char *type, unsigned flags, void *data) {
    assert(!strcmp(name, "pstore") && !strcmp(type, "pstore") && !strcmp(dir, "/tmp/ramoops"));
    assert(flags == (MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_NOATIME) && !data);
    return 0;
}
static int detach(const char *dir, int flags) {
    assert(!strcmp(dir, "/tmp/ramoops") && flags == MNT_DETACH);
    return 0;
}
static int test_dir(const char *path, int flags) {
    assert(!strcmp(path, "/tmp/ramoops") && flags == (O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
    return open(".", flags);
}
static int test_file(int fd, const char *name, int flags) {
    assert(flags == (O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    assert(!strchr(name, '/') && (!strcmp(name, "console-ramoops-0") || !strncmp(name, "dmesg-ramoops-", 14)));
    return openat(fd, name, flags);
}
#define REVIEW_UTC "1700000000"
#define say printf
#define open test_dir
#define openat test_file
#define mkdir(dir, mode) 0
#define mount mount_test
#define umount2 detach
#define reboot_loader() assert(0)
#include "../crash_review.h"

int main(void) {
    review_crash();
    return 0;
}
