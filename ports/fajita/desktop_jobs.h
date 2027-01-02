// SPDX-License-Identifier: GPL-2.0-or-later
/* Upstart replaces the old fork/exec parent. Pass the same per-client
 * descriptors once per verified process over a root-only socket in /run. */
extern int up_channels(int);
extern int up_client(int, unsigned char, int, unsigned, unsigned, int);
extern int up_watched(int);
extern int up_graphics_init(const char *);
/* A listener per role allows the original --no-wait player and the theme
 * process to connect in either order without exchanging descriptors. */
static int jobs_socket[UP_COUNT];
extern int up_replaceable(int);
static int jobs_handle[UP_COUNT];

static struct sockaddr_un jobs_address(int slot) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    snprintf(address.sun_path, sizeof address.sun_path, "/run/up-graphics-%d", slot);
    return address;
}

static int jobs_listen(void) {
    for (int slot = 0; slot < UP_COUNT; slot++) {
        jobs_handle[slot] = -1;
        if (!*up_names[slot] || up_channels(slot) < 1)
            continue;
        struct sockaddr_un address = jobs_address(slot);
        int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (fd < 0 || bind(fd, (const struct sockaddr *)&address, sizeof address) ||
            chmod(address.sun_path, 0600) || listen(fd, 1))
            return 0;
        jobs_socket[slot] = fd;
    }
    return 1;
}

static int jobs_poll(int fd) {
    struct pollfd event = {.fd = fd, .events = POLLIN};
    return poll(&event, 1, 6000) == 1 && (event.revents & POLLIN);
}

#ifdef PR13_OVERLAY
/* The guest shares /tmp with the worker. Retail post-stop can already
 * have rotated the X log, so keep the server's separate stderr as well. */
size_t up_job_tail(const char *path, unsigned uid, unsigned char *data, size_t size) {
    struct stat st;
    int fd = up_owned_log(path, uid, &st);
    if (fd < 0)
        return 0;
    ssize_t n = pread(fd, data, size, st.st_size > (off_t)size ? st.st_size - (off_t)size : 0);
    close(fd);
    return n > 0 ? (size_t)n : 0;
}

void up_graphics_report(const char *job, const char *errors, const char *log, int status, int signal) {
    say("DESK %s stderr=%s log=%s status=%d signal=%d\n", job, errors, log, status, signal);
}

void up_job_report(const char *stage, const char *job, const char *phase, int status, int signal) {
    say("UP %s-tail=%s phase=%s status=%d signal=%d\n", stage, job, phase, status, signal);
}

#ifdef DESKTOP_CHECK
const int up_file_log = 1;
#else
const int up_file_log = 0;
#endif
/* Hold the checked inode across both initctl commands. The caller supplies
 * the read bound and verifies both the file extent and the timestamps. */
int up_event_open(const char *path, int64_t *offset) {
    struct stat st;
    int fd = up_owned_log(path, 0, &st);
    if (fd >= 0)
        *offset = st.st_size;
    return fd;
}

ssize_t up_event_read(int fd, int64_t offset, unsigned char *data, size_t size, int64_t *end) {
    struct stat st;
    ssize_t n = -1;
    if (fstat(fd, &st) == 0) {
        *end = st.st_size;
        n = pread(fd, data, size, offset);
    }
    close(fd);
    return n;
}

void up_shutdown_events(int marker, int matched, const char *order, const char *bus) {
    say("UP shutdown-events=%d matched=%d order=%s bus=%s\n", marker, matched, order, bus);
}
#endif

/* The caller owns every sent fd. A receiver keeps its CLOEXEC copies
 * only until the ordinary board ABI duplicates them into the retail task. */
static int jobs_packet(int socket_fd, unsigned char slot, int *fds, int sending) {
    int count = up_channels(slot);
    if (count < 1 || count > 4)
        return 0;
    unsigned char code = slot;
    size_t bytes = count * sizeof *fds;
    union { struct cmsghdr header; unsigned char raw[CMSG_SPACE(4 * sizeof(int))]; } control = {0};
    struct iovec vec = {.iov_base = &code, .iov_len = 1};
    struct msghdr msg = {.msg_iov = &vec, .msg_iovlen = 1,
                         .msg_control = &control, .msg_controllen = CMSG_SPACE(bytes)};
    struct cmsghdr *c = CMSG_FIRSTHDR(&msg);
    if (sending) {
        c->cmsg_level = SOL_SOCKET;
        c->cmsg_type = SCM_RIGHTS;
        c->cmsg_len = CMSG_LEN(bytes);
        memcpy(CMSG_DATA(c), fds, bytes);
        return sendmsg(socket_fd, &msg, MSG_NOSIGNAL) == 1;
    }
    if (!jobs_poll(socket_fd) || recvmsg(socket_fd, &msg, MSG_CMSG_CLOEXEC) != 1 ||
        code != slot || (msg.msg_flags & (MSG_CTRUNC | MSG_TRUNC)) || !(c = CMSG_FIRSTHDR(&msg)) ||
        c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS || c->cmsg_len != CMSG_LEN(bytes) ||
        msg.msg_controllen != CMSG_SPACE(bytes))
        return 0;
    memcpy(fds, CMSG_DATA(c), bytes);
    return 1;
}

