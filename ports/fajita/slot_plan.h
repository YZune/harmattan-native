/* Disk-independent constraints for the paired A-only transaction.
 * Keep the existing partition geometry, priority, retries and active bits.
 * Only the successful bit for boot_a is eligible to change. */
#ifndef FAJITA_SLOT_PLAN_H
#define FAJITA_SLOT_PLAN_H
#include "boot_gpt.h"
#include "pack_limits.h"

#define REHEARSE 1
#define SYSTEM_PAYLOAD 2
#define BOOT_PAYLOAD 3
#define ACCEPT_A 4
#define RESTORE_BOOT 5
#define RESTORE_SYSTEM 6

enum { BOOT_BYTES = 67108864 };
#if defined(UPGRADE_BANK) && UPGRADE_BANK >= 2
enum { MAX_PAYLOAD = RETAIL_BANK_BYTES, SYSTEM_BASE = RETAIL_OFFSET(UPGRADE_BANK) };
#else
enum { MAX_PAYLOAD = SYSTEM_BANK_BYTES };
#endif
#define SYSTEM_BYTES 2998927360ULL
struct install_plan {
    uint32_t length;
    char table[65], old_boot[65], old_system[65], old_prefix[65];
    char new_boot[65], new_system[65], new_prefix[65];
    unsigned char flags;
#ifdef UPGRADE_BANK
    uint32_t bank;
#endif
};

static inline int slot_attempts(int flags) {
    return (flags & SLOT_RETRIES) >> 3;
}

static inline int paired_slots(struct boot_gpt *g, unsigned retries, int successful) {
    if (g->count != 96 || g->page != GPT_PAGE || g->table_blocks != 3 ||
        g->boot[0] != 10 || g->boot[1] != 38 || retries > 7 ||
        gpt_u64(g->head[1]+72) != g->blocks-5)
        return 0;
    return gpt_entry(g, 10)[GPT_ATTR] == (7 | (retries << 3) | (successful ? SLOT_SUCCESS : 0)) &&
           gpt_entry(g, 38)[GPT_ATTR] == 58;
}

/* Work on in-memory copies only. CRC covers exactly 96 entries. */
static inline void slot_attr(struct boot_gpt *g, unsigned char value) {
    gpt_entry(g, g->boot[0])[GPT_ATTR] = value;
    uint32_t crc = gpt_crc(g->entries, g->count*GPT_ENTRY);
    for (int i = 0; i < 2; ++i) {
        unsigned char *h = g->head[i];
        memcpy(h+88, &crc, 4);
        memset(h+16, 0, 4);
        uint32_t hcrc = gpt_crc(h, GPT_HEAD);
        memcpy(h+16, &hcrc, 4);
    }
}

static inline int accept_a(struct boot_gpt *g, int retries) {
    if (retries < 1 || !paired_slots(g, retries, 0))
        return 0;
    slot_attr(g, gpt_entry(g, g->boot[0])[GPT_ATTR] | SLOT_SUCCESS);
    return paired_slots(g, retries, 1);
}

/* The enlarged ceiling applies only at the compiled retail offset.
 * The only other extent in the same operation is the complete A boot. */
static inline int valid_extent(unsigned size, unsigned base) {
#if defined(UPGRADE_BANK) && UPGRADE_BANK >= 2
    return (!base && size == BOOT_BYTES) ||
           (base == SYSTEM_BASE && size > SYSTEM_BANK_BYTES && size <= MAX_PAYLOAD && !(size % GPT_PAGE));
#else
    return (!base || base == SYSTEM_BANK_BYTES) && size >= GPT_PAGE && size <= MAX_PAYLOAD && !(size % GPT_PAGE);
#endif
}

/* A rehearsal passes only descriptors for anonymous in-memory files.
 * The header is the final page. On failure the caller must stop. */
static inline int write_extent(int fd, const unsigned char *data, unsigned size, unsigned base) {
    if (!data || !valid_extent(size, base))
        return 0;
    for (unsigned offset = GPT_PAGE; offset < size;) {
        size_t n = size-offset > 1048576 ? 1048576 : size-offset;
        if (pwrite(fd, data+offset, n, base+offset) != (ssize_t)n)
            return 0;
        offset += n;
    }
    return !fsync(fd) && pwrite(fd, data, GPT_PAGE, base) == GPT_PAGE && !fsync(fd);
}

static inline int equal_extent(int fd, const unsigned char *data, unsigned size, unsigned base) {
    if (!data || !valid_extent(size, base))
        return 0;
    unsigned char readback[65536];
    for (unsigned offset = 0; offset < size;) {
        size_t n = size-offset > sizeof readback ? sizeof readback : size-offset;
        if (pread(fd, readback, n, base+offset) != (ssize_t)n || memcmp(data+offset, readback, n))
            return 0;
        offset += n;
    }
    return 1;
}

/* Commit the secondary copy first. Write only the 4 KiB page containing
 * boot_a and its 4 KiB header. Read before and after every change. */
static inline int change_success_copy(int fd, const struct boot_gpt *before,
                                      const struct boot_gpt *after, int copy) {
    if ((copy != 0 && copy != 1) || before->page != GPT_PAGE || after->page != GPT_PAGE ||
        !before->blocks || before->blocks != after->blocks)
        return 0;
    struct boot_gpt expected = *before;
    if (!accept_a(&expected, slot_attempts(gpt_entry(&expected, 10)[GPT_ATTR])) ||
        memcmp(&expected, after, sizeof expected))
        return 0;
    unsigned char tmp[GPT_PAGE];
    uint64_t header = copy ? before->blocks-1 : 1;
    uint64_t table = copy ? before->blocks-5 : 2;
    if (gpt_u64(before->head[copy]+72) != table ||
        pread(fd, tmp, GPT_PAGE, header*GPT_PAGE) != GPT_PAGE || memcmp(tmp, before->head[copy], GPT_PAGE) ||
        pread(fd, tmp, GPT_PAGE, table*GPT_PAGE) != GPT_PAGE || memcmp(tmp, before->entries, GPT_PAGE))
        return 0;
    return pwrite(fd, after->entries, GPT_PAGE, table*GPT_PAGE) == GPT_PAGE && !fsync(fd) &&
           pwrite(fd, after->head[copy], GPT_PAGE, header*GPT_PAGE) == GPT_PAGE && !fsync(fd) &&
           pread(fd, tmp, GPT_PAGE, table*GPT_PAGE) == GPT_PAGE && !memcmp(tmp, after->entries, GPT_PAGE) &&
           pread(fd, tmp, GPT_PAGE, header*GPT_PAGE) == GPT_PAGE && !memcmp(tmp, after->head[copy], GPT_PAGE);
}
#endif
