// SPDX-License-Identifier: GPL-2.0-or-later
/* A crash changes only the client and its private endpoints. The X server,
 * scanout, application hub and their hardware authority stay in place. */
extern int up_monitor(struct up_snapshot *, int);

static int jobs_keyboard_id(int pid) {
    int fd = open("/tmp/ime.pid", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return 0;
    int ok = dprintf(fd, "%d", pid) > 0;
    return !close(fd) && ok;
}

static int jobs_archive(const char *log, int pid) {
    char previous[64];
    snprintf(previous, sizeof previous, "%s.%d", log, pid);
    return !link(log, previous) && !unlink(log);
}

/* Rust bounds the wait for channel EOF. Do not discard a pending Xorg
 * receipt, or give the new worker an endpoint with an outstanding buffer. */
int up_retire_renderer(void) {
    if (gles_pid <= 1)
        return -1;
    int status;
    int pid = waitpid(gles_pid, &status, WNOHANG);
    if (!pid || (pid < 0 && errno == EINTR))
        return 0;
    if (pid != gles_pid || !WIFEXITED(status) || WEXITSTATUS(status))
        return -1;
#ifdef SHARED_SCREEN
    struct pollfd endpoint = {.fd = render_pair[1], .events = POLLIN};
    int queued;
    if (render_pair[1] < 0 || poll(&endpoint, 1, 0) != 0 || ioctl(render_pair[1], TIOCOUTQ, &queued) || queued)
        return -1;
#endif
    poll_compositor(1);
    if (gl_report.incomplete || !jobs_archive("/tmp/renderer.log", pid))
        return -1;
    say("REJOIN retired=%d idle=1\n", pid);
    gl_report = (struct gl_output){0};
    gles_pid = -1;
    return 1;
}

#ifdef PR13_OVERLAY
/* The original supervisor alone decides whether and when to respawn.
 * No blocking accept until it presents a replacement after a pidfd exit. */
int up_launcher_pending(void) {
    struct pollfd request = {.fd = jobs_socket[UP_LAUNCHER], .events = POLLIN};
    int n = poll(&request, 1, 0);
    return n == 1 && (request.revents & POLLIN) ? 1 : n == 0 ? 0 : -1;
}

int up_launcher_resume(void) {
    jobs_launcher_loss();
    return jobs_archive("/tmp/launcher.log", launcher_peer) && up_give(UP_LAUNCHER) > 1;
}
#endif

int up_reconnect(int slot, int old) {
    if (slot == UP_WM && old == compositor_pid && app_hub_pid > 1 &&
        jobs_archive("/tmp/wm.log", old) && start_renderer(0))
        return compositor_pid;
    if (slot == UP_IME && jobs_archive("/tmp/ime.log", old))
        return up_graphics(UP_IME);
    return 0;
}

int up_joined(int slot, const struct up_owner *row) {
    if (slot == UP_WM) {
        char data[32];
        int source;
        if (get("/run/wm-restarted", data, sizeof data) || !number(data, &source) ||
            source != row->inner || unlink("/run/wm-restarted"))
            return 0;
        say("REJOIN event=mcompositor-restarted pid=%d\n", source);
    }
    if (slot == UP_IME && !jobs_keyboard_id(row->inner))
        return 0;
    up_owners[slot] = row->inner;
    say("REJOIN owner=%s outer=%d inner=%d parent=%d\n", up_names[slot], row->outer, row->inner, up_pid);
    return 1;
}

int up_exited(int slot, int timeout) {
    struct pollfd handle = {.fd = jobs_handle[slot], .events = POLLIN};
    int rc = poll(&handle, 1, timeout);
    return rc < 0 || (rc && !(handle.revents & POLLIN)) ? -1 : rc;
}

int up_interrupt(int slot, int pid) {
#ifdef PR13_GRAPHICS_RECOVERY
#ifndef PROBE_KEYBOARD
#error Graphics fault injection requires the paired keyboard diagnostic
#endif
    /* Only the pidfd acquired from this original Upstart handoff is eligible. */
    if (!up_replaceable(slot) || jobs_handle[slot] < 0 || up_exited(slot, 0))
        return 0;
    char path[64], program[128] = {0};
    snprintf(path, sizeof path, "/proc/%d/exe", pid);
    if (pid <= 1 || pid != up_owners[slot] || readlink(path, program, sizeof program-1) < 1 ||
        strcmp(program, up_programs[slot]) ||
        syscall(SYS_pidfd_send_signal, jobs_handle[slot], SIGKILL, NULL, 0))
        return 0;
    say("REJOIN injected=%s pid=%d\n", up_names[slot], pid);
    return 1;
#else
    (void)slot;
    (void)pid;
    return 0;
#endif
}

int up_diagnose(int slot, int ime) {
#ifdef PR13_GRAPHICS_RECOVERY
    if (up_exited(UP_IME, 0) || up_exited(UP_WM, 0))
        return 0;
    if (slot == UP_WM) {
        process_report(compositor_pid, "RecoveredCompositor", "libmcompositor.so.1");
        process_report(compositor_pid, "RecoveredSwipe", "libnokiaswipeextension.so");
        process_report(compositor_pid, "RecoveredGraphics", "libGLESv2.so");
        process_report(gles_pid, "RecoveredFreedreno", "libgallium-25.2.7.so");
        if (!run("Recovered WM owner",
                 (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus.GetConnectionUnixProcessID", "org.maemo.mcompositor.context",
                            NULL}, NULL))
            return 0;
    } else {
        process_report(ime, "RestartedKeyboard", "libmeego-keyboard.so");
        process_report(ime, "RestartedRaster", "libfajita-raster.so");
    }
    return run(slot == UP_WM ? "Dependent IME owner" : "Recovered IME owner",
               (char *[]){"/usr/bin/qdbus", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus.GetConnectionUnixProcessID",
                          "com.meego.inputmethodpluginmanager1", NULL}, NULL);
#else
    (void)slot;
    (void)ime;
    return 0;
#endif
}

static int jobs_monitor(void) {
#ifdef PR13_GRAPHICS_RECOVERY
    if (recovery_due) {
        recovery_due = 0;
        process_report(up_owners[UP_IME], "InitialKeyboard", "libmeego-keyboard.so");
        process_report(up_owners[UP_IME], "InitialRaster", "libfajita-raster.so");
        if (!up_monitor(&up_live, 1))
            return 0;
        render_affinity();
        say("REJOIN ready=1\n");
        int fd = open("/tmp/graphics-ready", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || close(fd))
            return 0;
        return 1;
    }
#endif
    return up_monitor(&up_live, 0);
}
