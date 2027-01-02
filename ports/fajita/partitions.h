/* Only exact labels on numbered SCSI partitions. No by-name symlinks,
 * fallback to another slot, probing of whole disks or writable opens. */
#ifndef FAJITA_PARTITIONS_H
#define FAJITA_PARTITIONS_H
#include <stdint.h>
#include <string.h>

static inline int label_index(const char *const labels[], int count, const char *name) {
    for (int i = 0; i < count; ++i)
        if (!strcmp(name, labels[i]))
            return i;
    return -1;
}

static inline int partition_name(const char *s) {
    if (strncmp(s, "sd", 2) || s[2] < 'a' || s[2] > 'z' || s[3] < '1' || s[3] > '9')
        return 0;
    return strlen(s) <= 6 && !s[3 + strspn(s + 3, "0123456789")];
}

#ifdef __linux__
#if defined(WITH_WIFI) || defined(WITH_MODEM_POWER) || defined(WITH_WLAN_TRIAL) || \
    defined(WITH_STORAGE_SURVEY) || defined(WITH_STANDALONE) || defined(INSTALL_STAGE) || defined(PR13_DATA)
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

static int open_partition(const char *name, uint64_t *bytes) {
    if (!partition_name(name))
        return -1;
    char path[128], spec[64];
    struct stat st;
    unsigned maj, min;
    uint64_t size = 0;
    snprintf(path, sizeof path, "/sys/class/block/%s/dev", name);
    if (get(path, spec, sizeof spec) || sscanf(spec, "%u:%u", &maj, &min) != 2)
        return -1;
    snprintf(path, sizeof path, "/dev/%s", name);
    int src = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (src < 0)
        return -1;
    int ok = !fstat(src, &st) && S_ISBLK(st.st_mode) && st.st_rdev == makedev(maj, min) &&
             !ioctl(src, BLKGETSIZE64, &size) && size && !(size % 512);
    if (!ok) {
        close(src);
        return -1;
    }
    *bytes = size;
    return src;
}

static int find_partitions(const char *const labels[], int count, char devices[][8]) {
    DIR *dir = opendir("/sys/class/block");
    if (!dir)
        return 0;
    struct dirent *e;
    int invalid = 0;
    while (!invalid) {
        errno = 0;
        e = readdir(dir);
        if (!e) {
            invalid = errno != 0;
            break;
        }
        if (!partition_name(e->d_name))
            continue;
        char file[320], line[256];
        snprintf(file, sizeof file, "/sys/class/block/%s/uevent", e->d_name);
        FILE *f = fopen(file, "re");
        if (!f) {
            invalid = 1;
            break;
        }
        while (fgets(line, sizeof line, f)) {
            if (strncmp(line, "PARTNAME=", 9))
                continue;
            line[strcspn(line, "\r\n")] = 0;
            int i = label_index(labels, count, line + 9);
            if (i < 0)
                continue;
            if (devices[i][0]) {
                invalid = 1;
                break;
            }
            strcpy(devices[i], e->d_name);
        }
        invalid |= ferror(f);
        fclose(f);
    }
    closedir(dir);
    return !invalid;
}
#endif
#endif
#endif
