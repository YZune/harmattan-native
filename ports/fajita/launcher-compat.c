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

static creds_t session;
static pid_t recipient;
static int application;
#if defined(PR13_UPSTART) && defined(PROBE_MEDIA)
#include <sys/wait.h>
#include "gallery_trace.h"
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

/* Observe the launcher's own reap, including deaths before the first
 * D-Bus connection. Do not consume a child or change its wait status. */
static pid_t (*retail_waitpid)(pid_t, int *, int);
__attribute__((constructor)) static void gallery_wait_init(void) {
    retail_waitpid = dlsym(RTLD_NEXT, "waitpid");
}
pid_t waitpid(pid_t child, int *status, int flags) {
    int local = 0;
    int *result = status ? status : &local;
    pid_t reaped = retail_waitpid(child, result, flags);
    int saved = errno;
    if (reaped > 1 && !application) {
        if (WIFEXITED(*result))
            gallery_trace("reap", reaped, getpid(), WEXITSTATUS(*result));
        else if (WIFSIGNALED(*result))
            gallery_trace("signal", reaped, getpid(), WTERMSIG(*result));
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
    if (id == PHONE && !pin_phone()) {
        audit("affinity-error", id);
        errno = EAGAIN;
        return -1;
    }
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
