/* Six distinct RAM images. Exactly one action is compiled per image.
 * The receiving phone checks both partitions and both GPTs before accepting
 * a payload. There is no storage write path in the installed desktop. */
#include <sys/mman.h>
#include "slot_plan.h"
#if INSTALL_STAGE < REHEARSE || INSTALL_STAGE > RESTORE_SYSTEM || defined(WITH_STORAGE_SURVEY) || \
    defined(WITH_RESCUE_COPY) || defined(WITH_ROM) || defined(WITH_RETAIL_UI) || defined(WITH_MODEM_POWER) || \
    defined(WITH_USB_NET) || defined(WITH_ACOUSTIC) || defined(DIAGNOSTIC)
#error Exclusive paired maintenance mode required
#endif
#ifdef UPGRADE_BANK
#if (UPGRADE_BANK < 2 || UPGRADE_BANK > 3) || INSTALL_STAGE == ACCEPT_A
#error Invalid resident upgrade
#endif
_Static_assert(sizeof(struct install_plan) == 464, "unexpected upgrade plan ABI");
#else
_Static_assert(sizeof(struct install_plan) == 460, "unexpected install plan ABI");
#endif
#ifdef REUSE_SYSTEM
#if !defined(UPGRADE_BANK) || (INSTALL_STAGE != REHEARSE && INSTALL_STAGE != BOOT_PAYLOAD && INSTALL_STAGE != RESTORE_BOOT)
#error Read-only system upgrade cannot write system_b or change slot state
#endif
#endif
_Static_assert(SYSTEM_BASE + MAX_PAYLOAD <= SYSTEM_BYTES, "retail extent outside system_b");

static int matches_digest(const unsigned char *b, unsigned len, const char *expected) {
    char hex[65];
    int op = digest_open();
    return op >= 0 && digest_more(op, b, len) && digest_end(op, hex) && !strcmp(hex, expected);
}

static int load_plan(struct install_plan *p) {
    int fd = open("/etc/install", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != sizeof *p ||
        read(fd, p, sizeof *p) != sizeof *p || close(fd) ||
        !matches_digest((unsigned char *)p, sizeof *p, PLAN_HASH) ||
        p->length <= SYSTEM_BANK_BYTES || !valid_extent(p->length, SYSTEM_BASE))
        return 0;
    const char *values[] = {p->table, p->old_boot, p->old_system, p->old_prefix,
                            p->new_boot, p->new_system, p->new_prefix};
    for (unsigned i = 0; i < sizeof values/sizeof *values; ++i)
        if (values[i][64] || strspn(values[i], "0123456789abcdef") != 64)
            return 0;
#ifdef UPGRADE_BANK
    if (p->flags != 127 || p->bank != UPGRADE_BANK)
        return 0;
#elif INSTALL_STAGE == ACCEPT_A
    if ((p->flags & SLOT_SUCCESS) || !slot_attempts(p->flags))
        return 0;
#elif INSTALL_STAGE < ACCEPT_A
    if (p->flags != 63)
        return 0;
#endif
    if (!strcmp(p->old_boot, p->new_boot))
        return 0;
#ifdef REUSE_SYSTEM
    return !strcmp(p->old_system, p->new_system) && !strcmp(p->old_prefix, p->new_prefix);
#else
    return strcmp(p->old_system, p->new_system) && strcmp(p->old_prefix, p->new_prefix);
#endif
}

static int bound_table(struct boot_gpt *g, const struct install_plan *p) {
    if (!paired_slots(g, slot_attempts(p->flags), !!(p->flags & SLOT_SUCCESS)))
        return 0;
    /* Only retry and success bits on A can vary since backup. Reconstitute
     * the original checksums in memory and bind every other byte. */
    struct boot_gpt original = *g;
#ifndef UPGRADE_BANK
    slot_attr(&original, 63);
#endif
    int op = digest_open();
    char hex[65];
    return op >= 0 && digest_more(op, (unsigned char *)original.head, sizeof original.head) &&
           digest_more(op, original.entries, original.count*GPT_ENTRY) &&
           digest_end(op, hex) && !strcmp(hex, p->table);
}

static int disk_digest(int fd, unsigned base, uint64_t size, const char *expected) {
    static unsigned char block[1048576];
    char hex[65];
    int op = digest_open();
    if (op < 0)
        return 0;
    for (uint64_t off = 0; off < size;) {
        size_t n = size-off > sizeof block ? sizeof block : size-off;
        if (!rescue_power(0) || pread(fd, block, n, base+off) != (ssize_t)n || !digest_more(op, block, n))
            return 0;
        off += n;
    }
    return digest_end(op, hex) && !strcmp(hex, expected);
}

