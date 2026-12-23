/* Offline host test for the resident PR1.3 WLAN state machine. No USB,
 * network, credentials, real /run files or radio hardware. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <net/if.h>
#include <netinet/in.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static char report[65536];
static size_t used;

static void say(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    char tmp[512];
    int n = vsnprintf(tmp, sizeof tmp, fmt, ap);
    va_end(ap);
    if (n > 0 && used + (size_t)n < sizeof report) {
        memcpy(report + used, tmp, (size_t)n);
        used += (size_t)n;
        report[used] = 0;
    }
}

/* ---- fake filesystem (only /run and /var/run markers plus the FIFO) ---- */
struct fnode {
    char path[160];
    int exists, fifo;
    unsigned mode, uid, nlink;
    off_t size;
    char content[64];
    size_t len, pos;
};
static struct fnode nodes[32];
static int node_count;
static char links[16][160];
static int link_count;

struct fslot { int used; char path[160]; };
static struct fslot fds[16];

static struct fnode *node_find(const char *path) {
    for (int i = 0; i < node_count; ++i)
        if (nodes[i].exists && !strcmp(nodes[i].path, path))
            return &nodes[i];
    return NULL;
}

static struct fnode *node_add(const char *path, int fifo, unsigned mode, unsigned uid,
                              unsigned nlink) {
    if (node_count >= (int)(sizeof nodes / sizeof nodes[0]))
        abort();
    struct fnode *n = &nodes[node_count++];
    memset(n, 0, sizeof *n);
    snprintf(n->path, sizeof n->path, "%s", path);
    n->exists = 1;
    n->fifo = fifo;
    n->mode = mode;
    n->uid = uid;
    n->nlink = nlink;
    return n;
}

static void add_file(const char *path, unsigned mode, unsigned uid, unsigned nlink, off_t size);

static void fs_reset(void) {
    memset(nodes, 0, sizeof nodes);
    memset(links, 0, sizeof links);
    memset(fds, 0, sizeof fds);
    node_count = link_count = 0;
    memset(report, 0, sizeof report);
    memcpy(report, "header\n", 7);
    used = 7;
    add_file("/run/wcn-request", 0600, 0, 1, 0);
}

static void add_file(const char *path, unsigned mode, unsigned uid, unsigned nlink, off_t size) {
    struct fnode *n = node_add(path, 0, mode, uid, nlink);
    n->size = size;
}

static void add_fifo(const char *path, unsigned uid, unsigned mode, const char *content) {
    struct fnode *n = node_add(path, 1, mode, uid, 1);
    n->len = strlen(content);
    if (n->len >= sizeof n->content)
        abort();
    memcpy(n->content, content, n->len);
}

static void fill_stat(const struct fnode *n, struct stat *st) {
    memset(st, 0, sizeof *st);
    st->st_mode = (n->fifo ? S_IFIFO : S_IFREG) | (mode_t)(n->mode & 07777);
    st->st_uid = n->uid;
    st->st_nlink = n->nlink;
    st->st_size = n->size;
}

static int fake_lstat(const char *path, struct stat *st) {
    struct fnode *n = node_find(path);
    if (!n) {
        errno = ENOENT;
        return -1;
    }
    fill_stat(n, st);
    return 0;
}

static int fake_open(const char *path, int flags, ...) {
    mode_t mode = 0644;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        mode = (mode_t)va_arg(ap, int);
        va_end(ap);
    }
    struct fnode *n = node_find(path);
    if (flags & O_CREAT) {
        if (n && (flags & O_EXCL)) {
            errno = EEXIST;
            return -1;
        }
        if (!n) {
            n = node_add(path, 0, mode & 0777, 0, 1);
            n->size = 0;
        }
    } else if (!n) {
        errno = ENOENT;
        return -1;
    }
    for (int i = 0; i < (int)(sizeof fds / sizeof fds[0]); ++i) {
        if (!fds[i].used) {
            fds[i].used = 1;
            snprintf(fds[i].path, sizeof fds[i].path, "%s", path);
            return 100 + i;
        }
    }
    errno = EMFILE;
    return -1;
}

