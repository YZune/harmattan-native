/* No real device access. Check the exact node and the ARM32 event ABI. */
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define UI_CHECK 1
#define EV_KEY 1
#define EV_SYN 0
#define SYN_REPORT 0

static struct stat node = {.st_mode = S_IFIFO | 0640, .st_uid = 0, .st_gid = 1000};
static int writes, closes;

static int test_open(const char *name, int flags) {
#ifdef EXPECT_PRIVATE_KEYS
    assert(!strcmp(name, "/proc/1/root/dev/.qmkeyd/gpio-keys"));
#elif defined(PR13_UPSTART)
    assert(!strcmp(name, "/proc/1/root/dev/input/gpio-keys"));
#else
    assert(!strcmp(name, "/dev/input/gpio-keys"));
#endif
    assert(flags == (O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC));
    return 9;
}

static int test_stat(int fd, struct stat *st) {
    assert(fd == 9);
    *st = node;
    return 0;
}

static ssize_t test_write(int fd, const void *buf, size_t size) {
    const uint32_t expected[] = {42, 3000, 114u << 16 | 1u, 1, 42, 3000, 0, 0};
    assert(fd == 9 && size == sizeof expected && !memcmp(buf, expected, size));
    writes++;
    return size;
}

static int test_close(int fd) {
    assert(fd == 9);
    closes++;
    return 0;
}

#define open test_open
#define fstat test_stat
#define write test_write
#define close test_close
#include "../volume_keys.h"

int main(void) {
    assert(replay_volume_key(42, 3000, 114, 1));
    node.st_mode = S_IFCHR | 0640;
    assert(!replay_volume_key(42, 3000, 114, 1));
    node.st_mode = S_IFIFO | 0660;
    assert(!replay_volume_key(42, 3000, 114, 1));
    node.st_mode = S_IFIFO | 0640;
    node.st_uid = 1000;
    assert(!replay_volume_key(42, 3000, 114, 1));
    node.st_uid = node.st_gid = 0;
    assert(!replay_volume_key(42, 3000, 114, 1));
    node.st_gid = 1000;
    node.st_mode |= S_ISGID;
    assert(!replay_volume_key(42, 3000, 114, 1));
    assert(writes == 1 && closes == 6);
    return 0;
}