static int match_partition(const char *device, uint64_t size, const char *expected) {
    uint64_t bytes;
    int fd = open_partition(device, &bytes);
    if (fd < 0)
        return 0;
    int ok = bytes == size && disk_digest(fd, 0, size, expected);
    return !close(fd) && ok;
}

/* Last contact with the host before changing anything. Finish the fixed
 * write and its readback locally even if the cable is then disconnected. */
static int ready_to_apply(void) {
    char line[] = "READY " PLAN_HASH "\n", answer[64];
    return rescue_power(1) && rescue_io(1, line, sizeof line-1) &&
           rescue_io(0, answer, sizeof answer) && !memcmp(answer, PLAN_HASH, sizeof answer) &&
           rescue_power(1);
}

#if INSTALL_STAGE != ACCEPT_A
static unsigned char *receive_image(unsigned n, const char *expected, int boot, int original) {
    unsigned char *data = malloc(n);
    if (!data)
        return NULL;
    for (unsigned off = 0; off < n;) {
        unsigned len = n-off > 1048576 ? 1048576 : n-off;
        if (!rescue_io(0, data+off, len))
            return NULL;
        off += len;
    }
    if (!matches_digest(data, n, expected))
        return NULL;
    if (boot) {
        if (n != BOOT_BYTES || memcmp(data, "ANDROID!", 8) || gpt_u32(data+36) != GPT_PAGE ||
            gpt_u32(data+40) != 0 || !gpt_u32(data+8) || !gpt_u32(data+16))
            return NULL;
    } else if (original) {
        /* Unused bank bytes are opaque. Only the exact snapshot digest
         * above and a full partition match permit their restoration. */
#ifndef UPGRADE_BANK
        if (data[1080] != 0x53 || data[1081] != 0xef)
            return NULL;
#endif
    } else if (memcmp(data, "HARMATTAN-6T/1 system_b 2998927360 ", sizeof "HARMATTAN-6T/1 system_b 2998927360 "-1)) {
        return NULL;
    }
    return data;
}
#endif

#if INSTALL_STAGE == REHEARSE
static int rehearse_extent(const char *device, unsigned n, const char *target,
                           const char *original, int boot) {
    unsigned char *data = receive_image(n, target, boot, 0);
    if (!data)
        return 0;
    unsigned char *backup = receive_image(n, original, boot, 1);
    uint64_t size;
    int existing = open_partition(device, &size);
    unsigned base = boot ? 0 : SYSTEM_BASE;
    if (!backup || existing < 0 || size != (boot ? BOOT_BYTES : SYSTEM_BYTES) ||
        !equal_extent(existing, backup, n, base) || close(existing))
        return 0;
    int fd = memfd_create("rehearsal", MFD_CLOEXEC);
    int ok = fd >= 0 && write_extent(fd, backup, n, base) && equal_extent(fd, backup, n, base) &&
             write_extent(fd, data, n, base) && equal_extent(fd, data, n, base) &&
             write_extent(fd, backup, n, base) && equal_extent(fd, backup, n, base);
    free(data);
    free(backup);
    return ok && !close(fd);
}
#elif INSTALL_STAGE == ACCEPT_A
static int persist_acceptance(const char *name, const struct boot_gpt *before) {
    struct boot_gpt after = *before, current;
    if (!accept_a(&after, slot_attempts(gpt_entry(&after, 10)[GPT_ATTR])))
        return 0;
    char path[96], dev[48];
    unsigned major_id, minor_id;
    snprintf(path, sizeof path, "/sys/class/block/%.3s/dev", name);
    if (get(path, dev, sizeof dev) || sscanf(dev, "%u:%u", &major_id, &minor_id) != 2)
        return 0;
    snprintf(path, sizeof path, "/dev/%.3s", name);
    int fd = open(path, O_RDWR | O_EXCL | O_CLOEXEC | O_NOFOLLOW);
    struct stat st;
    uint64_t size;
    unsigned page;
    if (fd < 0 || fstat(fd, &st) || !S_ISBLK(st.st_mode) || st.st_rdev != makedev(major_id, minor_id) ||
        ioctl(fd, BLKGETSIZE64, &size) || ioctl(fd, BLKSSZGET, &page) ||
        gpt_load(fd, size, page, &current) || memcmp(&current, before, sizeof current) ||
        !ready_to_apply())
        return 0;
    /* Never modify the primary until the secondary was flushed and read back. */
    int ok = change_success_copy(fd, before, &after, 1) &&
             change_success_copy(fd, before, &after, 0) &&
             !ioctl(fd, BLKFLSBUF) && !gpt_load(fd, size, page, &current) &&
             !memcmp(&current, &after, sizeof current);
    return !close(fd) && ok;
}
#else
static int replace_image(const char *device, const struct install_plan *p) {
    const int boot = INSTALL_STAGE == BOOT_PAYLOAD || INSTALL_STAGE == RESTORE_BOOT;
    const int restore = INSTALL_STAGE == RESTORE_BOOT || INSTALL_STAGE == RESTORE_SYSTEM;
    unsigned n = boot ? BOOT_BYTES : p->length;
    unsigned base = boot ? 0 : SYSTEM_BASE;
    const char *old = boot ? p->old_boot : p->old_prefix;
    const char *fresh = boot ? p->new_boot : p->new_prefix;
    const char *full = boot ? (restore ? old : fresh) : (restore ? p->old_system : p->new_system);
    unsigned char *data = receive_image(n, restore ? old : fresh, boot, restore);
    if (!data)
        return 0;
    uint64_t capacity, size;
    int rd = open_partition(device, &capacity);
    struct stat before, st;
    if (rd < 0 || fstat(rd, &before) || capacity != (boot ? BOOT_BYTES : SYSTEM_BYTES) || close(rd))
        return 0;
    char path[48];
    snprintf(path, sizeof path, "/dev/%s", device);
    int fd = open(path, O_RDWR | O_EXCL | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || fstat(fd, &st) || !S_ISBLK(st.st_mode) || st.st_rdev != before.st_rdev ||
        ioctl(fd, BLKGETSIZE64, &size) || size != capacity ||
        !disk_digest(fd, base, n, restore ? fresh : old) || !ready_to_apply())
        return 0;
    int ok = write_extent(fd, data, n, base) && !ioctl(fd, BLKFLSBUF) && equal_extent(fd, data, n, base) &&
             disk_digest(fd, 0, capacity, full);
    return !close(fd) && ok;
}
#endif