static int fake_close(int fd) {
    int i = fd - 100;
    if (i < 0 || i >= (int)(sizeof fds / sizeof fds[0]) || !fds[i].used) {
        errno = EBADF;
        return -1;
    }
    fds[i].used = 0;
    return 0;
}

static int fake_fstat(int fd, struct stat *st) {
    int i = fd - 100;
    if (i < 0 || i >= (int)(sizeof fds / sizeof fds[0]) || !fds[i].used) {
        errno = EBADF;
        return -1;
    }
    struct fnode *n = node_find(fds[i].path);
    if (!n) {
        errno = ENOENT;
        return -1;
    }
    fill_stat(n, st);
    return 0;
}

static ssize_t fake_read(int fd, void *data, size_t size) {
    int i = fd - 100;
    if (i < 0 || i >= (int)(sizeof fds / sizeof fds[0]) || !fds[i].used) {
        errno = EBADF;
        return -1;
    }
    struct fnode *n = node_find(fds[i].path);
    if (!n || !n->fifo) {
        errno = ENODATA;
        return -1;
    }
    if (n->pos >= n->len)
        return 0;
    size_t count = n->len - n->pos;
    if (count > size)
        count = size;
    memcpy(data, n->content + n->pos, count);
    n->pos += count;
    return (ssize_t)count;
}

static int fake_unlink(const char *path) {
    struct fnode *n = node_find(path);
    if (!n) {
        errno = ENOENT;
        return -1;
    }
    n->exists = 0;
    return 0;
}

static int fake_access(const char *path, int mode) {
    (void)mode;
    if (node_find(path))
        return 0;
    errno = ENOENT;
    return -1;
}

static int fake_symlink(const char *oldpath, const char *newpath) {
    (void)oldpath;
    if (node_find(newpath))
        {
        errno = EEXIST;
        return -1;
        }
    for (int i = 0; i < link_count; ++i)
        if (!strcmp(links[i], newpath)) {
            errno = EEXIST;
            return -1;
        }
    if (link_count >= (int)(sizeof links / sizeof links[0]))
        abort();
    snprintf(links[link_count++], sizeof links[0], "%s", newpath);
    return 0;
}

/* ---- fake children, launches and process roles ---- */
struct launched {
    pid_t pid;
    char prog[80];
    char arg[5][80];
    int argc;
    int exit_code; /* -2 means still running */
};
static struct launched launches[32];
static int launch_count;

static pid_t launch(const char *name, char *const args[]) {
    if (launch_count >= (int)(sizeof launches / sizeof launches[0]))
        abort();
    struct launched *l = &launches[launch_count];
    memset(l, 0, sizeof *l);
    l->pid = 1000 + launch_count;
    snprintf(l->prog, sizeof l->prog, "%s", args[0]);
    for (int i = 0; args[i] && i < 5; ++i)
        snprintf(l->arg[i], sizeof l->arg[0], "%s", args[i]);
    l->argc = 0;
    while (args[l->argc] && l->argc < 5)
        ++l->argc;
    l->exit_code = -2;
    (void)name;
    ++launch_count;
    return l->pid;
}

static int child_status(pid_t *child, const char *name) {
    if (*child <= 0)
        return 0;
    for (int i = 0; i < launch_count; ++i) {
        if (launches[i].pid != *child)
            continue;
        if (launches[i].exit_code == -2)
            return 0;
        int code = launches[i].exit_code;
        *child = -1;
        say("EXIT %s=%d\n", name, code);
        return code == 0;
    }
    return 0;
}

static int prepare_pid(const char *path) {
    (void)path;
    return 1;
}

#define open fake_open
#define close fake_close
#define read fake_read
#define lstat fake_lstat
#define fstat fake_fstat
#define unlink fake_unlink
#define access fake_access
#define symlink fake_symlink
#include "../wcn_station.h"
#undef open
#undef close
#undef read
#undef lstat
#undef fstat
#undef unlink
#undef access
#undef symlink

