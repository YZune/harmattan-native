/* Standalone, radio-free diagnostic only. No filesystem is mounted.
 * Read just the listed bytes. Never print them, a path or a disk UUID. */
#ifndef FAJITA_SURVEY_H
#define FAJITA_SURVEY_H
#include "partitions.h"
#include <unistd.h>

static const char *const survey_labels[] = {
    "boot_a", "boot_b", "system_a", "system_b", "vendor_a", "vendor_b",
    "dtbo_a", "dtbo_b", "vbmeta_a", "vbmeta_b", "userdata", "metadata",
    "cache", "recovery", "product_a", "product_b", "odm_a", "odm_b", "super", "misc"
};
enum { SURVEY_COUNT = sizeof survey_labels / sizeof *survey_labels };

static inline const char *probe_format(int fd, const char *label) {
    unsigned char magic[8];
    if (label_index(survey_labels, SURVEY_COUNT, label) < 0)
        return NULL;
    if (!strcmp(label, "misc") || !strcmp(label, "super"))
        return "unprobed";
    if (!strcmp(label, "system_b")) {
        static const char tag[] = "HARMATTAN-6T/1 system_b 2998927360 ";
        char header[sizeof tag-1];
        if (pread(fd, header, sizeof header, 0) != sizeof header)
            return NULL;
        if (!memcmp(header, tag, sizeof header))
            return "harmattan";
    }
    if (!strncmp(label, "boot_", 5) || !strcmp(label, "recovery")) {
        if (pread(fd, magic, 8, 0) != 8)
            return NULL;
        return !memcmp(magic, "ANDROID!", 8) ? "android" : "unknown";
    }
    if (!strncmp(label, "vbmeta_", 7) || !strncmp(label, "dtbo_", 5)) {
        if (pread(fd, magic, 4, 0) != 4)
            return NULL;
        if (!strncmp(label, "dtbo_", 5))
            return !memcmp(magic, "\xd7\xb7\xab\x1e", 4) ? "dtbo" : "unknown";
        return !memcmp(magic, "AVB0", 4) ? "avb" : "unknown";
    }
    if (pread(fd, magic, 4, 1024) != 4)
        return NULL;
    if (!memcmp(magic, "\x10\x20\xf5\xf2", 4))
        return "f2fs";
    if (!memcmp(magic, "\xe2\xe1\xf5\xe0", 4))
        return "erofs";
    if (pread(fd, magic, 2, 1080) != 2)
        return NULL;
    return !memcmp(magic, "\x53\xef", 2) ? "ext" : "unknown";
}

#ifdef WITH_STORAGE_SURVEY
static int storage_survey(void) {
    char devices[SURVEY_COUNT][8] = {{0}};
    if (!find_partitions(survey_labels, SURVEY_COUNT, devices))
        return 0;
    int n = 0;
    for (int i = 0; i < SURVEY_COUNT; ++i) {
        if (!devices[i][0])
            continue;
        uint64_t bytes;
        int fd = open_partition(devices[i], &bytes);
        if (fd < 0)
            return 0;
        const char *type = probe_format(fd, survey_labels[i]);
        if (close(fd) || !type)
            return 0;
        dprintf(1, "STORAGE name=%s bytes=%llu type=%s\n", survey_labels[i],
                (unsigned long long)bytes, type);
        ++n;
    }
    dprintf(1, "STORAGE count=%d\n", n);
    return n > 0;
}
#endif
#endif
