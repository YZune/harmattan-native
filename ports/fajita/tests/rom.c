/* Exercise the standalone selection path with simulated system calls. No
 * real /proc, block device, USB or filesystem access. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include "../partitions.h"

static const char *cmdline;
static uint64_t bytes;
static int probes, opens, closes, match;

static int open_line(const char *path, int flags) {
    assert(!strcmp(path, "/proc/cmdline") && flags == (O_RDONLY | O_CLOEXEC));
    return cmdline ? 31 : -1;
}

static ssize_t read_line(int fd, void *buf, size_t length) {
    assert(fd == 31 && length == 4095);
    if (length > strlen(cmdline))
        length = strlen(cmdline);
    memcpy(buf, cmdline, length);
    return length;
}

static int close_test(int fd) {
    assert(fd == 31 || fd == 32);
    closes += fd == 32;
    return 0;
}

static int find_partitions(const char *const names[], int count, char devices[][8]) {
    probes++;
    assert(count == 1 && !strcmp(names[0], "system_b") && !devices[0][0]);
    if (match)
        strcpy(devices[0], "sdc12");
    return match >= 0;
}

static int open_partition(const char *name, uint64_t *size) {
    opens++;
    assert(!strcmp(name, "sdc12"));
    *size = bytes;
    return bytes ? 32 : -1;
}

#define WITH_STANDALONE 1
#ifdef SECOND_SYSTEM_BANK
#define WITH_RESIDENT 1
static int seeks, fail_seek;
static off_t seek_test(int fd, off_t offset, int whence) {
    assert(fd == 32 && whence == SEEK_SET && offset == (128 << 20));
    seeks++;
    return fail_seek ? 0 : offset;
}
#define lseek seek_test
#endif
#define open open_line
#define read read_line
#define close close_test
#include "../rom.h"
#undef close
#undef read
#undef open

static void test_standalone(void) {
    assert(open_system() < 0);
#ifdef SECOND_SYSTEM_BANK
    cmdline = "quiet androidboot.slot_suffix=_b\n";
#else
    cmdline = "quiet androidboot.slot_suffix=_a\n";
#endif
    assert(open_system() < 0);
    cmdline = "androidboot.slot_suffix=_b androidboot.slot_suffix=_a\n";
    assert(open_system() < 0);
    char long_line[4200];
    memset(long_line, ' ', sizeof long_line);
    memcpy(long_line, "androidboot.slot_suffix=_b", sizeof("androidboot.slot_suffix=_b")-1);
    long_line[sizeof long_line-1] = 0;
    cmdline = long_line;
    assert(open_system() < 0 && !probes);
#ifdef SECOND_SYSTEM_BANK
    cmdline = "quiet androidboot.slot_suffix=_a ro\n";
#else
    cmdline = "quiet androidboot.slot_suffix=_b ro\n";
#endif
    assert(open_system() < 0 && !opens);
    match = -1; /* ambiguous */
    assert(open_system() < 0 && !opens);
    match = 1;
    assert(open_system() < 0 && opens == 1 && !closes);
    bytes = ROM_SIZE + 512;
    assert(open_system() < 0 && closes == 1);
    bytes = ROM_SIZE - 512;
    assert(open_system() < 0 && closes == 2);
    bytes = ROM_SIZE;
    assert(open_system() == 32 && closes == 2);
#ifdef SECOND_SYSTEM_BANK
    assert(seeks == 1);
    fail_seek = 1;
    assert(open_system() < 0 && closes == 3 && seeks == 2);
#endif
    cmdline = NULL;
}

int main(void) {
    test_standalone();
#ifdef SECOND_SYSTEM_BANK
    assert(rom_slot("androidboot.slot_suffix=_a"));
    assert(!rom_slot("androidboot.slot_suffix=_b"));
#else
    assert(rom_slot("androidboot.slot_suffix=_b"));
    assert(rom_slot("foo=before \tandroidboot.slot_suffix=_b bar=after  "));
    assert(!rom_slot("foo=androidboot.slot_suffix=_b"));
    assert(!rom_slot("androidboot.slot_suffix=_bb"));
    assert(!rom_slot("androidboot.slot_suffix=_a"));
#endif
    assert(!rom_slot("androidboot.slot_suffix=b"));
    assert(!rom_slot("androidboot.slot_suffix=_b androidboot.slot_suffix=_a"));
    assert(!rom_slot("androidboot.slot_suffix=_b androidboot.slot_suffix=_b"));
    assert(!rom_slot("androidboot.slot=a androidboot.slot_suffix=_b"));
    assert(!rom_slot("ro quiet"));
    assert(rom_padding(4096) == 0 && rom_padding(1) == 4095 && rom_padding(8191) == 1);
    char digest[] = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    unsigned char header[ROM_PAGE] = {0};
    snprintf((char *)header, sizeof header, "HARMATTAN-6T/1 system_b 2998927360 4000 %s\n", digest);
    assert(rom_header(header, 4000, digest));
    assert(!rom_header(header, 4001, digest));
    assert(!rom_header(header, 4000, ""));
    unsigned char large[ROM_PAGE] = {0};
    snprintf((char *)large, sizeof large, "HARMATTAN-6T/1 system_b 2998927360 %u %s\n", DESKTOP_WIRE, digest);
    assert(rom_header(large, DESKTOP_WIRE, digest));
    snprintf((char *)large, sizeof large, "HARMATTAN-6T/1 system_b 2998927360 %u %s\n", DESKTOP_WIRE+1, digest);
    assert(!rom_header(large, DESKTOP_WIRE+1, digest));
    for (unsigned i = 0; i < ROM_PAGE; ++i) {
        header[i] ^= 1;
        assert(!rom_header(header, 4000, digest));
        header[i] ^= 1;
    }
}