#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 0
#endif
/* Stubs for the resident wcn_link.h observations. */
static int link_up, link_carrier;
static int get(const char *path, char *buf, size_t size) {
    (void)path; (void)buf; (void)size;
    return -1;
}
static int flags_match(const char *path, unsigned mask, unsigned expected) {
    (void)path;
    return (link_up ? IFF_UP : 0) == (expected & mask) ? 1 : -1;
}
static int attr_is(const char *path, const char *value) {
    (void)path;
    return !strcmp(value, link_carrier ? "1" : "0");
}
static int fake_dprintf(int fd, const char *fmt, ...) {
    (void)fd;
    va_list ap;
    va_start(ap, fmt);
    char tmp[128];
    int n = vsnprintf(tmp, sizeof tmp, fmt, ap);
    va_end(ap);
    if (n > 0 && n < (int)sizeof tmp && used + (size_t)n < sizeof report) {
        memcpy(report + used, tmp, (size_t)n);
        used += (size_t)n;
        report[used] = 0;
    }
    return n;
}
#define open fake_open
#define close fake_close
#define read fake_read
#define lstat fake_lstat
#define fstat fake_fstat
#define unlink fake_unlink
#define access fake_access
#define symlink fake_symlink
#define dprintf fake_dprintf
#include "../wcn_link.h"
#undef open
#undef close
#undef read
#undef lstat
#undef fstat
#undef unlink
#undef access
#undef symlink
#undef dprintf

int wcn_lease(const struct wcn_lease_snapshot *snapshot) {
    (void)snapshot;
    return 0;
}

#define WLAN_PID 1001
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %s:%d: %s\n", __func__, __LINE__, #x); return 1; } } while (0)

static struct launched *find_launch(const char *prog, const char *arg1) {
    for (int i = 0; i < launch_count; ++i)
        if (!strcmp(launches[i].prog, prog) &&
            (!arg1 || (launches[i].argc > 1 && !strcmp(launches[i].arg[1], arg1))))
            return &launches[i];
    return NULL;
}

static struct launched *find_launch_pid(pid_t pid) {
    for (int i = 0; i < launch_count; ++i)
        if (launches[i].pid == pid)
            return &launches[i];
    return NULL;
}

static int finish(pid_t pid, int code) {
    struct launched *l = find_launch_pid(pid);
    if (!l)
        return 0;
    l->exit_code = code;
    return 1;
}

static int ordered(const char *first, const char *second) {
    const char *a = strstr(report, first), *b = strstr(report, second);
    return a && b && a < b;
}

static void append_report(const char *line) {
    size_t n = strlen(line);
    if (used + n < sizeof report) {
        memcpy(report + used, line, n);
        used += n;
        report[used] = 0;
    }
}

