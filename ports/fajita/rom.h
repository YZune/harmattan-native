/* Same fixed envelope for the no-USB candidate and the RAM rehearsal.
 * All lengths, names and the digest come from the boot image. Never
 * interpret a header from an existing filesystem as a list of paths. */
#ifndef FAJITA_ROM_H
#define FAJITA_ROM_H
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "pack_limits.h"

#define ROM_SYSTEM "system_b"
#define ROM_SIZE 2998927360ULL
enum { ROM_PAGE = 4096 };

static inline int rom_header(const unsigned char *header, unsigned length, const char *digest) {
    unsigned char expected[ROM_PAGE] = {0};
    if (!length || length > DESKTOP_WIRE || strlen(digest) != 64 ||
        strspn(digest, "0123456789abcdef") != 64)
        return 0;
    int n = snprintf((char *)expected, sizeof expected, "HARMATTAN-6T/1 %s %llu %u %s\n",
                     ROM_SYSTEM, ROM_SIZE, length, digest);
    return n > 0 && n < ROM_PAGE && !memcmp(expected, header, ROM_PAGE);
}

static inline int rom_slot(const char *cmdline) {
    const char key[] = "androidboot.slot_suffix=";
#ifdef WITH_RESIDENT
    const char expected[] = "_a";
#else
    const char expected[] = "_b";
#endif
    int found = 0;
    while (*cmdline) {
        cmdline += strspn(cmdline, " \t");
        size_t n = strcspn(cmdline, " \t");
        if (!strncmp(cmdline, key, sizeof key - 1)) {
            if (found || n != sizeof key + 1 || strncmp(cmdline + sizeof key - 1, expected, 2))
                return 0;
            found = 1;
        } else if (!strncmp(cmdline, "androidboot.slot=", 17)) {
            return 0;
        }
        cmdline += n;
    }
    return found;
}

static inline unsigned rom_padding(unsigned length) {
    return (ROM_PAGE - length % ROM_PAGE) % ROM_PAGE;
}

#ifdef WITH_STANDALONE
#include "sysread.h"
#include "partitions.h"

static int open_system(void) {
    char line[4096], devices[1][8] = {{0}};
    const char *const labels[] = {ROM_SYSTEM};
    if (get("/proc/cmdline", line, sizeof line) || strlen(line) >= sizeof line - 1 ||
        !rom_slot(line) || !find_partitions(labels, 1, devices) || !devices[0][0])
        return -1;
    uint64_t size;
    int fd = open_partition(devices[0], &size);
    if (fd >= 0 && size != ROM_SIZE) {
        close(fd);
        return -1;
    }
#ifdef SECOND_SYSTEM_BANK
#ifndef WITH_RESIDENT
#error A second bank requires the original resident A desktop
#endif
    if (fd >= 0 && lseek(fd, SYSTEM_BANK_BYTES, SEEK_SET) != SYSTEM_BANK_BYTES) {
        close(fd);
        return -1;
    }
    dprintf(1, "ROM bank=1\n");
#endif
    return fd;
}
#endif
#endif
