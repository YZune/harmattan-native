/* Follow the PR1.3 group-desktop jobs,
 * using the offline desktop's service readiness in place of CELLUI_READY.
 * Signal 10 belongs to the separate PIN spinner and is never sent here. */
#ifndef PR13_UPSTART
static int mpi_fifo = -1;
#endif
static long mpi_start, mpi_home, mpi_welcome, mpi_stop;
static int mpi_end, mpi_eos, mpi_error;

#ifdef PR13_UPSTART
static int mpi_handle = -1, mpi_reader;
extern int up_video_end(int, int, const void *, size_t);
extern int up_ohm_poll(int);
#endif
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
#ifdef PR13_UPSTART
        mpi_handle = syscall(SYS_pidfd_open, mpi_pid, 0);
        if (mpi_handle < 0)
            return;
#endif
        say("MPI start=%d renderer=%d\n", mpi_pid, mpi_worker);
    }
}

#ifdef PR13_UPSTART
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
#ifdef PR13_WCN_DESKTOP
    return (sig != SIGUSR2 || up_welcome()) && indicator_receipt(sig, mpi_pid);
#else
    return indicator_receipt(sig, mpi_pid) && (sig != SIGUSR2 || up_welcome());
#endif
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
    int sent = indicator_signal(MPI_WAVE);
    say("MPI animation=%d\n", sent);
    process_report(mpi_pid, "Startup", "libGLESv2.so");
    process_report(mpi_worker, "StartupRenderer", "libgallium-25.2.7.so");
}

/* Re-encode only fixed numeric diagnostics. Never copy arbitrary GL,
 * GStreamer, D-Bus or application output to the USB report. */
static void indicator_log(int renderer) {
    FILE *f = fopen(renderer ? "/tmp/mpi-render.log" : "/tmp/mpi.log", "re");
    if (!f)
        return;
    /* Compare each client submission to at most one later scanout in
     * order. XSync can return just after the display reader saw the put. */
    unsigned scans[800][2];
    int count = 0;
    int fd = renderer ? -1 : open("/tmp/mpi-scan", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd >= 0) {
        ssize_t n = read(fd, scans, sizeof scans);
        if (n > 0)
            count = n / sizeof scans[0];
        close(fd);
    }
    unsigned matched[2] = {0}, total[2] = {0}, previous[2] = {0};
    unsigned changes[2] = {0}, first[2] = {0}, last[2] = {0};
    int index = 0;
    char line[512];
    unsigned a, b, c, d, e, errors = 0, swaps = 0, textures = 0;
    for (int i = 0; i < 1024 && fgets(line, sizeof line, f); ++i) {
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
    fclose(f);
    if (!renderer)
        for (int i = 0; i < 2; ++i)
            say("MPI video=%d sent=%u matched=%u changes=%u span=%u scans=%d\n",
                i, total[i], matched[i], changes[i], last[i]-first[i], count);
    say("MPI log=%d textures=%u swaps=%u errors=%u\n", renderer, textures, swaps, errors);
}

#ifdef PR13_GRAPHICS_RECOVERY
static int recovery_due;
#endif

static void poll_indicator(void) {
    static int reported, done;
    if (!mpi_start || done)
        return;
    long now = ms();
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
    if (mpi_welcome && !reported && now - mpi_welcome >= 1600) {
        reported = 1;
        process_report(mpi_pid, "StartupSink", "libgstximagesink.so");
        process_report(mpi_pid, "StartupDecoder", "libgstxvid.so");
        process_report(mpi_pid, "StartupMP3", "libgstnokiamp3dec.so");
        process_report(mpi_pid, "StartupSound", "libgstpulse.so");
    }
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
    say("MPI end=%d ms=%ld\n", mpi_end, now-mpi_start);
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
    if (mpi_end && success && mpi_eos == 1 && !mpi_error) {
        say("AUDIO arm32=0\n");
#ifdef PR13_GRAPHICS_RECOVERY
        recovery_due = 1;
#endif
    }
}
