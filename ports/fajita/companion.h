/* SPDX-License-Identifier: GPL-2.0-only */
/* Separate, authenticated ACM channels on an opt-in paired desktop.
 * The worker owns USB, encoding and files. Only authenticated contact reports can reach the panel path. */
#if !defined(WITH_MCOMPOSITOR) || defined(UI_CHECK) || defined(WITH_WEB)
#error "Use an isolated interactive desktop for the Mac companion"
#endif
#include <dlfcn.h>
#include <grp.h>
#include <pthread.h>
#include <linux/futex.h>
#include <linux/if_alg.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <termios.h>
#include "companion_files.h"
#include "companion_preview.h"
#include "companion_touch.h"

struct share_packet {
    char magic[4];
    unsigned char nonce[16];
    uint32_t seq, op, arg, size;
};
_Static_assert(sizeof(struct share_packet) == 36, "wire header");

static struct {
    int request, online, reader;
    long until;
    struct preview preview;
    unsigned char pixels[W*H*4];
} *mirror;

static struct pointer_state pointer_state;

/* No privileged descriptors are handed to the USB worker. The local
 * socket carries a fixed contact report and an acknowledgement from
 * the display thread after delivery to the normal panel path. */
static int pointer_service(void) {
    if (pointer_fd < 0)
        return 0;
#ifdef WITH_RESIDENT
    if (ready && !guard.first && !__atomic_load_n(&mirror->online, __ATOMIC_RELAXED))
        __atomic_store_n(&mirror->online, 1, __ATOMIC_RELEASE);
#endif
    long now = msec();
    int available = ready && !guard.first && !panel.ignore && panel.primary < 0 &&
                    now < __atomic_load_n(&mirror->until, __ATOMIC_ACQUIRE);
    for (int i = 0; i < panel.count; ++i)
        if (panel.slot[i].id >= 0)
            available = 0;
    if (pointer_state.enabled && (!available || (pointer_state.count && now >= pointer_state.deadline)))
        pointer_stop(&pointer_state, &finger);
    struct pointer_message msg;
    ssize_t n = recv(pointer_fd, &msg, sizeof msg, MSG_DONTWAIT);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return 0;
    if (n == sizeof msg) {
        int status = pointer_apply(&pointer_state, &finger, &msg, now, available);
        if (status)
            pointer_stop(&pointer_state, &finger);
#ifdef WITH_RESIDENT
        if (msg.phase == UINT32_MAX)
            status = -1; /* Relay barrier between two independent workers. */
#endif
        if (send(pointer_fd, &status, sizeof status, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof status)
            return !status && msg.phase >= POINTER_DOWN && msg.phase <= POINTER_UP;
    }
    pointer_stop(&pointer_state, &finger);
    close(pointer_fd);
    pointer_fd = -1;
    return 0;
}

static void share_wake(int *word) {
    syscall(SYS_futex, word, FUTEX_WAKE, 1, NULL, NULL, 0);
}

static int share_wait(int *word, int expected, long end) {
    long left = end - msec();
    if (left <= 0)
        return 0;
    struct timespec timeout = {left / 1000, left % 1000 * 1000000};
    syscall(SYS_futex, word, FUTEX_WAIT, expected, &timeout, NULL, 0);
    return 1;
}

/* Called by the writer after a successful flip, or with an empty queue
 * for a screenshot / first frame. Never sample a pending or inactive page. */
static void share_page(const unsigned char *pixels, struct rows rows) {
    static int writer = 2, last = -1;
    static unsigned flip;
    int request = __atomic_load_n(&mirror->request, __ATOMIC_ACQUIRE);
    if (!request && (!pixels || msec() >= __atomic_load_n(&mirror->until, __ATOMIC_ACQUIRE)))
        return;
    if (!front_active())
        return;
    const unsigned char *front = pages.data[pages.front];
    if (request == 1) {
        for (int y = 0; y < H; ++y)
            memcpy(mirror->pixels + y*W*4, front + y*stride, W*4);
    } else {
        /* Rebuild once from the active page after a gap. During motion
         * the exact rows just copied to scanout are still CPU accessible. */
        if (!pixels || last < 0 || flip + 1 != pages.flips) {
            pixels = front;
            rows = (struct rows){0, H};
        }
        preview_publish(&mirror->preview, &writer, &last, pixels, stride, rows);
        flip = pages.flips;
        share_wake(&mirror->preview.mailbox);
    }
    if (request) {
        __atomic_store_n(&mirror->request, 0, __ATOMIC_RELEASE);
        share_wake(&mirror->request);
    }
}

extern int compress2(unsigned char *, unsigned long *, const unsigned char *, unsigned long, int);
static size_t (*share_zstd)(void *, size_t, const void *, size_t, int);

/* PREVIEW bit 0 accepts Zstandard, bit 1 already has an image. Long poll
 * only on follow-up requests, returning an authenticated empty heartbeat. */
static int share_capture(unsigned step, unsigned flags, unsigned char *out, unsigned *size, unsigned *codec) {
    long now = msec();
    int follow = step == 3 && (flags & 2) &&
                 now < __atomic_load_n(&mirror->until, __ATOMIC_ACQUIRE);
    /* Keep publishing while a large response is still in transit. A
     * screenshot can consume a flip, so invalidate the preview there. */
    __atomic_store_n(&mirror->until, step == 3 ? now + 2500 : 0, __ATOMIC_RELEASE);
    if (!follow) {
        __atomic_store_n(&mirror->request, step, __ATOMIC_RELEASE);
        while (__atomic_load_n(&mirror->request, __ATOMIC_ACQUIRE))
            if (!share_wait(&mirror->request, step, now + 2500))
                return ETIMEDOUT;
    }
    const unsigned char *data = mirror->pixels;
    unsigned length = sizeof mirror->pixels;
    if (step == 3) {
        while (!preview_take(&mirror->preview, &mirror->reader)) {
            int pending = __atomic_load_n(&mirror->preview.mailbox, __ATOMIC_ACQUIRE);
            if (!(pending & PREVIEW_NEW) && !share_wait(&mirror->preview.mailbox, pending, now + 100))
                return follow ? 0 : EIO;
        }
        data = mirror->preview.frame[mirror->reader];
        length = PREVIEW_BYTES;
        if ((flags & 1) && share_zstd) {
            size_t n = share_zstd(out, SHARE_LIMIT, data, length, 1);
            if (n && n <= SHARE_LIMIT) {
                *codec = 1;
                *size = n;
                return 0;
            }
        }
    }
    unsigned long n = SHARE_LIMIT;
    if (compress2(out, &n, data, length, 1))
        return EIO;
    *size = n;
    return 0;
}

/* Only aggregate, read-only PR1.3 media counts. No host-supplied query. */
static int share_count(unsigned op, unsigned *count) {
    const char *query = op == SHARE_PHOTOS ?
        "SELECT COUNT(?u) WHERE { ?u a nmm:Photo ; tracker:available true }" :
        "SELECT COUNT(?u) WHERE { ?u a nmm:MusicPiece ; tracker:available true }";
    int p[2], status;
    if (pipe2(p, O_CLOEXEC))
        return EIO;
    pid_t child = fork();
    if (!child) {
        alarm(4);
        if (dup2(p[1], 1) >= 0)
            execl("/usr/bin/tracker-sparql", "tracker-sparql", "--query", query, (char *)NULL);
        _exit(1);
    }
    close(p[1]);
    char buf[256] = {0};
    int ok = child > 0 && waitpid(child, &status, 0) == child && !status &&
             read(p[0], buf, sizeof buf - 1) > 0 && sscanf(buf, "Results: %u", count) == 1;
    close(p[0]);
    return ok ? 0 : EIO;
}

static int share_io(int fd, void *data, unsigned n, int sending) {
    unsigned char *p = data;
    while (n) {
        struct pollfd tty = {fd, sending ? POLLOUT : POLLIN, 0};
        if (poll(&tty, 1, 10000) != 1 || !(tty.revents & tty.events))
            return 0;
        ssize_t result = sending ? write(fd, p, n) : read(fd, p, n);
        if (result < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (result <= 0)
            return 0;
        n -= result;
        p += result;
    }
    return 1;
}

static int share_mac(int hash, const struct share_packet *head, const unsigned char *data,
                     unsigned char tag[32]) {
    int fd = accept4(hash, NULL, NULL, SOCK_CLOEXEC);
    if (fd < 0)
        return 0;
    unsigned n = head->size;
    int ok = send(fd, head, sizeof *head, n ? MSG_MORE : 0) == sizeof *head;
    while (ok && n) {
        unsigned part = n > 32768 ? 32768 : n;
        ok = send(fd, data, part, n > part ? MSG_MORE : 0) == part;
        data += part;
        n -= part;
    }
    ok = ok && read(fd, tag, 32) == 32;
    close(fd);
    return ok;
}

/* The touch ACM function is independent of large preview and file
 * transfers. Bind every contact to this data session and direction. */
enum { POINTER_RELAY = 3 };
static struct {
    int tty, hash;
    unsigned char nonce[16];
} pointer_usb;

static void *pointer_worker(void *unused) {
    (void)unused;
    int tty = pointer_usb.tty;
    for (unsigned seq = 1; seq; ++seq) {
        struct pollfd wait = {tty, POLLIN, 0};
        struct share_packet h;
        struct pointer_message msg = {0};
        unsigned char tag[32], expected[32], *data = (unsigned char *)msg.xy;
        if (poll(&wait, 1, -1) <= 0 || !share_io(tty, &h, sizeof h, 0) ||
            memcmp(h.magic, "HT01", 4) || memcmp(h.nonce, pointer_usb.nonce, 16) ||
            h.seq != seq || h.arg > 2 || h.size != h.arg*4 ||
            !share_io(tty, data, h.size, 0) || !share_io(tty, tag, sizeof tag, 0) ||
            !share_mac(pointer_usb.hash, &h, data, expected))
            break;
        unsigned diff = 0;
        for (unsigned i = 0; i < sizeof tag; ++i)
            diff |= tag[i] ^ expected[i];
        if (diff)
            break;
        msg.phase = h.op;
        msg.count = h.arg;
        int status;
        if (send(POINTER_RELAY, &msg, sizeof msg, MSG_NOSIGNAL) != sizeof msg ||
            recv(POINTER_RELAY, &status, sizeof status, 0) != sizeof status)
            break;
        memcpy(h.magic, "HA01", 4);
        h.op = status;
        h.arg = h.size = 0;
        if (!share_mac(pointer_usb.hash, &h, data, tag) ||
            !share_io(tty, &h, sizeof h, 1) || !share_io(tty, tag, sizeof tag, 1))
            break;
    }
    close(POINTER_RELAY);
    close(tty);
    return NULL;
}

enum { SHARE_RECONNECT = 42, SHARE_PING = SHARE_TRACKS + 1, SHARE_STORAGE };

static void share_serve(int tty, int hash, int root, int reconnect) {
    unsigned char *body = malloc(SHARE_LIMIT + SHARE_PATH), tag[32], expected[32], nonce[16];
    char hello[4];
    struct pollfd poller = {tty, POLLIN, 0};
#ifdef WITH_RESIDENT
    const char *magic = "HD01";
#else
    const char *magic = "HC01";
#endif
    if (!body || (!reconnect && (poll(&poller, 1, -1) <= 0 || !share_io(tty, hello, 4, 0) ||
        memcmp(hello, magic, 4))) || syscall(SYS_getrandom, nonce, 16, 0) != 16 ||
        !share_io(tty, nonce, 16, 1))
        return;
    pthread_t controls;
    pointer_usb.hash = hash;
    memcpy(pointer_usb.nonce, nonce, 16);
    if (pthread_create(&controls, NULL, pointer_worker, NULL))
        return;
    int kib = 0;
    for (unsigned seq = 1; seq; ++seq) {
        struct share_packet h;
        if (poll(&poller, 1, -1) <= 0 || !share_io(tty, h.magic, 4, 0))
            return;
#ifdef WITH_RESIDENT
        /* Closing an ACM client need not disconnect the USB gadget. Only
         * accept a fresh handshake at a packet boundary, never in a file. */
        if (!memcmp(h.magic, magic, 4))
            _exit(SHARE_RECONNECT);
#endif
        if (!share_io(tty, (unsigned char *)&h + 4, sizeof h - 4, 0) ||
            memcmp(h.magic, "HC01", 4) || memcmp(nonce, h.nonce, 16) || h.seq != seq ||
            h.size > SHARE_LIMIT + SHARE_PATH || !share_io(tty, body, h.size, 0) ||
            !share_io(tty, tag, 32, 0) || !share_mac(hash, &h, body, expected))
            return;
        unsigned diff = 0;
        for (unsigned i = 0; i < 32; i++)
            diff |= tag[i] ^ expected[i];
        if (diff)
            return;
        unsigned n = 0, arg = 0;
        int error = EINVAL;
        int preview = h.op == SHARE_PREVIEW && !h.size && h.arg <= 3;
        if (h.op == SHARE_PING && !h.arg && h.size == 16) {
            n = h.size;
            error = 0;
        } else if (h.op == SHARE_STORAGE && !h.arg && !h.size) {
            kib = !access("/run/mydocs-persistent", F_OK);
            arg = kib;
            error = 0;
        } else if (preview) {
            error = share_capture(3, h.arg, body, &n, &arg);
        } else if (h.op >= SHARE_LS && h.op <= SHARE_DELETE) {
            error = share_files(root, h.op, body, h.arg, h.size, body, &n);
            arg = share_capacity(share_space(root), kib);
        } else if (!h.size && !h.arg) {
            if (h.op == SHARE_SCREEN)
                error = share_capture(1, 0, body, &n, &arg);
            else if (h.op == SHARE_PHOTOS || h.op == SHARE_TRACKS)
                error = share_count(h.op, &arg);
        }
        memcpy(h.magic, "HR01", 4);
        h.op = error;
        h.arg = arg;
        h.size = error ? 0 : n;
        /* After a timeout the producer may still own the pixel buffer. */
        if (!share_mac(hash, &h, body, tag) || !share_io(tty, &h, sizeof h, 1) ||
            !share_io(tty, body, h.size, 1) || !share_io(tty, tag, 32, 1) || error == ETIMEDOUT)
            return;
        if (preview) {
            /* Count inactivity from the completed reply. Never revive an
             * expired buffer after a stalled host or cable. */
            long idle = msec() + 250;
            if (idle < __atomic_load_n(&mirror->until, __ATOMIC_ACQUIRE))
                __atomic_store_n(&mirror->until, idle, __ATOMIC_RELEASE);
        }
    }
}

static int share_open(const char *path) {
    int fd = open(path, O_RDWR | O_NONBLOCK | O_NOCTTY | O_CLOEXEC);
    struct termios raw;
    if (fd < 0 || tcgetattr(fd, &raw))
        _exit(1);
    cfmakeraw(&raw);
    if (tcsetattr(fd, TCSANOW, &raw))
        _exit(1);
    return fd;
}

static int share_start(void) {
    mirror = mmap(NULL, sizeof *mirror, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (mirror == MAP_FAILED)
        return 0;
    mirror->reader = 1;
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair))
        return 0;
    pid_t parent = getpid(), pid = fork();
    if (pid) {
        close(pair[1]);
        pointer_fd = pair[0];
        return pid > 0;
    }
    /* Retain only the private panel relay. */
    if (pair[1] != POINTER_RELAY && dup3(pair[1], POINTER_RELAY, O_CLOEXEC) < 0)
        _exit(1);
    /* Fork before opening X, DRM and input devices. Drop inherited descriptors
     * including the card endpoint, then keep stdio out of all IPC channels. */
    if (syscall(SYS_close_range, 0, POINTER_RELAY-1, 0) || syscall(SYS_close_range, POINTER_RELAY+1, ~0U, 0) ||
        open("/dev/null", O_RDWR) != 0 || dup(0) != 1 || dup(0) != 2)
        _exit(1);
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
        _exit(1);
    int reconnect = 0, tty = -1;
#ifdef WITH_RESIDENT
    const int installed = !access("/run/resident", F_OK);
    parent = getpid();
    /* Keep a small port opener outside the unprivileged protocol worker.
     * A real unplug hangs up both gadget ttys and requires new descriptors.
     * Neither this opener nor PID 1 reads data from the companion ports. */
    for (;;) {
        if (!reconnect) {
            tty = share_open(installed ? "/dev/ttyGS0" : "/dev/ttyGS1");
            pointer_usb.tty = share_open(installed ? "/dev/ttyGS1" : "/dev/ttyGS2");
            if (installed) {
                while (!__atomic_load_n(&mirror->online, __ATOMIC_ACQUIRE))
                    usleep(50000);
                int marker = open("/run/companion-ready", O_WRONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0400);
                if (marker < 0)
                    _exit(1);
                close(marker);
            }
        }
        pid = fork();
        if (!pid)
            break;
        int status;
        if (pid < 0 || waitpid(pid, &status, 0) != pid)
            _exit(1);
        __atomic_store_n(&mirror->until, 0, __ATOMIC_RELEASE);
        /* Drain a possible outstanding input reply before another client.
         * Release old contacts even if no further USB traffic arrives. */
        struct pointer_message reset = {.phase = UINT32_MAX};
        int ack;
        if (send(POINTER_RELAY, &reset, sizeof reset, MSG_NOSIGNAL) != sizeof reset)
            _exit(1);
        do {
            if (recv(POINTER_RELAY, &ack, sizeof ack, 0) != sizeof ack)
                _exit(1);
        } while (ack != -1);
        if (!WIFEXITED(status) || (WEXITSTATUS(status) && WEXITSTATUS(status) != SHARE_RECONNECT))
            _exit(1);
        reconnect = WEXITSTATUS(status) == SHARE_RECONNECT;
        if (!reconnect) {
            close(tty);
            close(pointer_usb.tty);
            usleep(200000);
        }
    }
#else
    tty = share_open("/dev/ttyGS1");
    pointer_usb.tty = share_open("/dev/ttyGS2");
#endif
    int key = open("/etc/companion-auth", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    unsigned char secret[33];
    if (key < 0 || read(key, secret, sizeof secret) != 32)
        _exit(1);
    close(key);
    if (setgroups(0, NULL) || setgid(1000) || setuid(1000) ||
        getuid() != 1000 || prctl(PR_SET_DUMPABLE, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL) ||
        getppid() != parent)
        _exit(1);
    int root = share_dir(AT_FDCWD, "/home/user/MyDocs");
    struct sockaddr_alg sa = {.salg_family = AF_ALG, .salg_type = "hash", .salg_name = "hmac(sha256)"};
    int hash = socket(AF_ALG, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    if (root < 0 || (mkdirat(root, "Pictures", 0700) && errno != EEXIST) ||
        (mkdirat(root, "Music", 0700) && errno != EEXIST) ||
        hash < 0 || bind(hash, (struct sockaddr *)&sa, sizeof sa) ||
        setsockopt(hash, SOL_ALG, ALG_SET_KEY, secret, 32))
        _exit(1);
    explicit_bzero(secret, sizeof secret);
    void *lib = dlopen("/xl/lib/libzstd.so.1", RTLD_NOW | RTLD_LOCAL);
    if (lib)
        share_zstd = dlsym(lib, "ZSTD_compress");
    share_serve(tty, hash, root, reconnect);
    _exit(0);
}