static int run_stage(const struct install_plan *p) {
    const char *const labels[] = {"boot_a", "boot_b", "system_b"};
    char devices[3][8] = {{0}};
    struct boot_gpt g, check;
    if (!find_partitions(labels, 3, devices) || boot_parent(devices, &g) || !bound_table(&g, p))
        return 2;
    int boot_new = INSTALL_STAGE == ACCEPT_A || INSTALL_STAGE == RESTORE_BOOT;
    int system_new = INSTALL_STAGE != REHEARSE && INSTALL_STAGE != SYSTEM_PAYLOAD;
    if (!match_partition(devices[0], BOOT_BYTES, boot_new ? p->new_boot : p->old_boot) ||
        !match_partition(devices[2], SYSTEM_BYTES, system_new ? p->new_system : p->old_system))
        return 3;
    char header[160];
    int len = snprintf(header, sizeof header, "VERIFIED " RUN_ID " %ld " PLAN_HASH "\n", (long)time(NULL));
    if (!rescue_io(1, header, len))
        return 4;
#if INSTALL_STAGE == REHEARSE
    if (!rehearse_extent(devices[2], p->length, p->new_prefix, p->old_prefix, 0) ||
        !rehearse_extent(devices[0], BOOT_BYTES, p->new_boot, p->old_boot, 1) || !ready_to_apply())
        return 5;
#elif INSTALL_STAGE == ACCEPT_A
    if (!persist_acceptance(devices[0], &g) || !accept_a(&g, slot_attempts(p->flags)))
        return 6;
#else
    int boot = INSTALL_STAGE == BOOT_PAYLOAD || INSTALL_STAGE == RESTORE_BOOT;
    if (!replace_image(devices[boot ? 0 : 2], p))
        return 7;
#endif
    if (boot_parent(devices, &check) || memcmp(&g, &check, sizeof g))
        return 8;
    return 0;
}

static int commission(void) {
    struct install_plan plan;
    if (!authorize_rescue() || !rescue_power(1) || !load_plan(&plan))
        return 1;
    char line[140];
    int n = snprintf(line, sizeof line, "FAJITA SERVICE " STAGE_NAME " " RUN_ID " %ld\n", (long)time(NULL));
    if (!rescue_io(1, line, n))
        return 1;
    int result = run_stage(&plan);
    n = snprintf(line, sizeof line, "RESULT %d " PLAN_HASH "\n", result);
    rescue_io(1, line, n);
    return result;
}
