/* Test on a sparse, regular file. Never open a device. */
#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <stdio.h>
#include "../slot_plan.h"

#if defined(UPGRADE_BANK) && UPGRADE_BANK >= 2
int main(void) {
    const unsigned expected = UPGRADE_BANK == 2 ? 256u << 20 : 896u << 20;
    assert(SYSTEM_BASE == expected);
    assert(valid_extent(BOOT_BYTES, 0));
    assert(!valid_extent(BOOT_BYTES + GPT_PAGE, 0));
    assert(!valid_extent(MAX_PAYLOAD, 0));
    assert(valid_extent(MAX_PAYLOAD, expected));
    assert(!valid_extent(MAX_PAYLOAD, RETAIL_OFFSET(5-UPGRADE_BANK)));
    assert(!valid_extent(MAX_PAYLOAD, SYSTEM_BANK_BYTES));
    assert(!valid_extent(SYSTEM_BANK_BYTES, expected));
    assert(!valid_extent(MAX_PAYLOAD+GPT_PAGE, expected));
    assert(!valid_extent(MAX_PAYLOAD-1, expected));
    return 0;
}
#else
int main(int argc, char **argv) {
    assert(argc == 2);
    struct stat st;
    assert(!lstat(argv[1], &st) && S_ISREG(st.st_mode) && st.st_size == (256LL << 20));
    int fd = open(argv[1], O_RDWR | O_NOFOLLOW);
    struct boot_gpt before, after, parsed;
    assert(fd >= 0 && !gpt_load(fd, st.st_size, GPT_PAGE, &before));
    int retries = slot_attempts(gpt_entry(&before, 10)[GPT_ATTR]);
    assert(paired_slots(&before, retries, 0));
    after = before;
    assert(!accept_a(&after, retries-1));
    assert(!accept_a(&after, 0));
    assert(!memcmp(&before, &after, sizeof after));
    assert(accept_a(&after, retries));
    assert(!accept_a(&after, retries));
    assert(!change_success_copy(fd, &before, &after, 2));
    struct boot_gpt wrong = after;
    gpt_entry(&wrong, 38)[GPT_ATTR] |= SLOT_SUCCESS;
    assert(!change_success_copy(fd, &before, &wrong, 1));
    assert(change_success_copy(fd, &before, &after, 1));
    assert(!change_success_copy(fd, &before, &after, 1));
    assert(gpt_load(fd, st.st_size, GPT_PAGE, &parsed) == 7);
    assert(change_success_copy(fd, &before, &after, 0));
    assert(!gpt_load(fd, st.st_size, GPT_PAGE, &parsed));
    assert(!memcmp(&after, &parsed, sizeof parsed));
    assert(paired_slots(&parsed, retries, 1));
    slot_attr(&after, gpt_entry(&before, 10)[GPT_ATTR]);
    assert(!memcmp(&before, &after, sizeof before));
    assert(!close(fd));

    FILE *file = tmpfile();
    assert(file);
    assert(SYSTEM_BASE == 0 && valid_extent(BOOT_BYTES, 0));
    assert(!valid_extent(SYSTEM_BANK_BYTES, 0) && valid_extent(MAX_PAYLOAD, 0));
    assert(!valid_extent(MAX_PAYLOAD, RETAIL_OFFSET(2)));
    static unsigned char buf[BOOT_BYTES];
    unsigned char tail[256];
    memset(buf, 0xa5, sizeof buf);
    memset(tail, 0xde, sizeof tail);
    fd = fileno(file);
    assert(pwrite(fd, tail, sizeof tail, sizeof buf) == sizeof tail);
    assert(!write_extent(fd, NULL, sizeof buf, 0) && !write_extent(fd, buf, 0, 0));
    assert(!write_extent(fd, buf, sizeof buf-1, 0));
    assert(!write_extent(fd, buf, MAX_PAYLOAD+4096, 0));
    assert(write_extent(fd, buf, sizeof buf, 0) && equal_extent(fd, buf, sizeof buf, 0));
    buf[1048576] ^= 1;
    assert(!equal_extent(fd, buf, sizeof buf, 0));
    memset(buf, 0, sizeof buf);
    assert(write_extent(fd, buf, sizeof buf, 0) && equal_extent(fd, buf, sizeof buf, 0));
    assert(pread(fd, buf, sizeof tail, sizeof buf) == sizeof tail && !memcmp(buf, tail, sizeof tail));
    assert(!write_extent(fd, buf, sizeof buf, GPT_PAGE));
    assert(!equal_extent(fd, buf, sizeof buf, GPT_PAGE));
    assert(!write_extent(fd, buf, sizeof buf, SYSTEM_BANK_BYTES));
    assert(!equal_extent(fd, buf, sizeof buf, SYSTEM_BANK_BYTES));
    assert(!fclose(file));
    return 0;
}
#endif
