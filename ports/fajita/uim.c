/* SPDX-License-Identifier: GPL-2.0-or-later
 * ARM ABI bindings for the pinned CSD and SSC status publishers. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#ifdef FAJITA_SSC
/* The pinned ARM ET_EXEC sscd keeps its five publisher functions local.
 * These are the same calls made by the retail ISI receivers. Do not edit
 * executable code or the internal property store. The existing dispatcher
 * compares with the previous result and emits changes on the system bus. */
extern int ssc_sample(unsigned *, int);
typedef void (*field_fn)(unsigned);
int isi_poll(void *fds, unsigned count, int timeout) {
    int (*next)(void *, unsigned, int) = dlsym(RTLD_NEXT, "isi_poll");
    if (!next)
        _exit(125);
    unsigned state[5];
    timeout = ssc_sample(state, timeout);
    /* GetProperties reads power at +0xc, modem at +0x10, SIM at +0x14.
     * The first word selects the interface, so leave it to sscd. */
    ((field_fn)0xd724)(state[0]);
    ((field_fn)0xd648)(state[1]);
    typedef void (*sim_fn)(unsigned, const char *, const char *, const char *, const char *);
    ((sim_fn)0xd9d4)(state[2], NULL, NULL, NULL, NULL);
    ((void (*)(unsigned, unsigned))0xd700)(state[3], state[4]);
    ((void (*)(void))0xeb7c)();   /* publish changes, if any */
    return next(fds, count, timeout);
}
#else
/* csd opens its plugins with RTLD_NOW | RTLD_DEEPBIND. Keep immediate
 * binding and select the board driver only for SIM1 and CSNet. */
extern int uim_binding(const char *, int);
static void *network_plugin;
void *dlopen(const char *path, int mode) {
    void *(*load)(const char *, int) = (void *(*)(const char *, int))dlsym(RTLD_NEXT, "dlopen");
    int selected = uim_binding(path, mode);
    void *handle = load ? load(path, selected) : NULL;
    if (handle && selected != mode && !strcmp(path, "/usr/lib/csd/plugins/libcsd-csnet.so"))
        network_plugin = handle;
    return handle;
}

typedef void (*route_fn)(unsigned, void *);
typedef void *(*subscribe_fn)(unsigned, unsigned, route_fn, void *);
extern void uim_watch(void *, route_fn);
extern void uim_unwatch(void *);

/* Keep libisi's real subscription and handle. Only attach to the original
 * SIM1 callback. CSNet and other subscribers retain their own transports. */
void *pn_route_subscribe(unsigned type, unsigned index, route_fn callback, void *data) {
    subscribe_fn subscribe = (subscribe_fn)dlsym(RTLD_NEXT, "pn_route_subscribe");
    if (!subscribe)
        return NULL;
    void *handle = subscribe(type, index, callback, data);
    Dl_info owner;
    if (type == 3 && !index && !data && callback && dladdr((void *)callback, &owner) &&
        owner.dli_sname && !strcmp(owner.dli_sname, "cmt_route_status") &&
        owner.dli_fname && strstr(owner.dli_fname, "/libcsd-sim1.so"))
        uim_watch(handle, callback);
    return handle;
}

void pn_route_unsubscribe(void *handle) {
    void (*unsubscribe)(void *) = (void (*)(void *))dlsym(RTLD_NEXT, "pn_route_unsubscribe");
    uim_unwatch(handle);
    if (unsubscribe)
        unsubscribe(handle);
}

/* libisi needs a pollable datagram descriptor even for a read-only
 * client. In the isolated CSD namespace, give only CSNet initialization
 * a local socket. All other protocols, threads and clients pass through. */
static __thread int opening;
static __thread int local_fd;
int socket(int domain, int type, int protocol) {
    int (*next)(int, int, int) = dlsym(RTLD_NEXT, "socket");
    if (!next)
        return -1;
    if (opening && domain == 35 && type == SOCK_DGRAM && !protocol)
        return local_fd = next(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    return next(domain, type, protocol);
}
int bind(int fd, const struct sockaddr *addr, socklen_t len) {
    int (*next)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "bind");
    if (!next)
        return -1;
    if (opening && fd == local_fd && addr && len == 16 && addr->sa_family == 35) {
        const struct sockaddr local = {.sa_family = AF_UNIX};
        return next(fd, &local, sizeof local.sa_family);
    }
    return next(fd, addr, len);
}

static void *network_client;
static void (*emit)(void *, unsigned, ...);
static void (*service_changed)(int);
static void (*radio_reset)(void);
extern void csnet_attached(void);
int isi_csnet_init(void **out, void *transport) {
    if (!network_plugin || !out)
        return 0;
    int (*init)(void **, void *) = dlsym(network_plugin, "isi_csnet_init");
    emit = dlsym(network_plugin, "signal_emit");
    service_changed = dlsym(network_plugin, "system_update_service_status");
    radio_reset = dlsym(network_plugin, "radio_reset");
    if (!init || init == isi_csnet_init || !emit || !service_changed || !radio_reset)
        return 0;
    local_fd = -1;
    opening = 1;
    int ok = init(out, transport);
    opening = 0;
    network_client = ok ? *out : NULL;
    if (network_client)
        csnet_attached();
    return ok;
}
void isi_csnet_cleanup(void *client) {
    void (*cleanup)(void *) = network_plugin ? dlsym(network_plugin, "isi_csnet_cleanup") : NULL;
    network_client = NULL;
    if (cleanup && cleanup != isi_csnet_cleanup)
        cleanup(client);
}

int csnet_report(unsigned registration, int service, int percent, int dbm, unsigned changed, unsigned first) {
    if (!network_client)
        return 0;
    /* The plugin has installed its callbacks by the first GLib tick.
     * Initialize unknown access values locally before CLIENT_READY
     * starts PR1.3 system, network and radio handling. No RF command. */
    if (first) {
        radio_reset();
        emit(network_client, 19); /* ISI_CSNET_SIG_CLIENT_READY */
    }
    /* libcsnet REG_STATUS uses a pointer to a synchronous indication.
     * Leave unmeasured fields and operator strings empty. */
    uint32_t status[16] = {registration};
    if (changed) {
        emit(network_client, 3, status);
        service_changed(service);
    }
    /* ISI_CSNET_SIG_SIGNAL_STRENGTH takes two promoted integers. */
    emit(network_client, 1, percent, dbm);
    return 1;
}
#endif

ssize_t uim_sample(unsigned char *data, size_t len, int64_t *now) {
    struct timespec ts;
    struct stat st;
    int fd = open("/run/csd-uim", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t n = -1;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && !(st.st_mode & 0222) &&
        !clock_gettime(CLOCK_MONOTONIC, &ts)) {
        *now = (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
        n = read(fd, data, len);
    }
    close(fd);
    return n;
}
