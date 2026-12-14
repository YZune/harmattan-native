/* Simulate a prewarmed booster and two workers on hosts without Linux affinity. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>

typedef unsigned cpu_set_t;
#define CPU_ZERO(s) (*(s) = 0)
#define CPU_SET(i, s) (*(s) |= 1u << (i))
#define CPU_ISSET(i, s) (*(s) & (1u << (i)))
#define CPU_EQUAL(x, y) (*(x) == *(y))

typedef int DIR;
struct dirent { const char *d_name; };
static DIR cursor;
static cpu_set_t masks[] = {0xff, 0x30, 0x10};
static int writes, read_error, write_error, list_error;

static pid_t getpid(void) { return 41; }
static DIR *opendir(const char *path) {
    (void)path;
    cursor = 0;
    return &cursor;
}
static struct dirent *readdir(DIR *dir) {
    static struct dirent entries[] = {{ "." }, { "41" }, { "42" }, { "43" }};
    if (*dir < 4)
        return &entries[(*dir)++];
    errno = list_error;
    return NULL;
}
static int closedir(DIR *dir) { return dir != &cursor; }

static int sched_getaffinity(pid_t tid, size_t size, cpu_set_t *mask) {
    assert(tid >= 41 && tid <= 43 && size == sizeof *mask);
    if (tid == 42 && read_error) {
        errno = read_error;
        return -1;
    }
    *mask = masks[tid-41];
    return 0;
}
static int sched_setaffinity(pid_t tid, size_t size, const cpu_set_t *mask) {
    assert(tid >= 41 && tid <= 43 && size == sizeof *mask);
    assert((*mask & masks[tid-41]) == *mask);
    if (write_error) {
        errno = write_error;
        return -1;
    }
    masks[tid-41] = *mask;
    ++writes;
    return 0;
}

#include "../phone_threads.h"

int main(void) {
    assert(!phone_threads(42, 4, 1));
    assert(!phone_threads(41, 8, 1));
    assert(!phone_threads(41, 4, 0) && !writes);
    write_error = EPERM;
    assert(!phone_threads(41, 4, 1));
    write_error = 0;
    assert(phone_threads(41, 4, 1) == 3 && writes == 2);
    assert(phone_threads(41, 4, 0) == 3 && writes == 2);
    read_error = ESRCH;
    assert(phone_threads(41, 4, 0) == 2);
    read_error = EIO;
    assert(!phone_threads(41, 4, 0));
    read_error = 0;
    list_error = EIO;
    assert(!phone_threads(41, 4, 0));
    list_error = 0;
    masks[1] = 0x20;
    assert(!phone_threads(41, 4, 0));
    assert(!phone_threads(41, 4, 1) && writes == 2);
}
