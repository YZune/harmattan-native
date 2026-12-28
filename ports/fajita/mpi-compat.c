/* In MProgressIndicator alone, supply GStreamer's XOverlay interface on
 * Xorg and route the movie's own audio stream to the PR1.3 sound server. */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/extensions/XShm.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/signalfd.h>
#include <time.h>
#include <unistd.h>
#include "startup_sample.h"

/* XImage and the GL logo share an ordinary redirected window on the
 * 6T. Ask the PR1.3 compositor to keep this one surface above its
 * notification layer (5.5) while it exists. Never restack another client,
 * change the focus or alter sysuid's notification policy. */
int XMapWindow(Display *display, Window window) {
    typeof(&XMapWindow) map = dlsym(RTLD_NEXT, "XMapWindow");
    Dl_info caller;
    if (dladdr(__builtin_return_address(0), &caller) && caller.dli_fname &&
        strstr(caller.dli_fname, "MProgressIndicator")) {
        const unsigned long layer = 6;
        Atom atom = XInternAtom(display, "_MEEGO_STACKING_LAYER", False);
        XChangeProperty(display, window, atom, XA_CARDINAL, 32, PropModeReplace,
                        (const unsigned char *)&layer, 1);
        fprintf(stderr, "MPI layer=%lu\n", layer);
    }
    return map(display, window);
}

extern void g_object_set(void *, const char *, ...);
extern void g_object_get(void *, const char *, ...);

/* The pinned decoder uses a convenience function added after the
 * handset's 0.10 release. Both underlying operations are in PR1.3. */
extern void *gst_static_pad_template_get(void *);
extern void gst_element_class_add_pad_template(void *, void *);
void gst_element_class_add_static_pad_template(void *klass, void *description) {
    gst_element_class_add_pad_template(klass, gst_static_pad_template_get(description));
}

extern void *gst_element_factory_find(const char *);
extern void gst_plugin_feature_set_rank(void *, unsigned);
extern void gst_object_unref(void *);
typedef int (*watch_func)(void *, void *, void *);
static watch_func original_watch;
static void *pipeline;

/* The original signal(2) entry point closes the whole playbin2 pipeline
 * and exits. Invoke it on the GLib thread, outside a signal handler. */
extern int mpi_watch_stop(void);

int mpi_stop_fd(void) {
    sigset_t stop;
    if (sigemptyset(&stop) || sigaddset(&stop, SIGTERM))
        return -1;
    return signalfd(-1, &stop, SFD_NONBLOCK | SFD_CLOEXEC);
}

int mpi_take_stop(int fd) {
    struct signalfd_siginfo info;
    return read(fd, &info, sizeof info) == sizeof info && info.ssi_signo == SIGTERM;
}

void mpi_finish(void) {
    struct sigaction action;
    Dl_info owner;
    if (sigaction(SIGTERM, NULL, &action) || (action.sa_flags & SA_SIGINFO) ||
        !dladdr((void *)action.sa_handler, &owner) || !owner.dli_fname ||
        !strstr(owner.dli_fname, "MProgressIndicator"))
        _exit(125);
    fprintf(stderr, "MPI stop=1\n");
    action.sa_handler(SIGTERM);
}

static int report_message(void *bus, void *message, void *data) {
    /* GstMessage in the pinned ARM32 0.10 ABI. MPI's watch reads these
     * same fields. It sends VIDEO_END on both EOS and ERROR. */
    unsigned type;
    memcpy(&type, (char *)message+24, sizeof type);
    if (type == 1)
        fprintf(stderr, "MPI eos=1\n");
    else if (type == 2)
        fprintf(stderr, "MPI error=1\n");
    int result = original_watch(bus, message, data);
    if (type == 1 || type == 2)
        fprintf(stderr, "MPI bus_return=%u\n", type);
    return result;
}