#ifdef PR13_OVERLAY
/* The worker and the signal job see the same inner PID. A pidfs inode
 * on the pinned 64-bit kernel belongs to the process, even across opens.
 * Publish only the first peer before releasing it from jobs_packet. */
#define LAUNCHER_OWNER "/run/launcher-owner"
static int launcher_peer;
static int jobs_launcher_owner(int handle, int pid, int publish) {
    struct stat st;
    if (pid <= 1 || fstat(handle, &st) || !st.st_ino)
        return 0;
    const uint64_t id[] = {(uint64_t)pid, st.st_dev, st.st_ino};
    int fd = publish ? open(LAUNCHER_OWNER, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600)
                     : up_owned_log(LAUNCHER_OWNER, 0, &st);
    if (fd < 0)
        return 0;
    uint64_t saved[3];
    int ok = publish ? write(fd, id, sizeof id) == sizeof id :
                       st.st_size == sizeof saved && (st.st_mode & 0777) == 0600 &&
                       read(fd, saved, sizeof saved) == sizeof saved && !memcmp(saved, id, sizeof id);
    return !close(fd) && ok;
}

int jobs_launcher_exit(int pid, struct mpi_exit *result) {
    return pid > 1 && pid == launcher_peer && jobs_handle[UP_LAUNCHER] >= 0 &&
           pidfd_exit(jobs_handle[UP_LAUNCHER], result);
}

static void jobs_launcher_loss(void) {
    struct mpi_exit result;
    if (jobs_launcher_exit(launcher_peer, &result))
        say("EXIT applauncherd=%d status=%d signal=%d\n", launcher_peer, result.code, result.signal);
}

static void jobs_launcher_report(void) {
    char value[32];
    int target;
    jobs_launcher_loss();
    int sent = !get("/run/up-signal-10", value, sizeof value) && number(value, &target) &&
               target > 1 && target == launcher_pid;
    say("LAUNCHER_SIGNAL pid=%d sent=%d\n", launcher_pid, sent);
}
#endif

static int jobs_attach(int client, int slot, int *fds) {
    struct ucred peer;
    socklen_t len = sizeof peer;
    unsigned char request;
    int again = jobs_handle[slot] >= 0;
    char path[64], exe[64] = {0};
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) || len != sizeof peer ||
        !jobs_poll(client) || recv(client, &request, 1, MSG_TRUNC) != 1 ||
        !up_client(slot, request, peer.pid, peer.uid, peer.gid, again))
        return 0;
    snprintf(path, sizeof path, "/proc/%d/exe", peer.pid);
    ssize_t length = readlink(path, exe, sizeof exe-1);
    if (length <= 0 || length >= (ssize_t)sizeof exe-1 || !up_graphics_init(exe))
        return 0;
#ifdef PR13_OVERLAY
    /* The guest's /init is a file bind. Verify both the peer's root and
     * the executable behind the procfs link before passing descriptors. */
    struct stat running, adapter;
    if (!up_guest_root(AT_FDCWD, peer.pid) || stat(path, &running) || stat("/init", &adapter) ||
        running.st_dev != adapter.st_dev || running.st_ino != adapter.st_ino)
        return 0;
#endif
    /* The job namespace has no writable cgroup tree. Assign the waiting
     * client in the board namespace before it starts any renderer threads. */
    const char *group = boost_group(up_programs[slot]);
    if (group) {
        if (!cgroup_ready)
            return 0;
        snprintf(path, sizeof path, "/sys/fs/cgroup/%s/cgroup.procs", group);
        int cg = open(path, O_WRONLY | O_CLOEXEC);
        if (cg < 0)
            return 0;
        int wrote = dprintf(cg, "%d", peer.pid);
        close(cg);
        if (wrote < 1)
            return 0;
    }
    int watched = up_watched(slot);
    int handle = -1;
#ifdef PR13_OVERLAY
    if (slot == UP_LAUNCHER) {
        /* SO_PEERPIDFD on the locked kernel, before musl exposed its name.
         * This refers to the connecting process even if its PID was reused. */
        len = sizeof handle;
        if (getsockopt(client, SOL_SOCKET, 77, &handle, &len) || len != sizeof handle)
            return 0;
    } else
