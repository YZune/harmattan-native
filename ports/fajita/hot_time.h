/* Fixed launch probe only. No host commands, paths or process identifiers.
 * All bytes and lengths are pinned before boot. Only the unprivileged
 * PR1.3 time service ever maps a trial, and the final cycle restores A. */
#if !defined(PROBE_LAUNCH) || !defined(UI_TRACE) || !defined(WITH_USB) || defined(WITH_RESIDENT)
#error "RAM trials require the isolated launch diagnostic"
#endif
#include "ram_digest.h"

struct clock_trial {
    unsigned bytes;
    char hash[65], path[40];
};

static int clock_trials(void) {
    static struct clock_trial trials[4];
    static enum { PLAN, RECEIVE, RESTART, CHECK, DONE } stage;
    static unsigned char data[65536];
    static unsigned n, received, slot;
    static long start, due;
    static int old, stopped;
    long now = ms();
    if (stage == DONE || now < due)
        return 1;
    if (stage == PLAN) {
        FILE *f = fopen("/etc/hot-time", "re");
        if (!f)
            return 0;
        if (fscanf(f, "%u", &n) != 1 || n < 1 || n > 3) {
            fclose(f);
            return 0;
        }
        for (unsigned i = 1; i <= n; i++) {
            struct clock_trial *t = &trials[i];
            if (fscanf(f, "%u %64[0-9a-f]", &t->bytes, t->hash) != 2 ||
                t->bytes <= 512 || t->bytes > sizeof data || strlen(t->hash) != 64) {
                fclose(f);
                return 0;
            }
            snprintf(t->path, sizeof t->path, "/run/trial-%u.so", i);
        }
        fclose(f);
        slot = 1;
        stage = RECEIVE;
        start = now;
        say("HOT ready=%u\n", n);
        return 1;
    }
    if (stage == RECEIVE) {
        if (port < 0 || now - start > 5000)
            return 0;
        struct clock_trial *t = &trials[slot];
        while (received < t->bytes) {
            ssize_t got = read(port, data+received, t->bytes-received);
            if (got < 0 && (errno == EAGAIN || errno == EINTR))
                return 1;
            if (got <= 0)
                return 0;
            received += got;
        }
        if (!authenticated(data, received, t->hash))
            return 0;
        int fd = open(t->path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0444);
        if (fd < 0)
            return 0;
        int ok = write(fd, data, received) == received && !fchmod(fd, 0444);
        close(fd);
        if (!ok)
            return 0;
        received = 0;
        if (++slot <= n)
            return 1;
        say("HOT loaded=%u ms=%ld\n", n, ms()-start);
        slot = 1;
        stage = RESTART;
        return 1;
    }
    if (stage == RESTART) {
        start = ms();
        old = timed_pid;
        if (old <= 1 || kill(old, SIGTERM))
            return 0;
        int status;
        while (1) {
            pid_t reaped = waitpid(old, &status, WNOHANG);
            if (reaped == old)
                break;
            if (reaped < 0 || ms()-start > 800)
                return 0;
            usleep(5000);
        }
        stopped = WIFEXITED(status) ? WEXITSTATUS(status) : 128+WTERMSIG(status);
        if (stopped && stopped != 128+SIGTERM)
            return 0;
        time_adapter = slot ? trials[slot].path : "/usr/lib/libfajita-time-device.so";
        char log[48];
        snprintf(log, sizeof log, "/tmp/trial-%u.log", slot);
        timed_pid = launch(log, (char *[]){"/usr/bin/timed", NULL});
        if (timed_pid <= 1)
            return 0;
        due = ms()+600;
        stage = CHECK;
        return 1;
    }
    char role[40], pid[32];
    snprintf(role, sizeof role, "TrialService%u", slot);
    process_report(timed_pid, role, "libtimed.so.0");
    snprintf(role, sizeof role, "TrialAdapter%u", slot);
    process_report(timed_pid, role, time_adapter);
    snprintf(pid, sizeof pid, "%d\n", timed_pid);
    if (!run("Trial owner", (char *[]){"/usr/bin/qdbus", "--system", "org.freedesktop.DBus",
             "/org/freedesktop/DBus", "org.freedesktop.DBus.GetConnectionUnixProcessID",
             "com.nokia.time", NULL}, pid) ||
        !run("Trial read", (char *[]){"/usr/bin/qdbus", "--system", "--literal", "com.nokia.time",
             "/com/nokia/time", "com.nokia.time.get_wall_clock_info", NULL}, "Asia/Shanghai"))
        return 0;
    say("HOT slot=%u old=%d stopped=%d pid=%d ms=%ld\n", slot, old, stopped, timed_pid, ms()-start);
    stage = slot ? RESTART : DONE;
    slot = slot == n ? 0 : slot+1;
    due = ms()+300;
    return 1;
}
