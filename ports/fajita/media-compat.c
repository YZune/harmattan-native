/* GStreamer compatibility for PR1.3 clients on the OnePlus 6T:
 * the N9 OMAP overlay sink has no hardware here, so render into the same
 * X window with ximagesink, offer the software Xvid decoder ranked above
 * the absent DSP decoder, let playbin2 convert to the formats this
 * ximagesink accepts, and provide the one later GStreamer helper used by
 * the locked Debian Xvid plugin. No stream, policy or UI is replaced. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>

static void *gst_handle, *object_handle, *glib_handle;

static void *glib_symbol(const char *name) {
    void *symbol = dlsym(RTLD_DEFAULT, name);
    if (symbol)
        return symbol;
    symbol = dlsym(RTLD_NEXT, name);
    if (symbol)
        return symbol;
    const char *library = (!strncmp(name, "g_object_", 9) || !strncmp(name, "g_signal_", 9)) ?
                          "libgobject-2.0.so.0" : "libglib-2.0.so.0";
    void **handle = library[4] == 'o' ? &object_handle : &glib_handle;
    if (!*handle)
        *handle = dlopen(library, RTLD_LAZY | RTLD_NOLOAD);
    if (!*handle)
        *handle = dlopen(library, RTLD_LAZY);
    return *handle ? dlsym(*handle, name) : NULL;
}

static void *gst_symbol(const char *name) {
    void *symbol = dlsym(RTLD_NEXT, name);
    if (symbol)
        return symbol;
    if (!gst_handle) {
        gst_handle = dlopen("libgstreamer-0.10.so.0", RTLD_LAZY | RTLD_NOLOAD);
        if (!gst_handle)
            gst_handle = dlopen("/usr/lib/libgstreamer-0.10.so.0", RTLD_LAZY);
    }
    return gst_handle ? dlsym(gst_handle, name) : NULL;
}

void gst_element_class_add_static_pad_template(void *klass, void *description) {
    void *(*get)(void *) = gst_symbol("gst_static_pad_template_get");
    void (*add)(void *, void *) = gst_symbol("gst_element_class_add_pad_template");
    if (get && add && klass && description)
        add(klass, get(description));
}

void *gst_element_factory_find(const char *name) {
    void *(*find)(const char *) = gst_symbol("gst_element_factory_find");
    if (!find)
        return NULL;
    if (name && !strcmp(name, "omapxvsink"))
        return find("ximagesink");
    return find(name);
}

static void prefer_xvid(void) {
    void *(*find)(const char *) = gst_symbol("gst_element_factory_find");
    void (*rank)(void *, unsigned) = gst_symbol("gst_plugin_feature_set_rank");
    void (*unref)(void *) = gst_symbol("gst_object_unref");
    if (!find || !rank || !unref)
        return;
    void *decoder = find("xviddec");
    if (decoder) {
        rank(decoder, 512);
        unref(decoder);
    }
}

void *gst_element_factory_make(const char *name, const char *id) {
    void *(*make)(const char *, const char *) = gst_symbol("gst_element_factory_make");
    if (!make)
        return NULL;
    if (!name)
        return make(name, id);
    if (!strcmp(name, "omapxvsink"))
        return make("ximagesink", id);
    if (!strcmp(name, "playbin2") || !strcmp(name, "playbin"))
        prefer_xvid();
    return make(name, id);
}

/* The original omapxvsink accepts the native decoder output. The
 * PR1.3 ximagesink only advertises raw RGB, so clear playbin2's
 * NATIVE_VIDEO flag (64) to let it insert ffmpegcolorspace. */
static void allow_colorspace_conversion(void *element, const char *name) {
    if (!element || !name ||
        (strcmp(name, "playbin2") && strcmp(name, "playbin")))
        return;
    void (*object_get)(void *, const char *, ...) = glib_symbol("g_object_get");
    void (*object_set)(void *, const char *, ...) = glib_symbol("g_object_set");
    if (!object_get || !object_set)
        return;
    int flags = 0;
    object_get(element, "flags", &flags, NULL);
    if (flags & 64)
        object_set(element, "flags", flags & ~64, NULL);
}

int gst_element_set_state(void *element, int state) {
    int (*real)(void *, int) = gst_symbol("gst_element_set_state");
    if (state >= 3 && element) {
        void *(*get_factory)(void *) = gst_symbol("gst_element_get_factory");
        const char *(*feature_name)(void *) = gst_symbol("gst_plugin_feature_get_name");
        void *factory = get_factory ? get_factory(element) : NULL;
        const char *name = factory && feature_name ? feature_name(factory) : NULL;
        allow_colorspace_conversion(element, name);
    }
    return real ? real(element, state) : -1;
}

#ifdef MUSIC_PCM_CHECK
#include <pulse/stream.h>
#include <stdbool.h>
#include <sys/socket.h>
#include "player_pcm.h"

extern bool player_pcm_observe(struct player_meter *, unsigned, unsigned, unsigned,
                               const void *, size_t);

/* libgstpulse loads its dependencies locally. Resolve the same libpulse
 * that owns the stream and forward every argument, including ownership. */
int pa_stream_write(pa_stream *s, const void *data, size_t len, pa_free_cb_t release,
                    int64_t offset, pa_seek_mode_t seek) {
    static struct player_meter meter;
    static unsigned char busy;
    void *lib = dlopen("libpulse.so.0", RTLD_LAZY | RTLD_NOLOAD);
    if (!lib)
        return -1;
    __typeof__(&pa_stream_write) original = dlsym(lib, "pa_stream_write");
    __typeof__(&pa_stream_get_sample_spec) spec = dlsym(lib, "pa_stream_get_sample_spec");
    __typeof__(&pa_stream_get_index) index = dlsym(lib, "pa_stream_get_index");
    const pa_sample_spec *format = spec ? spec(s) : NULL;
    int measuring = format && format->format == PA_SAMPLE_S16LE && index &&
                    !__atomic_test_and_set(&busy, __ATOMIC_ACQUIRE);
    struct player_meter next;
    bool emit = false;
    if (measuring) {
        next = meter;
        emit = player_pcm_observe(&next, index(s), format->rate, format->channels, data, len);
    }
    int rc = original ? original(s, data, len, release, offset, seek) : -1;
    if (measuring) {
        if (!rc) {
            meter = next;
            if (emit)
                send(PLAYER_PCM_FD, &meter, sizeof meter, MSG_NOSIGNAL | MSG_DONTWAIT);
        }
        __atomic_clear(&busy, __ATOMIC_RELEASE);
    }
    dlclose(lib);
    return rc;
}
#endif