#endif
    if (watched)
        handle = syscall(SYS_pidfd_open, peer.pid, 0);
    if ((watched && handle < 0) ||
#ifdef PR13_OVERLAY
        (slot == UP_LAUNCHER && !again && !jobs_launcher_owner(handle, peer.pid, 1)) ||
#endif
        !jobs_packet(client, slot, fds, 1)) {
        if (handle >= 0)
            close(handle);
        return 0;
    }
#ifdef PR13_OVERLAY
    if (slot == UP_LAUNCHER)
        launcher_peer = peer.pid;
#endif
    if (again)
        close(jobs_handle[slot]);
    jobs_handle[slot] = handle;
    say("%s job=%s pid=%d group=%s channels=%d\n", again ? "REJOIN" : "DESK", up_names[slot],
        peer.pid, group ? group : "default", up_channels(slot)-1);
    return peer.pid;
}

int up_give(int slot) {
#ifdef PR13_EARLY_RADIO
    cellular_progress();
#endif
    int fds[4] = {-1, -1, -1, -1};
    const char *log;
    switch (slot) {
    case UP_X:
        log = "/tmp/xserver.log";
        fds[1] = render_pair[0];
        fds[2] = scan_pair[0];
        fds[3] = raster_fd;
        break;
    case UP_THEME: log = "/tmp/theme.log"; break;
    case UP_LAUNCHER: log = "/tmp/launcher.log"; break;
    case UP_SYSUI: log = "/tmp/sysuid.log"; break;
#ifdef WITH_FEEDBACK
    case UP_IMM: log = "/tmp/imm.log"; break;
    case UP_NGF: log = "/tmp/ngf.log"; break;
    case UP_MFD: log = "/tmp/mfd.log"; break;
#endif
    case UP_PLAYER:
    case UP_WM:
        log = slot == UP_PLAYER ? "/tmp/mpi.log" : "/tmp/wm.log";
        fds[1] = channel_pair[0];
        fds[2] = gl_ram;
        break;
    case UP_IME:
        log = "/tmp/ime.log";
        break;
    case UP_HOME:
        log = "/tmp/home.log";
        fds[1] = card_pair[0];
        break;
    default:
        return 0;
    }
    if (!jobs_poll(jobs_socket[slot]))
        return 0;
    int client = accept4(jobs_socket[slot], NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (client < 0)
        return 0;
    fds[0] = open(log, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    int pid = fds[0] < 0 ? 0 : jobs_attach(client, slot, fds);
    if (fds[0] >= 0)
        close(fds[0]);
    close(client);
    if (pid > 1 && up_watched(slot))
        return pid;
    close(jobs_socket[slot]);
    jobs_socket[slot] = -1;
    struct sockaddr_un address = jobs_address(slot);
    unlink(address.sun_path);
    return pid;
}

static int jobs_touch(void) {
    const char *path = "/proc/1/root/dev/input/pr13-touch";
    struct stat st;
    return !stat("/dev/input/pr13-touch", &st) && S_ISCHR(st.st_mode) && st.st_uid == 1000 &&
           !mknod(path, S_IFCHR | 0600, st.st_rdev) && !chown(path, 1000, 1000);
}

static int jobs_signal(const char *job, const char *value) {
    extern int up_signal(const char *, const char *, int *);
    int pid;
    int sig = up_signal(job, value, &pid);
    if (sig < 1)
        return 125;
    int handle = syscall(SYS_pidfd_open, pid, 0);
    char path[64], exe[128] = {0};
    snprintf(path, sizeof path, "/proc/%d/exe", pid);
    if (handle < 0 || readlink(path, exe, sizeof exe-1) <= 0 ||
        strcmp(exe, sig == SIGUSR1 ? LAUNCHER : MPI_PROGRAM))
        return 125;
    snprintf(path, sizeof path, "/proc/%d/status", pid);
    FILE *file = fopen(path, "re");
    unsigned long caught = 0;
    char line[160];
    int parent = 0;
    if (!file)
        return 125;
    while (fgets(line, sizeof line, file)) {
        sscanf(line, "SigCgt: %lx", &caught);
        sscanf(line, "PPid: %d", &parent);
    }
    fclose(file);
    if (parent != 1 || !(caught & (1UL << (sig-1))))
        return 125;
    snprintf(path, sizeof path, "/run/up-signal-%d", sig);
    const int flags = O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW;
    int fd = -1;
#ifdef PR13_OVERLAY
    /* Only the original launcher reserves its one delivery before signalling.
     * A failed send leaves an empty, unacknowledged receipt. */
    if (sig == SIGUSR1 && (!jobs_launcher_owner(handle, pid, 0) || (fd = open(path, flags, 0600)) < 0))
        return 125;
#endif
    if (syscall(SYS_pidfd_send_signal, handle, sig, NULL, 0))
        return 125;
    close(handle);
    if (fd < 0)
        fd = open(path, flags, 0600);
    return fd >= 0 && dprintf(fd, "%d\n", pid) > 0 && !close(fd) ? 0 : 125;
}

static int jobs_exec(int slot, const char *path, int prestart, int boot_mode) {
    struct sockaddr_un address = jobs_address(slot);
    int sock = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    int fds[4] = {-1, -1, -1, -1};
    unsigned char request = slot;
#ifdef PR13_OVERLAY
    if (slot == UP_LAUNCHER && boot_mode == 2)
        request |= 0x80;
#endif
    if (sock < 0 || connect(sock, (const struct sockaddr *)&address, sizeof address) ||
        send(sock, &request, 1, MSG_NOSIGNAL) != 1 || !jobs_packet(sock, slot, fds, 0) ||
        dup2(fds[0], 1) < 0 || dup2(fds[0], 2) < 0)
        return 125;
    close(sock);
    if (slot == UP_X && unshare(CLONE_NEWNET))
        return 125;
    if (slot == UP_SYSUI && !panel_namespace())
        return 125;
    as_user();
    switch (slot) {
    case UP_THEME:
        execl(path, path, (char *)NULL);
        break;
    case UP_SYSUI:
        if (setenv("QT_IM_MODULE", "MInputContext", 1) || setenv("PULSE_DBUS_SERVER", VOLUME_ADDRESS, 1) ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-qmkeys.so " RASTER_LIB, 1))
            return 125;
        execl(path, path, "-graphicssystem", "raster", "-target", QT_TARGET, (char *)NULL);
        break;
    case UP_LAUNCHER:
        if (!boot_mode || setenv("QT_IM_MODULE", "MInputContext", 1) ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-session.so /usr/lib/libfajita-dcp.so" RASTER_EXTRA, 1))
            return 125;
        if (boot_mode == 2)
            execl(path, path, "                                                  ", (char *)NULL);
        else
            execl(path, path, "--boot-mode", "                                                  ", (char *)NULL);
        break;
#ifdef WITH_FEEDBACK
    case UP_IMM:
        execl(path, path, "--no-fork", (char *)NULL);
        break;
    case UP_NGF:
        execl(path, path, (char *)NULL);
        break;
    case UP_MFD:
        execl(path, path, "--log", "--syslog", (char *)NULL);
        break;
#endif
    case UP_X:
        render_pair[0] = fds[1];
        scan_pair[0] = fds[2];
        raster_fd = fds[3];
        pass_screen_fds(path);
        execl(path, path, ":0", "-dpi", "254", "+bs", "-noreset", "-nocursor",
#ifdef PR13_OVERLAY
              /* Retail xomap uses the shared RAM path. Its guest /var/log
               * belongs to root and this server already runs as user. */
              "-logfile", "/tmp/Xorg.0.log",
#endif
              "-fp", "built-ins", "-sigstop", (char *)NULL);
        break;
    case UP_PLAYER:
    case UP_WM:
        channel_pair[0] = fds[1];
        gl_ram = fds[2];
        bind_gles(path);
        execl(path, path, slot == UP_PLAYER ? NULL : "-nohung", (char *)NULL);
        break;
    case UP_IME: {
#ifdef KEYBOARD_SLIDE
        const char *preload = RASTER_LIB " /usr/lib/libfajita-slide-check.so";
#else
        const char *preload = RASTER_LIB;
#endif
        if (setenv("QT_IM_MODULE", "MInputContext", 1) || setenv("LD_PRELOAD", preload, 1))
            return 125;
        /* The N9 self-composition switch yields a depth-24 window here.
         * Let the retail compositor blend the keyboard's ARGB shadow. */
        execl(path, path, "-remote-theme", "-software",
              "-graphicssystem", "raster", "-target", QT_TARGET, (char *)NULL);
        break;
    }
    case UP_HOME:
        if (!prestart || setenv("QT_IM_MODULE", "MInputContext", 1) ||
            setenv("QT_GRAPHICSSYSTEM", "raster", 1) ||
            setenv("LD_PRELOAD", "/usr/lib/libfajita-paint.so" RASTER_EXTRA " /usr/lib/fajita-app-gl/libGLESv2.so", 1) ||
            setenv("FAJITA_APP_GL_PRELOAD", "1", 1))
            return 125;
        pass_card_socket(fds[1]);
        execl(path, path, "-remote-theme", "-upstart", "-graphicssystem", "raster",
              "-target", QT_TARGET, "-fullscreen", "-prestart", (char *)NULL);
        break;
    }
    return 127;
}
