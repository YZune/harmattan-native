/* Kernel credential adapter for the unprivileged PR1.3 M booster.
 * The port has no Aegis kernel. Bind a session grant to the real Unix
 * peer and a root-owned PR1.3 executable. Never grant a new Linux ID,
 * capability or group. The original booster still processes the request. */
#define _GNU_SOURCE
#include <sys/creds.h>
#include <sys/socket.h>
#include <sys/stat.h>
extern int prctl(int, ...);
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include "render_cores.h"
#include "phone_threads.h"
#include "screen.h"
#include "launcher_policy.h"

#ifdef PR13_SETUP
#include <pthread.h>
#include <stdint.h>
#define STANDBY "/syspart/system/applications/standby/"
#define SYSTEM_POOL "/syspart/"
static int mn_limit[2], mn_used[2], mn_control[2], mn_event[2] = {-1, -1};
extern int mn_start(void);
extern void *mn_worker(void *);

int mn_read(void *buf, size_t len, int control) {
    if (control == 0 || control == 1)
        return read(mn_control[control], buf, len);
    int fd = open("/proc/meminfo", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    int n = read(fd, buf, len);
    close(fd);
    return n;
}

static int mn_number(int fd, unsigned value) {
    char text[24];
    int n = snprintf(text, sizeof text, "%u\n", value);
    return n > 0 && pwrite(fd, text, n, 0) == n && !ftruncate(fd, n);
}

int mn_publish(unsigned total, unsigned used) {
    return mn_number(mn_limit[0], total) && mn_number(mn_used[0], used) &&
           mn_number(mn_limit[1], total) && mn_number(mn_used[1], used);
}

int mn_register(int slot, int event, int sensor, unsigned threshold) {
    if (slot != 0 && slot != 1)
        return 0;
    char path[64], target[64] = {0};
    struct stat a, b;
    int copy = fcntl(event, F_DUPFD_CLOEXEC, 3);
    if (copy < 0)
        return 0;
    snprintf(path, sizeof path, "/proc/self/fd/%d", copy);
    if (readlink(path, target, sizeof target - 1) < 0 || strcmp(target, "anon_inode:[eventfd]") ||
        fstat(sensor, &a) || fstat(mn_used[slot], &b) || a.st_dev != b.st_dev || a.st_ino != b.st_ino) {
        close(copy);
        return 0;
    }
    if (mn_event[slot] >= 0)
        close(mn_event[slot]);
    mn_event[slot] = copy;
    int fd = open(slot ? SYSTEM_POOL "registered" : STANDBY "registered", O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0) {
        mn_number(fd, threshold);
        close(fd);
    }
    return 1;
}

void mn_notify(int slot) {
    uint64_t edge = 1;
    (void)write(mn_event[slot], &edge, sizeof edge);
}

static int mn_attach(void) {
    pthread_t reader;
    int flags = O_WRONLY | O_CLOEXEC | O_NOFOLLOW;
    int fifo = O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW;
    mn_control[0] = open(STANDBY "cgroup.event_control", fifo);
    mn_control[1] = open(SYSTEM_POOL "cgroup.event_control", fifo);
    mn_limit[0] = open(STANDBY "memory.limit_in_bytes", flags);
    mn_limit[1] = open(SYSTEM_POOL "memory.memsw.limit_in_bytes", flags);
    mn_used[0] = open(STANDBY "memory.memsw.usage_in_bytes", flags);
    mn_used[1] = open(SYSTEM_POOL "memory.memsw.usage_in_bytes", flags);
    return mn_control[0] >= 0 && mn_limit[0] >= 0 && mn_used[0] >= 0 &&
           mn_control[1] >= 0 && mn_limit[1] >= 0 && mn_used[1] >= 0 &&
           !setenv("MEMNOTIFY", "cgroups_mount_point=/syspart", 1) && mn_start() &&
           !pthread_create(&reader, NULL, mn_worker, NULL) && !pthread_detach(reader);
}
#endif

static creds_t session;
static pid_t recipient;
static int application;
#ifdef PR13_SETUP
/* The PR1.3 SDK sys/sysinfo.h includes an unavailable linux/kernel.h.
 * The 32-bit ARM Linux ABI has 32-bit unsigned longs and eight pad bytes. */
struct sysinfo {
    int32_t uptime;
    uint32_t loads[3], totalram, freeram, sharedram, bufferram, totalswap, freeswap;
    uint16_t procs, pad;
    uint32_t totalhigh, freehigh, mem_unit;
    uint8_t reserved[8];
};
_Static_assert(sizeof(struct sysinfo) == 64, "ARM EABI sysinfo");
extern unsigned mn_kib(unsigned, unsigned);

/* Adapt only the 32-bit memory library inside the original Qt booster. */
int sysinfo(struct sysinfo *info) {
    int (*real)(struct sysinfo *) = dlsym(RTLD_NEXT, "sysinfo");
    int rc = real(info);
    Dl_info from;
    if (!rc && application == APPLIFED && dladdr(__builtin_return_address(0), &from) &&
        from.dli_fname && strstr(from.dli_fname, "/libmemnotifyqt.so.1")) {
        info->totalram = mn_kib(info->totalram, info->mem_unit);
        info->totalhigh = mn_kib(info->totalhigh, info->mem_unit);
        info->totalswap = mn_kib(info->totalswap, info->mem_unit);
        info->freeram = mn_kib(info->freeram, info->mem_unit);
        info->freehigh = mn_kib(info->freehigh, info->mem_unit);
        info->freeswap = mn_kib(info->freeswap, info->mem_unit);
        info->sharedram = mn_kib(info->sharedram, info->mem_unit);
        info->bufferram = mn_kib(info->bufferram, info->mem_unit);
        info->mem_unit = 1;
    }
    return rc;
}
#endif
#if defined(PR13_UPSTART) && (defined(PROBE_MEDIA) || defined(PROBE_LOCAL_ACTIONS) || \
                              (defined(PR13_OVERLAY) && defined(UI_CHECK)))
