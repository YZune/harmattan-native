/* SPDX-License-Identifier: GPL-2.0-only */
/* Entered only after the one-use MAC, nonce and sequence checks.
 * The one-shot trials are independent of the retained driver path. */
#include <linux/memfd.h>
#define LIVE_SYS "/sys/module/fajita_trial"
#ifdef LIVE_DISPLAY
#include "live_display.h"
#endif

#if !defined(LIVE_DRIVER) && !defined(LIVE_TRANSPORT)
static int live_absent(void) {
    struct stat st;
    return lstat(LIVE_SYS, &st) < 0 && errno == ENOENT;
}

#endif

static int live_insert(const unsigned char *data, unsigned n, const char *name) {
    static const char version[] = "vermagic=6.16.7-sdm845 SMP preempt mod_unload aarch64";
    if (n < 1024 || memcmp(data, "\177ELF\2\1\1", 7) ||
        data[16] != 1 || data[17] || data[18] != 183 || data[19] ||
        !memmem(data, n, name, strlen(name)+1) || !memmem(data, n, version, sizeof version))
        return 0;
    /* Seal a new anonymous RAM file, then drop the writable descriptor. */
    int fd = syscall(SYS_memfd_create, "fajita_trial", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (fd < 0)
        return 0;
    char path[48];
    snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
    int ok = write(fd, data, n) == n &&
        !fcntl(fd, F_ADD_SEALS, F_SEAL_SEAL | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_WRITE);
    int ro = ok ? open(path, O_RDONLY | O_CLOEXEC) : -1;
    close(fd);
    if (ro < 0)
        return 0;
    ok = !syscall(SYS_finit_module, ro, "", 0);
    close(ro);
    return ok;
}

#if !defined(LIVE_DRIVER) && !defined(LIVE_TRANSPORT)
static int live_remove(void) {
    return field_is(LIVE_SYS "/initstate", "live") && field_is(LIVE_SYS "/refcnt", "0") &&
        !syscall(SYS_delete_module, "fajita_trial", O_NONBLOCK) && live_absent();
}

static int live_sample(unsigned seq, unsigned type, unsigned index) {
    char buf[128];
    if (get(LIVE_SYS "/parameters/sample", buf, sizeof buf))
        return 0;
    say("MODULE sample=%u %s\n", seq, buf);
#ifdef LIVE_DISPLAY
    if (type == 4)
        return live_light_sample(buf, index);
#endif
    unsigned read_no;
    unsigned long us, a, b;
    char end;
    const char *pattern = type == 2 ? "cpu seq=%u us=%lu little=%lu big=%lu%c" :
                                      "memory seq=%u us=%lu total=%lu free=%lu%c";
    return sscanf(buf, pattern, &read_no, &us, &a, &b, &end) == 4 && read_no == index &&
        us && a && b && a <= 4000000 && b <= 4000000 && (type == 2 || b <= a);
}

#endif

static int live_request_page(void) {
    int fd = open("/run/live-refresh", O_CREAT | O_EXCL | O_CLOEXEC | O_WRONLY, 0400);
    if (fd < 0)
        return 0;
    close(fd);
    return 1;
}

#if defined(LIVE_DRIVER) || defined(LIVE_TRANSPORT)
#include "live_driver.h"
#else
/* Keep the supervisor polling between the two reads. Only the original
 * bridge can acknowledge an active page after the KMS completion. */
static int live_trial(unsigned seq, unsigned type, const unsigned char *data, unsigned size) {
    static long started;
    if (!started) {
        int allowed = type == 2 || type == 3;
#ifdef LIVE_DISPLAY
        allowed |= type == 4 && live_lit();
#endif
        if (!allowed || !live_absent() || !live_insert(data, size, "name=fajita_trial") ||
            !field_is(LIVE_SYS "/initstate", "live"))
            return -1;
        started = live_us();
        say("MODULE live=%u us=%ld\n", seq, started);
        int ok = live_sample(seq, type, 1);
#ifdef LIVE_DISPLAY
        if (ok && type == 4)
            ok = live_write_level(seq, 0);
#endif
        if (ok && live_request_page())
            return 0;
        live_remove();
        return -1;
    }
    char buf[32];
    int update = 0;
    int ready = !access("/run/live-page", F_OK);
    if (!ready && errno == ENOENT && live_us()-started < 2000000)
        return 0;
    int ok = ready && !get("/run/live-page", buf, sizeof buf) && !unlink("/run/live-page") &&
        number(buf, &update) && update > 0 && live_sample(seq, type, 2);
    long stop = live_us();
    if (!live_remove() || !ok)
        return -1;
    say("MODULE absent=%u page=%d stop=%ld us=%ld\n", seq, update, stop, live_us());
#ifdef LIVE_DISPLAY
    if (type == 4 && !live_write_level(seq, 1))
        return -1;
#endif
    started = 0;
    return 1;
}
#endif
