/* SPDX-License-Identifier: GPL-2.0-or-later
 * CSD ARM ABI bindings for the one SIM1 callback and Linux sample read. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* csd opens its plugins with RTLD_NOW | RTLD_DEEPBIND. Keep immediate
 * binding and select the board driver only for the SIM1 plugin. */
extern int uim_binding(const char *, int);
void *dlopen(const char *path, int mode) {
    void *(*load)(const char *, int) = (void *(*)(const char *, int))dlsym(RTLD_NEXT, "dlopen");
    return load ? load(path, uim_binding(path, mode)) : NULL;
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
