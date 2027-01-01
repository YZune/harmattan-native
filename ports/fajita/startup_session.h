/* Follow the PR1.3 group-desktop jobs,
 * using the offline desktop's service readiness in place of CELLUI_READY.
 * Signal 10 belongs to the separate PIN spinner and is never sent here. */
#ifndef PR13_UPSTART
static int mpi_fifo = -1;
#endif
static long mpi_start, mpi_home, mpi_welcome;
static int mpi_eos, mpi_error;
#ifndef PR13_OVERLAY
static long mpi_stop;
static int mpi_end;
#endif

#ifdef PR13_UPSTART
static int mpi_handle = -1, mpi_reader;
extern int up_video_end(int, int, const void *, size_t);
extern int up_ohm_poll(int);
#endif
#ifdef PR13_OVERLAY
/* The worker shares PID 1's pid namespace, never its mount namespace.
 * Follow the kernel root reference once, then reject guest symlinks. */
static int up_open_run(void) {
    int root = open("/proc/1/root", O_PATH | O_DIRECTORY | O_CLOEXEC);
    if (root < 0)
        return -1;
    int var = openat(root, "var", O_PATH | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    close(root);
    if (var < 0)
        return -1;
    int run = openat(var, "run", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    close(var);
    return run;
}

static void start_indicator(int run) {
    if (mkfifoat(run, "upstart.fifo", 0600))
        return;
    int fd = openat(run, "upstart.fifo", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return;
    struct stat st;
    int ready = !fstat(fd, &st) && S_ISFIFO(st.st_mode) && !fchown(fd, 0, 1000) && !fchmod(fd, 0620);
    if (close(fd) || !ready)
        return;
    if (start_renderer(1)) {
#else
static void start_indicator(void) {
#ifdef PR13_UPSTART
    /* Leave both ends to the PR1.3 player and its original shell reader. */
    if (mkfifo("/var/run/upstart.fifo", 0600) || chown("/var/run/upstart.fifo", 0, 1000) ||
        chmod("/var/run/upstart.fifo", 0620))
        return;
    if (start_renderer(1)) {
#else
    if (mkfifo("/var/run/upstart.fifo", 0600) || chown("/var/run/upstart.fifo", 1000, 1000))
        return;
    mpi_fifo = open("/var/run/upstart.fifo", O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (mpi_fifo >= 0 && start_renderer(1)) {
#endif
#endif
#ifdef PR13_UPSTART
        mpi_handle = syscall(SYS_pidfd_open, mpi_pid, 0);
        if (mpi_handle < 0)
            return;
#endif
        say("MPI start=%d renderer=%d\n", mpi_pid, mpi_worker);
    }
}

#ifdef PR13_OVERLAY
/* On the locked kernel PIDFD_GET_INFO accepts its original 64-byte
 * layout. The per-pidfd exit value is a wait status, even after reaping.
 * The cross musl headers predate the ioctl. */
struct mpi_pidfd_info {
    uint64_t mask, cgroup;
    uint32_t pid, tgid, ppid, ruid, rgid, euid, egid, suid, sgid, fsuid, fsgid;
    int32_t exit_code;
};
_Static_assert(sizeof(struct mpi_pidfd_info) == 64 &&
               __builtin_offsetof(struct mpi_pidfd_info, exit_code) == 60, "PIDFD_INFO_SIZE_VER0");
struct mpi_exit { int code, signal; };
extern struct mpi_exit up_mpi_exit(int);
extern int up_mpi_playing(void);
struct mpi_snapshot {
    int wave, movie, watch, decoder, sink, audio, state, result, eos, error, returned, capped;
};
extern struct mpi_snapshot up_mpi_snapshot(void);

static int pidfd_exit(int handle, struct mpi_exit *result) {
    struct pollfd child = {.fd = handle, .events = POLLIN};
    if (poll(&child, 1, 0) != 1 || !(child.revents & POLLIN))
        return 0;
    const uint64_t exit_mask = 1u << 3; /* PIDFD_INFO_EXIT */
    struct mpi_pidfd_info info = {.mask = exit_mask};
    int known = !ioctl(handle, _IOWR(0xff, 11, struct mpi_pidfd_info), &info) &&
                (info.mask & exit_mask);
    /* The player belongs to Upstart. POLLIN can precede publication of
     * PIDFD_INFO_EXIT. Keep this same pidfd until its status is available
     * or POLLHUP confirms reaping. Never infer success from EOS. */
    if (handle == mpi_handle && !known && !(child.revents & POLLHUP))
        return 0;
    *result = up_mpi_exit(known ? info.exit_code : -1);
    return 1;
}

static int indicator_gone(void) {
    struct mpi_exit result;
    if (!pidfd_exit(mpi_handle, &result))
        return 0;
    say("MPI exit status=%d signal=%d\n", result.code, result.signal);
    close(mpi_handle);
    mpi_handle = mpi_pid = -1;
    return 1;
}

static int up_owned_log(const char *path, unsigned uid, struct stat *st) {
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd >= 0 && (fstat(fd, st) || !S_ISREG(st->st_mode) || st->st_uid != uid ||
                    st->st_nlink != 1 || (st->st_mode & 0022))) {
        close(fd);
        return -1;
    }
    return fd;
}
#elif defined(PR13_UPSTART)
static int indicator_receipt(int sig, int target) {
    char path[48], buf[32];
    int pid;
    snprintf(path, sizeof path, "/run/up-signal-%d", sig);
    /* GROUP_DESKTOP_DONE is emitted with --no-wait. The matching
     * post-start may still be writing its receipt. Never resend a signal. */
    for (int i = 0; target > 1 && i < 150; i++) {
        if (!get(path, buf, sizeof buf) && number(buf, &pid) && pid == target)
            return 1;
        usleep(10000);
    }
    return 0;
}

static int indicator_signal(int sig) {
    return indicator_receipt(sig, mpi_pid) && (sig != SIGUSR2 || up_welcome());
}
#else
static int indicator_signal(int number) {
    if (mpi_pid <= 1)
        return 0;
    char name[64], line[160];
    snprintf(name, sizeof name, "/proc/%d/status", mpi_pid);
    FILE *file = fopen(name, "re");
    unsigned long mask = 0;
    if (!file)
        return 0;
    while (fgets(line, sizeof line, file))
        if (sscanf(line, "SigCgt: %lx", &mask) == 1)
            break;
    fclose(file);
    return (mask & (1UL << (number-1))) && !kill(mpi_pid, number);
}

#endif

static void start_animation(void) {
    mpi_start = ms();
#ifndef PR13_OVERLAY
    int sent = indicator_signal(MPI_WAVE);
    say("MPI animation=%d\n", sent);
#endif
    process_report(mpi_pid, "Startup", "libGLESv2.so");
    process_report(mpi_worker, "StartupRenderer", "libgallium-25.2.7.so");
}

/* Re-encode only fixed numeric diagnostics. Never copy arbitrary GL,
 * GStreamer, D-Bus or application output to the USB report. */
static void indicator_log(int renderer) {
    char line[512];
    size_t remaining = 1024;
#ifdef PR13_OVERLAY
    struct stat st;
    int log = up_owned_log(renderer ? "/tmp/mpi-render.log" : "/tmp/mpi.log", 0, &st);
    if (log < 0)
        goto incomplete;
    /* The retail first-boot wait can put the real stop after 1024 short
     * records. Keep the same maximum bytes and read the exited client's
     * entire file. The renderer still has its independent line budget. */
    if (!renderer) {
        if (st.st_size <= 0 || (uint64_t)st.st_size > remaining * (sizeof line - 1)) {
            close(log);
            goto incomplete;
        }
        remaining = st.st_size;
    }
    FILE *f = fdopen(log, "r");
    if (!f) {
        close(log);
        goto incomplete;
    }
#else
    FILE *f = fopen(renderer ? "/tmp/mpi-render.log" : "/tmp/mpi.log", "re");
    if (!f)
        return;
#endif
    /* Compare each client submission to at most one later scanout in
     * order. XSync can return just after the display reader saw the put. */
    unsigned scans[800][2];
    int count = 0;
#ifdef PR13_OVERLAY
    int fd = renderer ? -1 : up_owned_log("/tmp/mpi-scan", 0, &st);
#else
    int fd = renderer ? -1 : open("/tmp/mpi-scan", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
#endif
    if (fd >= 0) {
        ssize_t n = read(fd, scans, sizeof scans);
        if (n > 0)
            count = n / sizeof scans[0];
        close(fd);
    }
    unsigned matched[2] = {0}, total[2] = {0}, previous[2] = {0};
    unsigned changes[2] = {0}, first[2] = {0}, last[2] = {0};
    int index = 0;
    unsigned a, b, c, d, e, errors = 0, swaps = 0, textures = 0;
    while (remaining && fgets(line, sizeof line, f)) {
#ifdef PR13_OVERLAY
        if (!renderer) {
            size_t n = strlen(line);
            if (!n || n > remaining || line[n-1] != '\n')
                break;
            remaining -= n;
        } else
#endif
            --remaining;
        if (sscanf(line, "GLES swaps=%u draws=%u uploads=%u programs=%u errors=%u", &a, &b, &c, &d, &e) == 5) {
            swaps = a;
            errors |= e;
        } else if (sscanf(line, "MPI texture=%u bytes=%u", &a, &b) == 2)
            ++textures;
        else if (!strcmp(line, "MPI eos=1\n"))
            ++mpi_eos;
        else if (!strcmp(line, "MPI error=1\n"))
            ++mpi_error;
        else if (gl_log_matches(line, "MPI layer=#") || gl_log_matches(line, "MPI wave_frame=#") ||
#ifdef FAJITA_LINUX_739
                 gl_log_matches(line, "MPI expose=#") ||
                 gl_log_matches(line, "MPI events=#") ||
                 gl_log_matches(line, "MPI bus_return=#") ||
                 gl_log_matches(line, "MPI stop=#") ||
#endif
                 gl_log_matches(line, "MPI watch=#") || gl_log_matches(line, "MPI decoder=#") ||
                 gl_log_matches(line, "MPI sink=#") || gl_log_matches(line, "MPI audio=#") ||
                 gl_log_matches(line, "MPI surface=# depth=#") ||
                 gl_log_matches(line, "MPI state=# result=#") ||
                 gl_log_matches(line, "MPI movie=# span=# gap=#"))
            say("%s", line);
        else if (sscanf(line, "MPI upload=%u time=%u hash=%u", &a, &b, &c) == 3) {
            int k = !!a;
            if (!total[k]++)
                first[k] = b;
            last[k] = b;
            int shown = 0;
            for (int j = index; j < count; ++j) {
                int delay = (int)(scans[j][0]-b);
                if (delay > 180)
                    break;
                if (delay >= -2 && c && c == scans[j][1]) {
                    index = j+1;
                    ++matched[k];
                    changes[k] += c != previous[k];
                    previous[k] = c;
                    shown = 1;
                    break;
                }
            }
            if (a && (a == 1 || a == 101 || !(a % 25)))
                say("MPI frame=%u ms=%u hash=%u shown=%d\n", a, b-first[k], c, shown);
        } else if (sscanf(line, "GLES rejected=%u bytes=%u", &a, &b) == 2)
            say("MPI rejected=%u bytes=%u\n", a, b);
        else if (sscanf(line, "EGL invalid=%u", &a) == 1)
            say("MPI invalid=%u\n", a);
        else if (gl_image_release_failure(line) ||
                 strstr(line, "GLES error") || strstr(line, "GLES failed") ||
                 strstr(line, "symbol lookup error") || strstr(line, "CRITICAL"))
            ++errors;
    }
#ifdef PR13_OVERLAY
    if (!renderer) {
        int complete = !remaining && fgetc(f) == EOF && !ferror(f);
        if (fclose(f) || !complete)
            goto incomplete;
    } else
#endif
        fclose(f);
    if (!renderer)
        for (int i = 0; i < 2; ++i)
            say("MPI video=%d sent=%u matched=%u changes=%u span=%u scans=%d\n",
                i, total[i], matched[i], changes[i], last[i]-first[i], count);
    say("MPI log=%d textures=%u swaps=%u errors=%u\n", renderer, textures, swaps, errors);
#ifdef PR13_OVERLAY
    return;
incomplete:
    if (!renderer) {
        ++mpi_error;
        say("MPI log=0 incomplete=1\n");
    }
#endif
}

#ifdef PR13_GRAPHICS_RECOVERY
static int recovery_due;
#endif

static void indicator_modules(long now) {
    static int reported;
    if (mpi_welcome && !reported && now - mpi_welcome >= 1600) {
        reported = 1;
        process_report(mpi_pid, "StartupSink", "libgstximagesink.so");
        process_report(mpi_pid, "StartupDecoder", "libgstxvid.so");
        process_report(mpi_pid, "StartupMP3", "libgstnokiamp3dec.so");
        process_report(mpi_pid, "StartupSound", "libgstpulse.so");
    }
}

#ifdef PR13_OVERLAY
/* Only the outer worker and xbridge see this boot's private /run/pr13.
 * Tie the Upstart PIDs to the verified FIFO and the player's live pidfd.
 * This records a wait condition, never completion or successful playback. */
int64_t up_mpi_session_clock(void) { return ms(); }
void up_mpi_cell_wait(int reader, int player, const char *failure, const char *phase, int64_t entered) {
    struct pollfd child = {.fd = mpi_handle, .events = POLLIN};
    int64_t stamp = 0;
    if (!failure && (reader != mpi_reader || player != mpi_pid || mpi_handle < 0 ||
                     poll(&child, 1, 0) != 0))
        failure = "handoff";
    if (!failure) {
        int fd = open("/run/pr13/cell-wait", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        stamp = ms();
        if (fd < 0 || write(fd, &stamp, sizeof stamp) != sizeof stamp)
            failure = "record";
        if (fd >= 0)
            close(fd);
    }
    say("MPI cell-wait=%s recorded=%ld phase=%s entered=%ld checked=%ld\n",
        failure ? failure : "observed", failure ? 0L : (long)stamp, phase, (long)entered, ms());
}
#endif

static void poll_indicator(void) {
    static int done;
    if (!mpi_start || done)
        return;
    long now = ms();
#ifdef PR13_OVERLAY
    /* The original jobs own both signals and the stop. A submitted movie
     * frame schedules live module observation only. It proves neither the
     * sender of a signal nor successful FIFO delivery. */
    if (!indicator_gone()) {
        if (!mpi_welcome) {
            up_ohm_poll(0);
            if (!access("/tmp/mpi-playing", F_OK) && up_mpi_playing())
                mpi_welcome = now;
        }
        indicator_modules(now);
        /* The bridge has already exited. Keep this live-player snapshot
         * separate from the completed player's scanout and EOS checks. */
        static int sampled;
        if (bridge < 0 && !sampled) {
            sampled = 1;
            struct mpi_snapshot s = up_mpi_snapshot();
            say("MPI still-running wave=%d movie=%d watch=%d decoder=%d sink=%d audio=%d "
                "state=%d result=%d eos=%d error=%d returned=%d capped=%d\n",
                s.wave, s.movie, s.watch, s.decoder, s.sink, s.audio, s.state, s.result,
                s.eos, s.error, s.returned, s.capped);
        }
        return;
    }
#else
#ifdef PR13_UPSTART
    if (!mpi_welcome)
        up_ohm_poll(0);
    char result[32];
    int success = 0;
    if (!get("/run/mpi-result", result, sizeof result)) {
        struct pollfd child = {.fd = mpi_handle, .events = POLLIN};
        int gone = poll(&child, 1, 0) == 1 && (child.revents & POLLIN);
        success = mpi_stop && mpi_end && gone && !strcmp(result, "ok");
        say("DESK stopped ok=%d gone=%d requested=%d\n", !strcmp(result, "ok"), gone, !!mpi_stop);
        close(mpi_handle);
        mpi_handle = -1;
        say("MPI reaped=%d\n", success);
        mpi_pid = -1;
    }
#else
    int success = child_status(&mpi_pid, "MProgressIndicator");
#endif
    /* group-desktop.conf emits DESKTOP_READY three seconds after mthome
     * and GROUP_DESKTOP_DONE after three more one-second intervals. */
#ifdef PR13_UPSTART
    static int ready;
    if (mpi_home && !ready && !access("/run/DESKTOP_READY", F_OK)) {
        ready = 1;
        say("DESK ready ms=%ld\n", now-mpi_home);
    }
    if (ready && !mpi_welcome && !access("/run/GROUP_DESKTOP_DONE", F_OK))
#endif
    if (mpi_pid > 1 && !mpi_welcome && mpi_home && now - mpi_home >= 6000) {
#ifdef PR13_UPSTART
        say("DESK normal pid=%d sent=%d\n", launcher_pid, indicator_receipt(SIGUSR1, launcher_pid));
        int sent = indicator_signal(SIGUSR2);
        mpi_welcome = now = ms();
        say("MPI welcome=%d ms=%ld\n", sent, now-mpi_home);
#else
        mpi_welcome = now;
        say("MPI welcome=%d ms=%ld\n", indicator_signal(SIGUSR2), now-mpi_home);
#endif
    }
    indicator_modules(now);
#ifdef PR13_UPSTART
    if (mpi_reader > 1 && mpi_welcome && !mpi_end) {
        int fd = open("/run/up-video", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
        if (fd >= 0) {
            char data[256];
            ssize_t n = read(fd, data, sizeof data);
            close(fd);
            if (n > 0 && up_video_end(mpi_reader, mpi_pid, data, n)) {
                mpi_end = 1;
                say("FIFO VIDEO_END=%d player=%d\n", mpi_reader, mpi_pid);
            }
        }
    }
#else
    if (mpi_fifo >= 0 && !mpi_end) {
        char buf[128];
        ssize_t n = read(mpi_fifo, buf, sizeof buf);
        if (n >= 9 && !memcmp(buf, "VIDEO_END", 9))
            mpi_end = 1;
    }
#endif
    if (mpi_pid > 1 && !mpi_stop && (mpi_end || now - mpi_start >= 17500)) {
        mpi_stop = now;
#ifdef PR13_UPSTART
        if (syscall(SYS_pidfd_send_signal, mpi_handle, SIGTERM, NULL, 0))
            mpi_error++;
#else
        kill(mpi_pid, SIGTERM);
#endif
    }
    if (mpi_pid > 1 && mpi_stop && now - mpi_stop > 800) {
#ifdef PR13_UPSTART
        if (!syscall(SYS_pidfd_send_signal, mpi_handle, SIGKILL, NULL, 0))
            mpi_error++;
#else
        kill(mpi_pid, SIGKILL);
#endif
    }
    if (mpi_pid > 1)
        return;
#endif
    done = 1;
#ifndef PR13_UPSTART
    if (mpi_fifo >= 0)
        close(mpi_fifo);
#endif
    /* The audio monitor must observe the real end of the player even
     * when the diagnostic still has to reconnect graphics clients. */
    int fd = open("/tmp/mpi-done", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd >= 0)
        close(fd);
#ifdef PR13_OVERLAY
    say("MPI finished ms=%ld\n", now-mpi_start);
#else
    say("MPI end=%d ms=%ld\n", mpi_end, now-mpi_start);
#endif
    int battery = open("/tmp/.bmeevt", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (battery >= 0) {
        unsigned counters[4];
        if (read(battery, counters, sizeof counters) == sizeof counters)
            say("MPI charging_events=%u online_events=%u level_events=%u\n",
                counters[0], counters[1], counters[2]);
        close(battery);
    }
    indicator_log(1);
    indicator_log(0);
    say("MPI eos=%d errors=%d\n", mpi_eos, mpi_error);
#ifndef PR13_OVERLAY
    if (mpi_end && success && mpi_eos == 1 && !mpi_error) {
        say("AUDIO arm32=0\n");
#ifdef PR13_GRAPHICS_RECOVERY
        recovery_due = 1;
#endif
    }
#endif
}