#include <sys/wait.h>
#ifdef PROBE_MEDIA
#include "gallery_trace.h"
#define trace_reap gallery_trace
static pid_t gallery_peer;
extern int gallery_route(const void *, size_t);

/* Only inspect the two fixed endings of the verified retail invoker ABI.
 * An unknown or unavailable argument vector is a distinct observation. */
static void gallery_invocation(void) {
    char file[64], args[512];
    snprintf(file, sizeof file, "/proc/%d/cmdline", gallery_peer);
    int fd = open(file, O_RDONLY | O_CLOEXEC);
    ssize_t n = fd < 0 ? -1 : read(fd, args, sizeof args);
    if (fd >= 0)
        close(fd);
    int route = n > 0 && n < (ssize_t)sizeof args ? gallery_route(args, n) : 0;
    gallery_trace("invoke", getpid(), gallery_peer, route);
}
#else
/* Replays join these statuses to BOOST app records by PID.
 * Keep the session writer's LOCAL records separate. */
static void trace_reap(const char *event, int pid, int peer, int code) {
    int fd = open("/tmp/boost-check", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    if (fd >= 0) {
        char b[96];
        int n = snprintf(b, sizeof b, "LAUNCH %s=%d peer=%d code=%d\n", event, pid, peer, code);
        if (n > 0 && n < (int)sizeof b)
            write(fd, b, n);
        close(fd);
    }
}
#endif

/* Observe the launcher's own reap, including deaths before the first
 * D-Bus connection. Do not consume a child or change its wait status. */
static pid_t (*retail_waitpid)(pid_t, int *, int);
__attribute__((constructor)) static void gallery_wait_init(void) {
    retail_waitpid = dlsym(RTLD_NEXT, "waitpid");
}
pid_t waitpid(pid_t child, int *status, int flags) {
#ifndef PROBE_MEDIA
    if (!retail_waitpid) {
        errno = ENOSYS;
        return -1;
    }
#endif
    int local = 0;
    int *result = status ? status : &local;
    pid_t reaped = retail_waitpid(child, result, flags);
    int saved = errno;
    if (reaped > 1 && !application) {
        if (WIFEXITED(*result))
            trace_reap("reap", reaped, getpid(), WEXITSTATUS(*result));
        else if (WIFSIGNALED(*result))
            trace_reap("signal", reaped, getpid(), WTERMSIG(*result));
    }
    errno = saved;
    return reaped;
}
#endif
#ifdef WITH_CAMERA
/* The Qt booster may have preloaded GStreamer before dispatch. */
void *gst_element_factory_make(const char *name, const char *id) {
    void *(*make)(const char *, const char *) = NULL;
    if (application == CAMERA)
        make = dlsym(RTLD_DEFAULT, "camera_make");
    if (!make)
        make = dlsym(RTLD_NEXT, "gst_element_factory_make");
    if (!make) {
        void *gst = dlopen("libgstreamer-0.10.so.0", RTLD_LAZY | RTLD_NOLOAD);
        if (gst) {
            make = dlsym(gst, "gst_element_factory_make");
            dlclose(gst);
        }
    }
    return make ? make(name, id) : NULL;
}
#endif

/* PR1.3 applauncherd inherits libQtSparql from its own prelinked Qt
 * dependencies, so a late dlopen cannot interpose QSparqlQuery. Keep the
 * symbol in the already preloaded session adapter, forward every other
 * application's constructor unchanged, and delegate only the Video & TV
 * process to the query helper loaded for that booster. */
static const char QUERY_CTOR[] =
    "_ZN12QSparqlQueryC1ERK7QStringNS_13StatementTypeE";
extern void fajita_query_ctor_stub(void *self, const void *query, int type)
    __asm__("_ZN12QSparqlQueryC1ERK7QStringNS_13StatementTypeE");
void fajita_query_ctor_stub(void *self, const void *query, int type) {
    void (*real)(void *, const void *, int) =
        (void (*)(void *, const void *, int))dlsym(RTLD_NEXT, QUERY_CTOR);
    if (!real) {
        void *lib = dlopen("libQtSparql.so.0", RTLD_LAZY | RTLD_NOLOAD);
        if (!lib)
            lib = dlopen("libQtSparql.so.0", RTLD_LAZY);
        if (lib)
            real = (void (*)(void *, const void *, int))dlsym(lib, QUERY_CTOR);
    }
    if (!real) {
        fprintf(stderr, "FAJITA query: original QSparqlQuery constructor not found\n");
        abort();
    }
    if (application == VIDEO) {
        void (*forward)(void *, const void *, int, void *) =
            (void (*)(void *, const void *, int, void *))dlsym(RTLD_DEFAULT, "fajita_query_forward");
        if (!forward) {
            fprintf(stderr, "FAJITA query: Video query helper not loaded\n");
            abort();
        }
        forward(self, query, type, (void *)real);
        return;
    }
    real(self, query, type);
}

#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
/* PR1.3 applauncherd prelinks libQtMeeGoGraphicsSystemHelper.so.4, so late
 * dlopen cannot interpose QMeeGoLivePixmap. Forward every other application
 * unchanged and delegate only boosted CallUi to libfajita-call-pixmap.so. */
static void *resolve_live_pixmap(const char *symbol, const char *adapter) {
    if (application == CALL_UI) {
        void *fn = dlsym(RTLD_DEFAULT, adapter);
        if (!fn) {
            fprintf(stderr, "FAJITA call-pixmap: %s not loaded\n", adapter);
            abort();
        }
        return fn;
    }
    void *fn = dlsym(RTLD_NEXT, symbol);
    if (!fn) {
        void *lib = dlopen("libQtMeeGoGraphicsSystemHelper.so.4", RTLD_LAZY | RTLD_NOLOAD);
        if (!lib)
            lib = dlopen("libQtMeeGoGraphicsSystemHelper.so.4", RTLD_LAZY);
        if (lib)
            fn = dlsym(lib, symbol);
    }
    if (!fn) {
        fprintf(stderr, "FAJITA call-pixmap: original %s not found\n", symbol);
        abort();
    }
    return fn;
}

extern void *fajita_live_pixmap_create(int w, int h, int format)
    __asm__("_ZN16QMeeGoLivePixmap18livePixmapWithSizeEiiNS_6FormatE");
void *fajita_live_pixmap_create(int w, int h, int format) {
    void *(*fn)(int, int, int) = (void *(*)(int, int, int))resolve_live_pixmap(
        "_ZN16QMeeGoLivePixmap18livePixmapWithSizeEiiNS_6FormatE", "fajita_call_pixmap_create");
    return fn(w, h, format);
}

extern void *fajita_live_pixmap_lock(void *self, void *fence)
    __asm__("_ZN16QMeeGoLivePixmap4lockEP15QMeeGoFenceSync");
void *fajita_live_pixmap_lock(void *self, void *fence) {
    void *(*fn)(void *, void *) = (void *(*)(void *, void *))resolve_live_pixmap(
        "_ZN16QMeeGoLivePixmap4lockEP15QMeeGoFenceSync", "fajita_call_pixmap_lock");
    return fn(self, fence);
}

extern void fajita_live_pixmap_release(void *self, void *image)
    __asm__("_ZN16QMeeGoLivePixmap7releaseEP6QImage");
void fajita_live_pixmap_release(void *self, void *image) {
    void (*fn)(void *, void *) = (void (*)(void *, void *))resolve_live_pixmap(
        "_ZN16QMeeGoLivePixmap7releaseEP6QImage", "fajita_call_pixmap_release");
    fn(self, image);
}

extern unsigned int fajita_live_pixmap_handle(void *self)
    __asm__("_ZN16QMeeGoLivePixmap6handleEv");
unsigned int fajita_live_pixmap_handle(void *self) {
    unsigned int (*fn)(void *) = (unsigned int (*)(void *))resolve_live_pixmap(
        "_ZN16QMeeGoLivePixmap6handleEv", "fajita_call_pixmap_handle");
    return fn(self);
}
#endif

/* Qt and QmSystem can already be linked by the shared booster. Keep
 * DCP-specific lookups restricted to the verified Settings children. */
int fajita_settings_client(void) { return application == SETTINGS; }

#ifdef UI_CHECK
static void audit(const char *event, int code) {
    int fd = open("/tmp/boost-check", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    if (fd >= 0) {
        char b[96];
        int n = snprintf(b, sizeof b, "BOOST %s=%d pid=%d\n", event, code, (int)getpid());
        if (n > 0 && n < (int)sizeof b)
            write(fd, b, n);
        close(fd);
    }
}
#else
#define audit(event, code) ((void)0)
#endif

static int tracker_client(void) { return uses_contacts(application); }
#include "tracker_owner.h"

/* In this isolated session the right to invoke maps to the user credential
 * in a verified peer handle. Do not change the application's credentials. */
long creds_str2creds(const char *name, creds_value_t *value) {
    if (!application && launch_label(name)) {
        long type = translate("UID::user", value);
        if (type == CREDS_BAD)
            audit("unresolved", (int)type);
        return type;
    }
    return tracker_lookup(name, value);
}

creds_t creds_getpeer(int fd) {
    if (application) {
        creds_t (*real)(int) = dlsym(RTLD_NEXT, "creds_getpeer");
        return real ? real(fd) : NULL;
    }
    struct ucred peer;
    socklen_t count = sizeof peer;
    char path[80];
    struct stat actual, original;
    session = NULL;
    recipient = 0;
    if (!as_user() || getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &count) ||
        count != sizeof peer || peer.uid != 1000 || peer.gid != 1000 || peer.pid < 2) {
        audit("identity", as_user());
        return NULL;
    }
    snprintf(path, sizeof path, "/proc/%d/exe", (int)peer.pid);
    if (stat(path, &actual) || lstat("/usr/bin/invoker", &original) || !trusted_file(&original) ||
        actual.st_dev != original.st_dev || actual.st_ino != original.st_ino) {
        audit("peer-error", errno);
        return NULL;
    }
    creds_value_t value;
    long type = translate("UID::user", &value);
    if (type == CREDS_BAD || value != (long)peer.uid || creds_add(&session, type, value) || !session) {
        audit("credential-error", errno);
        return NULL;
    }
    recipient = getpid();
#if defined(PR13_UPSTART) && defined(PROBE_MEDIA)
    gallery_peer = peer.pid;
#endif
    audit("invoker", peer.pid);
    return session;
}

/* The 6T reproduces a startup crash in call-history on multiple CPUs.
 * Bind the selected booster only after dispatch, before Phone loads.
 * Later workers inherit this mask. Check any existing Qt threads too. */
static int pin_phone(void) {
    cpu_set_t inherited;
    if (sched_getaffinity(0, sizeof inherited, &inherited))
        return 0;
    unsigned allowed = 0;
    int capacity[8] = {0};
    for (unsigned i = 0; i < 8; ++i) {
        if (!CPU_ISSET(i, &inherited))
            continue;
        allowed |= 1u << i;
        char path[80], value[24];
        snprintf(path, sizeof path, "/sys/devices/system/cpu/cpu%u/cpu_capacity", i);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0)
            continue;
        ssize_t n = read(fd, value, sizeof value - 1);
        close(fd);
        if (n <= 0)
            continue;
        value[n] = 0;
        char *end;
        long v = strtol(value, &end, 10);
        if (end != value && (*end == 0 || (*end == '\n' && !end[1])) && v > 0 && v <= 1024)
            capacity[i] = (int)v;
    }
    int cpu = phone_cpu(allowed, capacity);
    return phone_threads(getpid(), cpu, 1) > 0 && phone_threads(getpid(), cpu, 0) > 0;
}

