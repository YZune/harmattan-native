/* SPDX-License-Identifier: GPL-2.0-only */
/* The receiver stages one new revision while its predecessor still owns the
 * active operation. Panel writes use the same backlight class as X.
 * Other transports exercise a fixed read on the bound client. */
#ifdef LIVE_DRIVER
#define DRIVER_SELECT "/sys/module/fajita_ams641rw/parameters/select"
#define DRIVER_BL "/sys/class/backlight/ae94000.dsi.0/"
#define DRIVER_KIND 5
#define DRIVER_RECORD "DRIVER_REV "
#else
#define DRIVER_KIND TRANSPORT_KIND
#define DRIVER_RECORD "TRANSPORT "
#endif

static int driver_state(unsigned id, const char *refs) {
    char path[96];
    snprintf(path, sizeof path, "/sys/module/fajita_rev%u/initstate", id);
    if (!field_is(path, "live"))
        return 0;
    snprintf(path, sizeof path, "/sys/module/fajita_rev%u/refcnt", id);
    return field_is(path, refs);
}

static int driver_absent(unsigned id) {
    struct stat st;
    char path[96];
    snprintf(path, sizeof path, "/sys/module/fajita_rev%u", id);
    return lstat(path, &st) < 0 && errno == ENOENT;
}

static int driver_retire(unsigned id) {
    char name[32];
    snprintf(name, sizeof name, "fajita_rev%u", id);
    return driver_state(id, "0") && !syscall(SYS_delete_module, name, O_NONBLOCK) &&
        driver_absent(id);
}

#ifdef LIVE_TRANSPORT
#include "live_transport.h"
#endif

static int driver_choose(unsigned id) {
    char value[16];
    snprintf(value, sizeof value, "%u", id);
    return !put(DRIVER_SELECT, value) && (!id || driver_state(id, "1"));
}

#ifdef LIVE_DRIVER
static int driver_evidence(unsigned id, const char *label, int page) {
    char status[128], path[96], extra, value[16];
    unsigned seq, mode, control, level;
    static unsigned reads;
    if (!is_fajita_panel() || !display_active() ||
        !field_is(DRIVER_BL "max_brightness", "1023") || !field_is(DRIVER_BL "bl_power", "0") ||
        get(PANEL_STATUS, status, sizeof status) ||
        sscanf(status, "seq=%u mode=%u control=%u level=%u%c", &seq, &mode, &control, &level, &extra) != 4 ||
        seq != 5+reads || mode > 255 || (mode & 0x7c) != 0x1c || control > 255 ||
        !(control & 0x20))
        return 0;
#ifdef DRIVER_DESK
    if (level < 128 || level > 640 || level % 128)
        return 0;
#else
    if (level != 384)
        return 0;
#endif
    snprintf(value, sizeof value, "%u", level);
    if (!field_is(DRIVER_BL "brightness", value) || !field_is(DRIVER_BL "actual_brightness", value))
        return 0;
    ++reads;
    say("DCS phase=driver %s\n", status);
    if (!id) {
        say("DRIVER_REV %s=0 page=%d us=%ld\n", label, page, live_us());
        return 1;
    }
    unsigned version, calls, external, errors, target;
    unsigned long first, last, middle;
    snprintf(path, sizeof path, "/sys/module/fajita_rev%u/parameters/evidence", id);
    if (!driver_state(id, "1") || get(path, status, sizeof status) ||
        sscanf(status, "%u,%lu,%lu,%u,%u,%u,%u,%lu%c", &version, &first, &last, &calls,
               &external, &errors, &target, &middle, &extra) != 8 || id != version || !first || first > last ||
        !external || external > calls || target != level || errors)
        return 0;
    say("DRIVER_REV %s=%u page=%d us=%ld proof=%s\n", label, id, page, live_us(), status);
    return 1;
}

#endif

/* Return pending without blocking the power guard or USB supervisor. */
static int driver_step(unsigned seq, unsigned type, const unsigned char *data, unsigned n) {
    static unsigned active, phase;
    static long requested;
    char name[40], page_buf[16];
    int page;
    unsigned next = type ? seq : 0;
    if ((type && (type != DRIVER_KIND || seq > 8)) || (!type && (n || !active)) ||
        active + 1 != seq)
        return -1;
    if (!phase) {
#ifdef LIVE_TRANSPORT
        if (!active && !driver_evidence(0, "original", 0))
            return -1;
#endif
        if (active && !driver_state(active, "1"))
            return -1;
        if (next) {
            snprintf(name, sizeof name, "name=fajita_rev%u", next);
            if (!driver_absent(next) || !live_insert(data, n, name) || !driver_state(next, "0"))
                return -1;
        }
        say(DRIVER_RECORD "loaded=%u prior=%u us=%ld\n", next, active, live_us());
        if (active) {
            if (!live_request_page())
                return -1;
            phase = 1;
            requested = live_us();
            return 0;
        }
    } else {
        if (access("/run/live-page", F_OK)) {
            if (errno == ENOENT && live_us()-requested < 2000000)
                return 0;
            goto failed;
        }
        if (get("/run/live-page", page_buf, sizeof page_buf) || unlink("/run/live-page") ||
            !number(page_buf, &page) || page <= 0)
            goto failed;
        if (phase == 2) {
            if (!driver_evidence(next, "accepted", page))
                goto failed;
#ifdef LIVE_DRIVER
            if (next) {
                int fd = open("/run/live-sample", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0400);
                if (fd < 0)
                    goto failed;
                close(fd);
            }
#endif
            if (active && !driver_retire(active))
                return -1;
            say(DRIVER_RECORD "retired=%u current=%u us=%ld\n", active, next, live_us());
            active = next;
            phase = 0;
            return 1;
        }
        if (!driver_evidence(active, "held", page))
            return -1;
    }
    phase = 2;
    if (!driver_choose(next) || (active && !driver_state(active, "0")))
        goto failed;
    say(DRIVER_RECORD "selected=%u us=%ld\n", next, live_us());
#ifdef LIVE_TRANSPORT
    if (!driver_evidence(next, "begin", 0))
        goto failed;
#endif
#ifdef DRIVER_CYCLE
    if (next) {
        long start = live_us();
        if (put("/sys/bus/mipi-dsi/devices/ae94000.dsi.0/panel_restart", "1") ||
            !is_fajita_panel() || !display_active())
            goto failed;
        int fd = open("/run/live-modes", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0400);
        if (fd < 0)
            goto failed;
        close(fd);
        say("DRIVER_REV cycle=%u start=%ld end=%ld\n", next, start, live_us());
    }
#endif
    if (!live_request_page())
        goto failed;
    requested = live_us();
    return 0;
failed:
    /* Restore dispatch on a rejected candidate. Never retry a bus transfer
     * or claim successful recovery of the hardware. End this session. */
    if (phase == 2 && next && driver_choose(active))
        say(DRIVER_RECORD "rejected=%u reverted=%u\n", next, active);
    return -1;
}
