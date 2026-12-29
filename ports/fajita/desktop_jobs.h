// SPDX-License-Identifier: GPL-2.0-or-later
/* Upstart replaces the old fork/exec parent. Pass the same per-client
 * descriptors once, over a root-only socket in the volatile /run. */
extern int up_channels(int);
extern int up_client(int, unsigned char, int, unsigned, unsigned);
static const struct sockaddr_un jobs_address = {.sun_family = AF_UNIX, .sun_path = "/run/up-graphics"};
static int jobs_socket = -1;

static int jobs_listen(void) {
    jobs_socket = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    return jobs_socket >= 0 && !bind(jobs_socket, (const struct sockaddr *)&jobs_address, sizeof jobs_address) &&
           !chmod(jobs_address.sun_path, 0600) && !listen(jobs_socket, 4);
}

static int jobs_poll(int fd) {
    struct pollfd event = {.fd = fd, .events = POLLIN};
    return poll(&event, 1, 6000) == 1 && (event.revents & POLLIN);
}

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

static int jobs_attach(int client, int slot, int *fds) {
    struct ucred peer;
    socklen_t len = sizeof peer;
    unsigned char request;
    char path[64], exe[64] = {0};
    if (getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &len) || len != sizeof peer ||
        !jobs_poll(client) || recv(client, &request, 1, MSG_TRUNC) != 1 ||
        !up_client(slot, request, peer.pid, peer.uid, peer.gid))
        return 0;
    snprintf(path, sizeof path, "/proc/%d/exe", peer.pid);
    if (readlink(path, exe, sizeof exe-1) <= 0 || strcmp(exe, "/init"))
        return 0;
    /* The job namespace has no writable cgroup tree. Assign the waiting
     * client in the board namespace before it starts any renderer threads. */
    const char *group = boost_group(up_programs[slot]);
    if (!cgroup_ready || !group)
        return 0;
    snprintf(path, sizeof path, "/sys/fs/cgroup/%s/cgroup.procs", group);
    int cg = open(path, O_WRONLY | O_CLOEXEC);
    if (cg < 0)
        return 0;
    int wrote = dprintf(cg, "%d", peer.pid);
    close(cg);
    if (wrote < 1 || !jobs_packet(client, slot, fds, 1))
        return 0;
    say("DESK job=%s pid=%d group=%s channels=%d\n", up_names[slot], peer.pid, group, up_channels(slot)-1);
    return peer.pid;
}

int up_give(int slot) {
    int fds[4] = {-1, -1, -1, -1};
    const char *log;
    switch (slot) {
    case UP_X:
        log = "/tmp/xserver.log";
        fds[1] = render_pair[0];
        fds[2] = scan_pair[0];
        fds[3] = raster_fd;
        break;
    case UP_WM:
        log = "/tmp/wm.log";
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
    if (!jobs_poll(jobs_socket))
        return 0;
    int client = accept4(jobs_socket, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (client < 0)
        return 0;
    fds[0] = open(log, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    int pid = fds[0] < 0 ? 0 : jobs_attach(client, slot, fds);
    if (fds[0] >= 0)
        close(fds[0]);
    close(client);
    if (slot == UP_HOME) {
        close(jobs_socket);
        jobs_socket = -1;
        unlink(jobs_address.sun_path);
    }
    return pid;
}

static int jobs_touch(void) {
    const char *path = "/proc/1/root/dev/input/pr13-touch";
    struct stat st;
    return !stat("/dev/input/pr13-touch", &st) && S_ISCHR(st.st_mode) && st.st_uid == 1000 &&
           !mknod(path, S_IFCHR | 0600, st.st_rdev) && !chown(path, 1000, 1000);
}

static int jobs_exec(int slot, const char *path, int prestart) {
    int sock = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    int fds[4] = {-1, -1, -1, -1};
    unsigned char request = slot;
    if (sock < 0 || connect(sock, (const struct sockaddr *)&jobs_address, sizeof jobs_address) ||
        send(sock, &request, 1, MSG_NOSIGNAL) != 1 || !jobs_packet(sock, slot, fds, 0) ||
        dup2(fds[0], 1) < 0 || dup2(fds[0], 2) < 0)
        return 125;
    close(sock);
    if (slot == UP_X && unshare(CLONE_NEWNET))
        return 125;
    as_user();
    switch (slot) {
    case UP_X:
        render_pair[0] = fds[1];
        scan_pair[0] = fds[2];
        raster_fd = fds[3];
        pass_screen_fds(path);
        execl(path, path, ":0", "-dpi", "254", "+bs", "-noreset", "-nocursor",
              "-fp", "built-ins", "-sigstop", (char *)NULL);
        break;
    case UP_WM:
        channel_pair[0] = fds[1];
        gl_ram = fds[2];
        bind_gles(path);
        execl(path, path, "-nohung", (char *)NULL);
        break;
    case UP_IME:
        if (setenv("QT_IM_MODULE", "MInputContext", 1) || setenv("LD_PRELOAD", RASTER_LIB, 1))
            return 125;
        /* The N9 self-composition switch yields a depth-24 window here.
         * Let the retail compositor blend the keyboard's ARGB shadow. */
        execl(path, path, "-remote-theme", "-software",
              "-graphicssystem", "raster", "-target", QT_TARGET, (char *)NULL);
        break;
    case UP_HOME:
        if (!prestart || setenv("QT_IM_MODULE", "MInputContext", 1) ||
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