long creds_confine2(const char *path, int flags, const creds_t grant) {
    if (application) {
        long (*real)(const char *, int, const creds_t) = dlsym(RTLD_NEXT, "creds_confine2");
        return real ? real(path, flags, grant) : -1;
    }
    struct stat file;
    int id = launch_target(path);
    if (!id || recipient != getpid() || !grant || grant != session || !as_user() ||
        lstat(path, &file) || !trusted_file(&file) || access("/run/loaded", F_OK) ||
        prctl(38 /* PR_SET_NO_NEW_PRIVS */, 1, 0, 0, 0)) {
        audit("denied", id);
        errno = EACCES;
        return -1;
    }
#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
    if ((id == PHONE || id == CALL_UI) && !pin_phone()) {
#else
    if (id == PHONE && !pin_phone()) {
#endif
        audit("affinity-error", id);
        errno = EAGAIN;
        return -1;
    }
#ifdef PR13_SETUP
    if (id == APPLIFED && !mn_attach()) {
        errno = EIO;
        return -1;
    }
#endif
    application = id;
    session = NULL;
    audit("app", id);
#if defined(PR13_UPSTART) && defined(PROBE_MEDIA)
    if (id == GALLERY)
        gallery_invocation();
#endif
#ifdef PROBE_DRIVE_CLEAN
    if (id == 30) {
        char marker[64];
        snprintf(marker, sizeof marker, "/tmp/drive_dispatch_%d", (int)getpid());
        int fd = open(marker, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd >= 0)
            close(fd);
    }
#endif
    const char *plugin = NULL;
#ifdef WITH_CAMERA
    if (id == CAMERA) {
        if (setenv("M_USE_SOFTWARE_RENDERING", "1", 1) ||
            setenv("GST_PLUGIN_PATH", "/usr/lib/fajita-mpi", 1) ||
            setenv("GST_REGISTRY", "/home/user/.cache/camera-registry", 1))
            return -1;
        plugin = "/usr/lib/libfajita-camera.so";
    } else
#endif
#if defined(PR13_OVERLAY) && defined(WCN739_DAILY)
    if (id == CALL_UI) {
        if (setenv("M_USE_SOFTWARE_RENDERING", "1", 1))
            return -1;
        plugin = "/usr/lib/libfajita-call-pixmap.so";
    } else
#endif
    if (id == MUSIC)
        plugin = "/usr/lib/libfajita-playlist.so";
    else if (id == VIDEO)
        plugin = "/usr/lib/libfajita-query.so";
    else if (id == SETTINGS && volume_env(VOLUME_ID))
        return -1;
    if (plugin && !dlopen(plugin, RTLD_LAZY | RTLD_GLOBAL)) {
        audit("plugin-error", id);
        return -1;
    }
    return 0;
}
