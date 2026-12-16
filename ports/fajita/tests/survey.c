#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "../survey.h"

int main(void) {
    FILE *file = tmpfile();
    assert(file);
    int fd = fileno(file);
    assert(!probe_format(fd, "userdata"));
    assert(!probe_format(fd, "modemst1"));
    assert(!strcmp(probe_format(-1, "misc"), "unprobed"));
    assert(!strcmp(probe_format(-1, "super"), "unprobed"));
    assert(!ftruncate(fd, 4096));
    assert(!strcmp(probe_format(fd, "boot_a"), "unknown"));
    assert(pwrite(fd, "ANDROID!", 8, 0) == 8);
    assert(!strcmp(probe_format(fd, "boot_b"), "android"));
    assert(!strcmp(probe_format(fd, "userdata"), "unknown"));
    assert(pwrite(fd, "AVB0", 4, 0) == 4);
    assert(!strcmp(probe_format(fd, "vbmeta_a"), "avb"));
    assert(pwrite(fd, "\xd7\xb7\xab\x1e", 4, 0) == 4);
    assert(!strcmp(probe_format(fd, "dtbo_b"), "dtbo"));
    assert(pwrite(fd, "\x53\xef", 2, 1080) == 2);
    assert(!strcmp(probe_format(fd, "system_a"), "ext"));
    const char id[] = "HARMATTAN-6T/1 system_b 2998927360 ";
    assert(pwrite(fd, id, sizeof id, 0) == sizeof id);
    assert(!strcmp(probe_format(fd, "system_b"), "harmattan"));
    assert(!strcmp(probe_format(fd, "system_a"), "ext"));
    assert(pwrite(fd, "\xe2\xe1\xf5\xe0", 4, 1024) == 4);
    assert(!strcmp(probe_format(fd, "vendor_a"), "erofs"));
    assert(pwrite(fd, "\x10\x20\xf5\xf2", 4, 1024) == 4);
    assert(!strcmp(probe_format(fd, "userdata"), "f2fs"));
    assert(!probe_format(fd, "userdata_a"));
    fclose(file);
}
