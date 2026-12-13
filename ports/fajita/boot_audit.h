/* Dedicated paired RAM probe. Compare the two firmware copies in memory.
 * Report only fixed flags, never bytes, IDs, offsets or the command line. */
#include "boot_gpt.h"
#if !defined(WITH_STORAGE_SURVEY) || defined(WITH_STANDALONE) || defined(WITH_WIFI)
#error Boot audit requires a paired radio-free survey
#endif

static const char *compare_firmware(const char *left, const char *right) {
    if (!*left && !*right)
        return "absent";
    uint64_t a = 0, b = 0;
    int x = open_partition(left, &a), y = open_partition(right, &b);
    const char *result = "error";
    if (x >= 0 && y >= 0 && a == b && a <= (32u << 20)) {
        static unsigned char one[65536], two[65536];
        int mismatch = 0, data[2] = {0};
        result = "same";
        for (uint64_t off = 0; off < a; off += sizeof one) {
            ssize_t n = a-off > sizeof one ? sizeof one : a-off;
            if (pread(x, one, n, off) != n || pread(y, two, n, off) != n) {
                result = "error";
                break;
            }
            mismatch |= memcmp(one, two, n) != 0;
            if (!data[0] || !data[1])
                for (ssize_t i = 0; i < n; ++i) {
                    data[0] |= one[i] != 0 && one[i] != 255;
                    data[1] |= two[i] != 0 && two[i] != 255;
                }
            result = !data[0] ? "empty-a" : !data[1] ? "empty-b" : mismatch ? "different" : "same";
        }
    }
    if (x >= 0)
        close(x);
    if (y >= 0)
        close(y);
    return result;
}

static void boot_audit(void) {
    static const char *const names[] = {
        "boot_a", "boot_b", "vbmeta_a", "vbmeta_b", "dtbo_a", "dtbo_b",
        "xbl_a", "xbl_b", "abl_a", "abl_b", "tz_a", "tz_b", "hyp_a", "hyp_b",
        "devcfg_a", "devcfg_b", "keymaster_a", "keymaster_b", "cmnlib_a", "cmnlib_b",
        "cmnlib64_a", "cmnlib64_b", "aop_a", "aop_b", "xbl_config_a", "xbl_config_b",
        "qupfw_a", "qupfw_b", "storsec_a", "storsec_b"
    };
    enum { N = sizeof names / sizeof *names };
    char devices[N][8] = {{0}}, line[4096], *save = NULL;
    if (!find_partitions(names, N, devices) || get("/proc/cmdline", line, sizeof line)
        || strlen(line) >= sizeof line - 1)
        return;
    int slot = 0, suffixes = 0, aliases = 0;
    for (char *t = strtok_r(line, " \t", &save); t; t = strtok_r(NULL, " \t", &save)) {
        if (!strncmp(t, "androidboot.slot_suffix=", 24)) {
            ++suffixes;
            slot = !strcmp(t+24, "_a") ? 1 : !strcmp(t+24, "_b") ? 2 : 0;
        }
        aliases += !strncmp(t, "androidboot.slot=", 17);
    }
    dprintf(1, "BOOT_AUDIT slot=%d suffixes=%d aliases=%d\n", slot, suffixes, aliases);
    struct boot_gpt g = {0};
    int rc = boot_parent(devices, &g);
    dprintf(1, "BOOT_AUDIT gpt=%d page=%u entries=%u a=%u b=%u\n", rc, g.page, g.count,
            rc ? 0 : gpt_entry(&g, g.boot[0])[GPT_ATTR], rc ? 0 : gpt_entry(&g, g.boot[1])[GPT_ATTR]);
    if (g.blocks && (rc == 5 || rc == 18)) {
        unsigned char *h = g.head[g.head[1][0] != 0];
        uint64_t last = g.blocks-1;
        dprintf(1, "BOOT_AUDIT geometry=%u,%u,%u\n",
                (unsigned)gpt_u64(h+40), (unsigned)(last-gpt_u64(h+48)),
                (unsigned)(h == g.head[1] ? last-gpt_u64(h+72) : gpt_u64(h+72)));
    }
    for (int i = 0; i < 6; ++i) {
        uint64_t size;
        int fd = open_partition(devices[i], &size);
        if (fd < 0)
            return;
        unsigned char buf[4096];
        int ok = pread(fd, buf, sizeof buf, 0) == sizeof buf;
        close(fd);
        if (!ok)
            return;
        if (i < 2 && !memcmp(buf, "ANDROID!", 8))
            dprintf(1, "BOOT_AUDIT %s format=%u page=%u\n", names[i], gpt_u32(buf+40), gpt_u32(buf+36));
        if (i >= 2 && i < 4 && !memcmp(buf, "AVB0", 4))
            dprintf(1, "BOOT_AUDIT %s flags=%u\n", names[i], __builtin_bswap32(gpt_u32(buf+120)));
        if (i >= 4)
            dprintf(1, "BOOT_AUDIT %s zero_page=%d\n", names[i], !memcmp(buf, (unsigned char[4096]){0}, sizeof buf));
    }
    for (unsigned i = 6; i < N; i += 2)
        dprintf(1, "BOOT_AUDIT pair=%s result=%s\n", names[i], compare_firmware(devices[i], devices[i+1]));
}