unsigned gst_bus_add_watch(void *bus, watch_func watch, void *data) {
    typeof(&gst_bus_add_watch) add = dlsym(RTLD_NEXT, "gst_bus_add_watch");
    Dl_info caller;
    if (!dladdr(__builtin_return_address(0), &caller) || !caller.dli_fname ||
        !strstr(caller.dli_fname, "MProgressIndicator"))
        return add(bus, watch, data);
    original_watch = watch;
    if (!mpi_watch_stop())
        _exit(125);
    fprintf(stderr, "MPI watch=1\n");
    return add(bus, report_message, data);
}
static unsigned frames, first, last, longest;
static unsigned now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return 1000u * t.tv_sec + t.tv_nsec / 1000000;
}

void *gst_element_factory_make(const char *name, const char *id) {
    void *(*make)(const char *, const char *) = dlsym(RTLD_NEXT, "gst_element_factory_make");
    if (!strcmp(name, "omapxvsink")) {
        void *sink = make("ximagesink", id);
#ifdef FAJITA_LINUX_739
        /* The compositor keeps MPI's fixed-size redirected window. A second
         * XImage submission on Expose would replay the previous movie frame
         * outside the playback clock. Keep preroll and every decoded frame. */
        if (sink) {
            /* No interactive input before Home. Avoid an X event thread
             * competing with the final sink state change. */
            int redraw = 1, events = 1;
            g_object_set(sink, "handle-expose", 0, "handle-events", 0, NULL);
            g_object_get(sink, "handle-expose", &redraw, "handle-events", &events, NULL);
            fprintf(stderr, "MPI expose=%d\n", redraw);
            fprintf(stderr, "MPI events=%d\n", events);
        }
#endif
        fprintf(stderr, "MPI sink=%d\n", !!sink);
        return sink;
    }
    if (!strcmp(name, "playbin2")) {
        /* The original registry also contains the N9 DSP decoder. */
        void *decoder = gst_element_factory_find("xviddec");
        fprintf(stderr, "MPI decoder=%d\n", !!decoder);
        if (decoder) {
            gst_plugin_feature_set_rank(decoder, 512);
            gst_object_unref(decoder);
        }
    }
    void *element = make(name, id);
    if (element && !strcmp(name, "playbin2")) {
        void *audio = make("pulsesink", NULL);
        if (audio) {
            g_object_set(audio, "server", "unix:/var/run/pulse/native", "device", "fajita", NULL);
            g_object_set(element, "audio-sink", audio, NULL);
        }
        pipeline = element;
        fprintf(stderr, "MPI audio=%d\n", !!audio);
    }
    return element;
}

int gst_element_set_state(void *element, int state) {
    int (*set)(void *, int) = dlsym(RTLD_NEXT, "gst_element_set_state");
    int rc = set(element, state);
    if (element && element == pipeline) {
        fprintf(stderr, "MPI state=%d result=%d\n", state, rc);
        if (state == 1)
            fprintf(stderr, "MPI movie=%u span=%u gap=%u\n", frames, last-first, longest);
    }
    return rc;
}

/* Observe actual XImage submissions, including preroll. Exclude EGL
 * uploads from the same process. Never write image data to the log. */
Bool XShmPutImage(Display *d, Drawable w, GC gc, XImage *im, int x, int y, int dx, int dy,
                  unsigned width, unsigned height, Bool event) {
    typeof(&XShmPutImage) put = dlsym(RTLD_NEXT, "XShmPutImage");
    Bool ok = put(d, w, gc, im, x, y, dx, dy, width, height, event);
    Dl_info source;
    if (!ok || !dladdr(__builtin_return_address(0), &source) || !source.dli_fname)
        return ok;
    if (strstr(source.dli_fname, "libGLESv2.so")) {
        fprintf(stderr, "MPI upload=0 time=%u hash=%u\n", now(), startup_grid(im, 0));
    } else if (strstr(source.dli_fname, "libgstximagesink.so")) {
        unsigned t = now();
        if (!frames) {
            first = t;
            int fd = open("/tmp/mpi-playing", O_WRONLY | O_CREAT | O_EXCL, 0600);
            if (fd >= 0)
                close(fd);
        } else if (t - last > longest)
            longest = t - last;
        last = t;
        fprintf(stderr, "MPI upload=%u time=%u hash=%u\n", ++frames, t, startup_grid(im, 0));
    }
    return ok;
}
