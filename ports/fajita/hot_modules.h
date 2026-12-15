/* Only two compiled-in digests, on the paired launch diagnostic. Nothing
 * received over USB can select a name, a kernel argument or module bytes. */
#if !defined(PROBE_LAUNCH) || !defined(UI_TRACE) || !defined(WITH_USB) || \
    !defined(FAJITA_AMS641RW) || defined(WITH_RESIDENT) || defined(HOT_TIME)
#error "Module trials need a dedicated paired offline launch replay"
#endif
#include "ram_digest.h"

#define TRIAL_SYS "/sys/module/fajita_trial"

static long trial_us(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000L + t.tv_nsec / 1000;
}

static int trial_absent(void) {
    struct stat info;
    return lstat(TRIAL_SYS, &info) < 0 && errno == ENOENT;
}

static int trial_load(int slot) {
    static unsigned char bytes[32768];
    long start = trial_us();
    if (!trial_absent() || !is_fajita_panel() || !display_active())
        return 0;
    int fd = open(slot == 1 ? "/trial-1.ko" : "/trial-2.ko", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return 0;
    struct stat s;
    int ok = !fstat(fd, &s) && S_ISREG(s.st_mode) && (s.st_mode & 07777) == 0600 && !s.st_uid &&
        s.st_size > 0 && s.st_size <= (long)sizeof bytes && pread(fd, bytes, s.st_size, 0) == s.st_size &&
        authenticated(bytes, s.st_size, slot == 1 ? TRIAL_A : TRIAL_B) &&
        !syscall(SYS_finit_module, fd, "", 0);
    close(fd);
    if (!ok || !field_is(TRIAL_SYS "/initstate", "live"))
        return 0;
    long now = trial_us();
    say("KMOD live=%d us=%ld load_us=%ld\n", slot, now, now-start);
    return 1;
}

static int trial_unload(int slot) {
    long start = trial_us();
    if (!field_is(TRIAL_SYS "/initstate", "live") || !field_is(TRIAL_SYS "/refcnt", "0") ||
        syscall(SYS_delete_module, "fajita_trial", O_NONBLOCK) || !trial_absent())
        return 0;
    long now = trial_us();
    say("KMOD absent=%d us=%ld unload_us=%ld\n", slot, now, now-start);
    return 1;
}

#ifdef HOT_DISPLAY
#include "hot_display_check.h"
#endif
static int trial_sample(unsigned step, const char *reply) {
    char buf[128];
    if (get(TRIAL_SYS "/parameters/sample", buf, sizeof buf))
        return 0;
    say("KMOD %s\n", buf);
#ifdef HOT_DISPLAY
    return trial_transfer(buf, step, reply);
#else
    (void)step;
    (void)reply;
    return 1;
#endif
}

/* Each display provider takes exactly one of the two existing wake writes.
 * For counters the sampling windows bracket unlock and the Home pan. */
static int module_trials(void) {
    static unsigned step;
#ifdef HOT_DISPLAY
    static const char *const trigger[] = {
        "\nPACK result=0\n", "\nDCS phase=first ", "\nDCS phase=settled ",
        "\nUI_TEST image=2 label=unlocked "
    };
#else
    static const char *const trigger[] = {
        "\nUI_TEST image=1 label=lock ", "\nUI_TEST image=2 label=unlocked ",
        "\nUI_TEST image=3 label=early "
    };
#endif
    if (step >= sizeof trigger / sizeof *trigger)
        return 1;
    const char *line = strstr(report, trigger[step]);
    if (!line)
        return 1;
#ifdef HOT_DISPLAY
    if (step == 3) {
        char route[128];
        if (!trial_absent() || !is_fajita_panel() || !display_active() ||
            !field_is("/sys/module/fajita_ams641rw/parameters/prepared", "1") ||
            !field_is("/sys/module/fajita_ams641rw/parameters/enabled", "1") ||
            get("/sys/module/fajita_ams641rw/parameters/route", route, sizeof route) ||
            !trial_restored(route))
            return 0;
        say("KMOD restored=1 %s\n", route);
        step++;
        return 1;
    }
#endif
    if (!step)
        say("KMOD plan=" TRIAL_ORDER "\n");
    if (step) {
        int ok = trial_sample(step, line + strlen(trigger[step]));
        if (!trial_unload(step) || !ok)
            return 0;
    }
    if (++step < 3) {
        if (!trial_load(step))
            return 0;
        if (trial_sample(0, NULL))
            return 1;
        trial_unload(step);
        return 0;
    }
#ifndef HOT_DISPLAY
    say("KMOD restored=1\n");
#endif
    return 1;
}