static int advance_to_ready(long *now) {
    *now = 1000;
    CHECK(observe_station(*now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA services=1\n"));
    CHECK(node_find("/run/wcn-connected") != NULL);
    CHECK(!node_find("/run/wcn-contact"));
    CHECK(!node_find("/run/wcn-local"));
    CHECK(launch_count == 2);
    struct launched *eap = find_launch("/usr/bin/eapd.real", NULL);
    struct launched *icd = find_launch("/usr/sbin/icd2", NULL);
    CHECK(eap && icd && eap->pid > 1 && icd->pid > 1);
    CHECK(icd->argc == 2 && !strcmp(icd->arg[1], "-l2"));
    /* Original resolv.conf chain plus the resident CA certificate link. */
    CHECK(link_count == 3);
    CHECK(!strcmp(links[0], "/var/run/resolv.conf"));
    CHECK(!strcmp(links[1], "/etc/resolv.conf"));
    CHECK(!strcmp(links[2], "/etc/ssl/certs/ca-certificates.crt"));
    CHECK(!strstr(report, "WCN_STA client=1"));
    CHECK(!strstr(report, "WCN_STA input=1"));
    CHECK(!strstr(report, "WCN_DESK"));

    CHECK(observe_station(1200, WLAN_PID) == 1);
    CHECK(launch_count == 2);

    *now = 4500;
    CHECK(observe_station(*now, WLAN_PID) == 1);
    struct launched *services = find_launch("/bin/bus-check", "wcn-services");
    CHECK(services && launch_count == 3);
    CHECK(finish(services->pid, 0));

    *now = 4600;
    CHECK(observe_station(*now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nEXIT wcn-services=0\n"));
    CHECK(strstr(report, "\nWCN_STA owners=1\n"));
    struct launched *dialogs = find_launch("/usr/bin/invoker", "--type=m");
    CHECK(dialogs && launch_count == 4);
    CHECK(dialogs->argc == 4 && !strcmp(dialogs->arg[2], "--wait-term") &&
          !strcmp(dialogs->arg[3], "/usr/bin/conndlgs"));

    *now = 4700;
    CHECK(observe_station(*now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA dialogs=1\n"));
    CHECK(strstr(report, "\nWCN_STA ready=1\n"));
    CHECK(ordered("WCN_STA services=1", "WCN_STA owners=1"));
    CHECK(ordered("WCN_STA owners=1", "WCN_STA dialogs=1"));
    CHECK(ordered("WCN_STA dialogs=1", "WCN_STA ready=1"));
    CHECK(node_find("/run/wcn-connected") != NULL);
    CHECK(!node_find("/run/wcn-join-once"));
    CHECK(!node_find("/run/wcn-user"));
    CHECK(launch_count == 4);
    CHECK(!find_launch("/bin/wcn-connect", NULL));
    return 0;
}

static int scenario_startup(void) {
    fs_reset();
    add_file("/run/wcn-contact", 0600, 0, 1, 0);
    add_file("/run/wcn-local", 0600, 0, 1, 0);
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    /* Idle indefinitely without USB input, client or touch. */
    for (int i = 0; i < 10; ++i) {
        now += 1000;
        CHECK(observe_station(now, WLAN_PID) == 1);
    }
    CHECK(launch_count == 4);
    CHECK(!node_find("/run/wcn-join-once"));
    CHECK(!node_find("/run/wcn-user"));
    CHECK(!strstr(report, "client="));
    CHECK(!strstr(report, "input="));
    CHECK(!strstr(report, "connected="));
    return 0;
}

static int scenario_fifo_reject(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "WRONG\n");
    CHECK(observe_station(1000, WLAN_PID) == 1);
    CHECK(observe_station(4500, WLAN_PID) == 1);
    struct launched *services = find_launch("/bin/bus-check", "wcn-services");
    CHECK(services && finish(services->pid, 0));
    CHECK(observe_station(4600, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA owners=1\n"));
    CHECK(observe_station(4700, WLAN_PID) == 0);
    CHECK(!strstr(report, "\nWCN_STA dialogs=1\n"));
    CHECK(!strstr(report, "\nWCN_STA ready=1\n"));
    CHECK(node_find("/run/wcn-connected"));
    return 0;
}

static int scenario_bad_touch(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    /* Wrong owner must be rejected rather than granting radio access. */
    add_file("/run/wcn-touch", 0600, 1000, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    CHECK(!node_find("/run/wcn-join-once"));
    CHECK(!node_find("/run/wcn-user"));
    return 0;
}

static int scenario_no_fake_lease(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    /* Without the explicit user request marker no lease can be credited. */
    CHECK(fake_unlink("/run/wcn-request") == 0);
    append_report("\nWCN_LINK state=lease ms=20000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    CHECK(!strstr(report, "\nWCN_STA connected=1\n"));
    return 0;
}

static int scenario_touch_lease_owners(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);

    append_report("\nWCN_LINK state=idle ms=10000\n");
    CHECK(observe_station(now + 100, WLAN_PID) == 1);
    CHECK(!strstr(report, "\nWCN_STA touch=1\n"));

    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 200;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA touch=1\n"));
    CHECK(!node_find("/run/wcn-touch"));
    CHECK(!node_find("/run/wcn-join-once"));
    struct fnode *user = node_find("/run/wcn-user");
    CHECK(user && user->mode == 0600 && user->uid == 0 && user->nlink == 1 && user->size == 0);
    CHECK(!strstr(report, "\nWCN_STA connected=1\n"));

    append_report("\nWCN_LINK state=carrier ms=11000\n");
    CHECK(observe_station(now + 100, WLAN_PID) == 1);
    CHECK(!strstr(report, "\nWCN_STA connected=1\n"));

    append_report("\nWCN_LINK state=lease ms=12000\n");
    now += 200;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA connected=1\n"));
    CHECK(ordered("WCN_STA touch=1", "WCN_STA connected=1"));

    /* After 15 seconds without another touch only the user window closes. */
    now += 15000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(!node_find("/run/wcn-user"));
    CHECK(node_find("/run/wcn-request"));

    /* A second touch renews the window but does not duplicate touch=1. */
    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(node_find("/run/wcn-user"));
    const char *touch = strstr(report, "\nWCN_STA touch=1\n");
    CHECK(touch && !strstr(touch + 1, "\nWCN_STA touch=1\n"));
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);

    /* Second owner check only after a sustained 60 s lease. */
    long lease_at = 4700 + 200 + 200; /* first connected call time */
    now = lease_at + 59000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(!find_launch("/bin/bus-check", "wcn-services") ||
          find_launch("/bin/bus-check", "wcn-services")->pid == 1002);
    CHECK(launch_count == 4);
    now = lease_at + 60000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    int services = 0;
    struct launched *second = NULL;
    for (int i = 0; i < launch_count; ++i)
        if (!strcmp(launches[i].prog, "/bin/bus-check") &&
            launches[i].argc > 1 && !strcmp(launches[i].arg[1], "wcn-services")) {
            ++services;
            second = &launches[i];
        }
    CHECK(services == 2 && second && second->pid != find_launch("/bin/bus-check", "wcn-services")->pid);
    CHECK(finish(second->pid, 0));
    now += 50;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA owners=1\n"));
    CHECK(strstr(report, "\nWCN_STA owners=2\n"));
    CHECK(ordered("WCN_STA connected=1", "WCN_STA owners=2"));
    return 0;
}

static int scenario_disconnect(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    append_report("\nWCN_LINK state=lease ms=20000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA connected=1\n"));
    now += 16000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(!node_find("/run/wcn-user"));
    /* Unexpected lease loss without a fresh touch must fail to the caller. */
    append_report("\nWCN_LINK state=idle ms=40000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    CHECK(!strstr(report, "\nWCN_CHANGE left=1\n"));
    CHECK(strstr(report, "\nWCN_STA connected=1\n"));
    return 0;
}

static int scenario_daemon_failure(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    append_report("\nWCN_DAEMON failed=1\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    return 0;
}

static int scenario_manual_switch(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    append_report("\nWCN_LINK state=lease ms=20000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_STA connected=1\n"));

    /* A fresh real touch opens the manual switch window. */
    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(node_find("/run/wcn-user"));

    append_report("\nWCN_LINK state=carrier ms=25000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_CHANGE left=1\n"));

    /* Clean eapd exit during the user window: re-arm once only. */
    struct launched *eap = find_launch("/usr/bin/eapd.real", NULL);
    CHECK(eap && finish(eap->pid, 0));
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nEXIT wcn-security=0\n"));
    int eap_count = 0;
    for (int i = 0; i < launch_count; ++i)
        if (!strcmp(launches[i].prog, "/usr/bin/eapd.real"))
            ++eap_count;
    CHECK(eap_count == 2);

    now += 2000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    struct launched *reactivate = find_launch("/bin/bus-check", "wcn-reactivate");
    CHECK(reactivate);
    CHECK(finish(reactivate->pid, 0));
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nEXIT wcn-reactivate=0\n"));

    /* Rejoin confirms the new lease without a second connected=1. */
    append_report("\nWCN_LINK state=lease ms=30000\n");
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(strstr(report, "\nWCN_CHANGE target=1\n"));
    const char *connected = strstr(report, "\nWCN_STA connected=1\n");
    CHECK(connected && !strstr(connected + 1, "\nWCN_STA connected=1\n"));

    /* Outside the user window a clean exit cannot restart eapd again. */
    add_file("/run/wcn-touch", 0600, 0, 1, 0);
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 1);
    now += 16000;
    CHECK(observe_station(now, WLAN_PID) == 1);
    CHECK(!node_find("/run/wcn-user"));
    struct launched *eap2 = NULL;
    for (int i = 0; i < launch_count; ++i)
        if (!strcmp(launches[i].prog, "/usr/bin/eapd.real"))
            eap2 = &launches[i];
    CHECK(eap2 && finish(eap2->pid, 0));
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    int eap_total = 0;
    for (int i = 0; i < launch_count; ++i)
        if (!strcmp(launches[i].prog, "/usr/bin/eapd.real"))
            ++eap_total;
    CHECK(eap_total == 2);
    return 0;
}

static int scenario_children(void) {
    fs_reset();
    add_fifo("/var/run/upstart.fifo", 1000, 0600, "CONNDLGS_READY\n");
    long now;
    CHECK(advance_to_ready(&now) == 0);
    struct launched *icd = find_launch("/usr/sbin/icd2", NULL);
    CHECK(icd && finish(icd->pid, 1));
    now += 100;
    CHECK(observe_station(now, WLAN_PID) == 0);
    CHECK(strstr(report, "\nEXIT wcn-icd=1\n"));
    return 0;
}

static int scenario_link(void) {
    CHECK(!wcn_listener && !wcn_bound);
    fs_reset();
    CHECK(station_authorized() == 1);
    CHECK(fake_unlink("/run/wcn-request") == 0);
    CHECK(station_authorized() == 0);
    add_file("/run/wcn-join-once", 0600, 0, 1, 0);
    CHECK(station_authorized() == 0); /* debug one-shot marker is not resident consent */
    add_file("/run/wcn-request", 0600, 0, 1, 0);
    CHECK(station_authorized() == 1);

    CHECK(station_changing() == 0);
    add_file("/run/wcn-connected", 0600, 0, 1, 0);
    CHECK(station_changing() == 0);
    add_file("/run/wcn-user", 0600, 0, 1, 0);
    CHECK(station_changing() == 1);
    fake_unlink("/run/wcn-user");
    CHECK(station_changing() == 0);

    link_up = 0;
    link_carrier = 0;
    memset(report, 0, sizeof report);
    memcpy(report, "header\n", 7);
    used = 7;
    CHECK(station_sample(10000) == 1);
    CHECK(strstr(report, "\nWCN_LINK state=idle ms=10000\n"));
    link_up = 1;
    CHECK(station_sample(20000) == 1);
    CHECK(strstr(report, "\nWCN_LINK state=up ms=20000\n"));
    link_carrier = 1;
    CHECK(station_sample(30000) == 1);
    CHECK(strstr(report, "\nWCN_LINK state=carrier ms=30000\n"));
    return 0;
}

struct scenario { const char *name; int (*fn)(void); };
static const struct scenario scenarios[] = {
    {"startup", scenario_startup},
    {"fifo_reject", scenario_fifo_reject},
    {"bad_touch", scenario_bad_touch},
    {"no_fake_lease", scenario_no_fake_lease},
    {"touch_lease_owners", scenario_touch_lease_owners},
    {"disconnect", scenario_disconnect},
    {"daemon_failure", scenario_daemon_failure},
    {"manual_switch", scenario_manual_switch},
    {"link", scenario_link},
    {"children", scenario_children},
};

int main(int argc, char **argv) {
    if (argc == 2) {
        for (size_t i = 0; i < sizeof scenarios / sizeof scenarios[0]; ++i)
            if (!strcmp(argv[1], scenarios[i].name))
                return scenarios[i].fn();
        fprintf(stderr, "unknown scenario %s\n", argv[1]);
        return 2;
    }
    int failed = 0;
    for (size_t i = 0; i < sizeof scenarios / sizeof scenarios[0]; ++i) {
        fflush(NULL);
        pid_t pid = fork();
        if (pid < 0)
            return 3;
        if (!pid) {
            int rc = scenarios[i].fn();
            _exit(rc);
        }
        int status = 0;
        if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status)) {
            fprintf(stderr, "scenario %s failed\n", scenarios[i].name);
            failed = 1;
        }
    }
    return failed;
}
