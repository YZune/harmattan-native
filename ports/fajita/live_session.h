/* SPDX-License-Identifier: GPL-2.0-only */
/* One paired, temporary launch diagnostic. No user-selected device paths. */
#ifdef DRIVER_DESK
#if !defined(LIVE_DRIVER) || defined(UI_TRACE) || defined(UI_CHECK) || !defined(WITH_RETAIL_UI)
#error "Use only the interactive paired panel"
#endif
#define LIVE_MARKER "\nDCS phase=settled "
#define LIVE_WINDOW ((UI_SECONDS-65)*1000000L)
#else
#if !defined(PROBE_LAUNCH) || !defined(UI_TRACE)
#error "Live replay requires the traced launch"
#endif
#define LIVE_MARKER "\nUI_TEST image=6 label=raised "
#define LIVE_WINDOW 90000000L
#endif
#if !defined(WITH_USB) || \
    !defined(FAJITA_AMS641RW) || defined(WITH_RESIDENT) || defined(HOT_TIME) || \
    defined(HOT_KERNEL) || defined(HOT_DISPLAY)
#error "Live diagnostics require an isolated, paired boot"
#endif
#include <linux/if_alg.h>
#include <sys/socket.h>
#define LIVE_HEADER 56
#define LIVE_LIMIT 32768

static long live_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000L + t.tv_nsec / 1000;
}

static void live_hex(char *dst, const unsigned char *src, unsigned len) {
    for (unsigned i = 0; i < len; ++i)
        snprintf(dst + 2*i, 3, "%02x", src[i]);
}

static int live_auth(const unsigned char *frame, unsigned len) {
    struct sockaddr_alg sa = {.salg_family = AF_ALG, .salg_type = "hash", .salg_name = "hmac(sha256)"};
    unsigned char key[33], digest[32];
    int fd = open("/etc/live-auth", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return 0;
    int ok = read(fd, key, sizeof key) == 32;
    close(fd);
    fd = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    ok = ok && fd >= 0 && !bind(fd, (struct sockaddr *)&sa, sizeof sa) &&
        !setsockopt(fd, SOL_ALG, ALG_SET_KEY, key, 32);
    explicit_bzero(key, sizeof key);
    int op = ok ? accept(fd, NULL, NULL) : -1;
    if (fd >= 0)
        close(fd);
    if (op < 0)
        return 0;
    ok = send(op, frame, len, 0) == len && read(op, digest, 32) == 32;
    close(op);
    if (!ok)
        return 0;
    unsigned diff = 0;
    for (int i = 0; i < 32; ++i)
        diff |= digest[i] ^ frame[len+i];
    return !diff;
}

#ifdef LIVE_MODULES
#include "live_trial.h"
#endif

/* Poll from the existing supervision loop. Keep power and USB checks running
 * while waiting for the next independent host build. */
static int live_poll(void) {
    static unsigned char buf[LIVE_HEADER+LIVE_LIMIT+32], nonce[16];
    static unsigned seq, pos, need = LIVE_HEADER;
    static long opened, first, checked;
    if (seq == 10 || !strstr(report, LIVE_MARKER))
        return 1;
    long now = live_us();
    if (port < 0 || !is_fajita_panel() || !display_active())
        return 0;
    if (!seq) {
#ifdef DRIVER_DESK
        if (!strstr(report, "\nLIGHT target=") || !strstr(report, "\nPROCESS Swipe "))
            return 1;
#endif
#ifdef LIVE_AMP_STATUS
        if (module("/fajita_amp.ko"))
            return 0;
#endif
        char token[33];
        if (syscall(SYS_getrandom, nonce, sizeof nonce, 0) != sizeof nonce)
            return 0;
        live_hex(token, nonce, sizeof nonce);
        opened = now;
        seq = 1;
        say("LIVE opened=" LIVE_MODE " nonce=%s us=%ld\n", token, now);
    }
    if (now-opened > LIVE_WINDOW || (pos && !checked && now-first > 3000000L))
        return 0;
    while (pos < need) {
        ssize_t n = read(port, buf+pos, need-pos);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            return 1;
        if (n <= 0)
            return 0;
        if (!pos)
            first = live_us();
        pos += n;
        if (pos == LIVE_HEADER) {
            unsigned size = buf[22] | (buf[23] << 8);
            if (memcmp(buf, "L6T1", 4) || memcmp(buf+4, nonce, 16) || buf[20] != seq ||
                seq > 9 || size > LIVE_LIMIT)
                return 0;
            need += size + 32;
        }
    }
    unsigned type = buf[21], size = need-LIVE_HEADER-32;
    if (!checked) {
        if (!live_auth(buf, need-32) || (type && seq == 9))
            return 0;
        checked = live_us();
    }
    char tag[65];
    live_hex(tag, buf+need-32, 32);
#if defined(LIVE_DRIVER) || defined(LIVE_TRANSPORT)
    int result = driver_step(seq, type, buf+LIVE_HEADER, size);
    if (result <= 0)
        return result == 0;
    if (!type) {
#else
    if (type) {
#ifdef LIVE_MODULES
        int result = live_trial(seq, type, buf+LIVE_HEADER, size);
        if (result <= 0)
            return result == 0;
#else
        if (type != 1 || seq > 3 || size != 8192)
            return 0;
#endif
    } else {
#ifdef LIVE_MODULES
        if (size || seq < 2 || !live_absent())
            return 0;
#else
        if (size || seq != 4)
            return 0;
#endif
#endif
        int end = open("/run/live-done", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0400);
        if (end < 0)
            return 0;
        close(end);
    }
    say("LIVE ack=%u type=%u bytes=%u first=%ld verified=%ld done=%ld tag=%s\n",
        seq, type, size, first, checked, live_us(), tag);
    seq = type ? seq+1 : 10;
    pos = 0;
    checked = 0;
    need = LIVE_HEADER;
    return 1;
}
