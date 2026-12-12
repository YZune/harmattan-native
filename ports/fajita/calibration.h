/* The baseband gets ordinary RAM files, never a block device. Do not follow
 * aliases, use slot suffixes, create empty NV data or fall back to -P. */
#ifndef FAJITA_CALIBRATION_H
#define FAJITA_CALIBRATION_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static const char *const nv_labels[] = {"modemst1", "modemst2", "fsg", "fsc"};
static const char *const nv_files[] = {
    "/boot/modem_fs1", "/boot/modem_fs2", "/boot/modem_fsg", "/boot/modem_fsc"};

#include "partitions.h"

static inline int nv_size(uint64_t n) {
    return n >= 4096 && n <= 16 * 1024 * 1024 && n % 512 == 0;
}

#if defined(WITH_WIFI) || defined(WITH_MODEM_POWER) || defined(WITH_WLAN_TRIAL)
static int copy_calibration(int i, const char *name) {
    uint64_t size;
    int src = open_partition(name, &size);
    if (src < 0)
        return 0;
    int dst = nv_size(size) ? open(nv_files[i], O_CREAT | O_WRONLY | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600) : -1;
    unsigned char buffer[32768];
    while (dst >= 0 && size) {
        size_t count = size < sizeof buffer ? size : sizeof buffer;
        if (read(src, buffer, count) != (ssize_t)count || write(dst, buffer, count) != (ssize_t)count)
            break;
        size -= count;
    }
    memset(buffer, 0, sizeof buffer);
    close(src);
    return dst >= 0 && !close(dst) && !size;
}

static int calibration(void) {
    char devices[4][8] = {{0}};
    if (!find_partitions(nv_labels, 4, devices))
        return 0;
    for (int i = 0; i < 4; i++)
        if (!devices[i][0])
            return 0;
    for (int i = 0; i < 4; i++)
        if (!copy_calibration(i, devices[i]))
            return 0;
    return 1;
}
#endif
#endif
