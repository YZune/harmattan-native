/* Only the primary and backup headers and entry arrays of the boot LUN.
 * Reject inconsistent copies. Never use an untrusted LBA as a read offset.
 * Both targets are little endian. The tests use synthetic disk images. */
#ifndef FAJITA_BOOT_GPT_H
#define FAJITA_BOOT_GPT_H
#include <stdint.h>
#include <string.h>
#include <unistd.h>

enum { GPT_PAGE = 4096, GPT_HEAD = 92, GPT_ENTRY = 128, GPT_MAX = 128, GPT_ATTR = 54 };
enum { SLOT_ACTIVE = 4, SLOT_RETRIES = 56, SLOT_SUCCESS = 64, SLOT_BAD = 128 };
struct boot_gpt {
    unsigned char head[2][GPT_PAGE], entries[GPT_MAX * GPT_ENTRY];
    uint64_t blocks;
    unsigned page, count, table_blocks;
    int boot[2];
};

static inline uint32_t gpt_u32(const unsigned char *p) {
    uint32_t value;
    memcpy(&value, p, sizeof value);
    return value;
}
static inline uint64_t gpt_u64(const unsigned char *p) {
    uint64_t value;
    memcpy(&value, p, sizeof value);
    return value;
}
static inline uint32_t gpt_crc(const void *ptr, unsigned n) {
    const unsigned char *p = ptr;
    uint32_t v = UINT32_MAX;
    while (n--) {
        v ^= *p++;
        for (int j = 0; j < 8; ++j)
            v = (v >> 1) ^ ((0u - (v & 1)) & 0xedb88320u);
    }
    return ~v;
}

static inline unsigned char *gpt_entry(struct boot_gpt *g, int i) {
    return g->entries + GPT_ENTRY * i;
}
static inline int gpt_label(const unsigned char *entry, const char *s) {
    unsigned char name[72] = {0};
    if (strlen(s) >= sizeof name / 2)
        return 0;
    for (int i = 0; s[i]; ++i)
        name[2*i] = s[i];
    return !memcmp(entry + 56, name, sizeof name);
}

static inline int gpt_load(int fd, uint64_t size, unsigned page, struct boot_gpt *g) {
    if ((page != 512 && page != GPT_PAGE) || size % page || size < (128ULL << 20) || size > (1ULL << 40))
        return 1;
    memset(g, 0, sizeof *g);
    g->blocks = size / page;
    g->page = page;
    for (int i = 0; i < 2; ++i) {
        unsigned char *h = g->head[i];
        uint64_t last = g->blocks - 1;
        if (pread(fd, h, page, i ? size - page : page) != (ssize_t)page ||
            memcmp(h, "EFI PART", 8) || gpt_u32(h+8) != 0x10000 || gpt_u32(h+12) != GPT_HEAD ||
            gpt_u32(h+20) || gpt_u64(h+24) != (i ? last : 1) || gpt_u64(h+32) != (i ? 1 : last))
            return 2;
        uint32_t checksum = gpt_u32(h+16);
        memset(h+16, 0, 4);
        if (gpt_crc(h, GPT_HEAD) != checksum)
            return 3;
        memcpy(h+16, &checksum, 4);
        unsigned count = gpt_u32(h+80);
        if (!count || count > GPT_MAX || gpt_u32(h+84) != GPT_ENTRY)
            return 4;
        unsigned n = count * GPT_ENTRY, blocks = (n + page - 1) / page;
        /* UEFI 5.3 reserves at least 16 KiB, even for 96 entries.
         * A backup may start at the beginning or end of the reservation.
         * Only the actual entries participate in the array checksum. */
        unsigned reserved = (GPT_MAX * GPT_ENTRY) / page;
        uint64_t lba = gpt_u64(h+72);
        if (i ? (lba != last - reserved && lba != last - blocks) : lba != 2)
            return 5;
        if (gpt_u64(h+40) < 2 + reserved || gpt_u64(h+48) >= last - reserved ||
            gpt_u64(h+40) > gpt_u64(h+48))
            return 18;
        unsigned char copy[GPT_MAX * GPT_ENTRY];
        if (pread(fd, copy, blocks*page, lba*page) != (ssize_t)(blocks*page) || gpt_crc(copy, n) != gpt_u32(h+88))
            return 6;
        if (i && (count != g->count || memcmp(g->head[0]+40, h+40, 32) || memcmp(g->entries, copy, n)))
            return 7;
        if (!i) {
            memcpy(g->entries, copy, blocks*page);
            g->count = count;
            g->table_blocks = blocks;
        }
    }
    g->boot[0] = g->boot[1] = -1;
    for (unsigned i = 0; i < g->count; ++i) {
        const unsigned char *e = gpt_entry(g, i);
        if (!memcmp(e, (unsigned char[16]){0}, 16))
            continue;
        uint64_t lo = gpt_u64(e+32), hi = gpt_u64(e+40);
        if (lo < gpt_u64(g->head[0]+40) || hi > gpt_u64(g->head[0]+48) || lo > hi)
            return 8;
        for (unsigned j = 0; j < i; ++j) {
            const unsigned char *other = gpt_entry(g, j);
            if (memcmp(other, (unsigned char[16]){0}, 16) &&
                lo <= gpt_u64(other+40) && hi >= gpt_u64(other+32))
                return 9;
        }
        for (int b = 0; b < 2; ++b)
            if (gpt_label(e, b ? "boot_b" : "boot_a")) {
                if (g->boot[b] >= 0 || (hi-lo+1)*page != (64ULL << 20))
                    return 10;
                g->boot[b] = i;
            }
    }
    return g->boot[0] < 0 || g->boot[1] < 0 ? 11 : 0;
}

#ifdef __linux__
#if defined(WITH_BOOT_AUDIT) || defined(INSTALL_STAGE) || defined(MYDOCS_PIN)
#include "partitions.h"
/* Match both boot partitions, their parent device and the kernel's
 * partition numbers to these exact GPT entries. */
static int boot_parent(const char devices[][8], struct boot_gpt *g) {
    char path[96], text[64];
    unsigned maj, min;
    if (!partition_name(devices[0]) || !partition_name(devices[1]) || memcmp(devices[0], devices[1], 3))
        return 12;
    snprintf(path, sizeof path, "/sys/class/block/%.3s/dev", devices[0]);
    if (get(path, text, sizeof text) || sscanf(text, "%u:%u", &maj, &min) != 2)
        return 13;
    snprintf(path, sizeof path, "/dev/%.3s", devices[0]);
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 14;
    struct stat st;
    uint64_t size;
    int page;
    int rc = fstat(fd, &st) || !S_ISBLK(st.st_mode) || st.st_rdev != makedev(maj, min) ||
             ioctl(fd, BLKGETSIZE64, &size) || ioctl(fd, BLKSSZGET, &page) ? 15 : gpt_load(fd, size, page, g);
    close(fd);
    for (int i = 0; i < 2 && !rc; ++i) {
        char want[32];
        snprintf(want, sizeof want, "%d", g->boot[i]+1);
        if (strcmp(devices[i]+3, want))
            return 16;
        snprintf(path, sizeof path, "/sys/class/block/%s/start", devices[i]);
        snprintf(want, sizeof want, "%llu",
                 (unsigned long long)gpt_u64(gpt_entry(g, g->boot[i])+32)*(g->page/512));
        if (get(path, text, sizeof text) || strcmp(text, want))
            return 17;
    }
    return rc;
}
#endif
#endif
#endif
