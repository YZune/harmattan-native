/* The locked SDK subset has no GStreamer headers. Use only opaque handles
 * and exported functions of the original PR1.3 GStreamer 0.10 libraries. */
#include <stdint.h>
#include <unistd.h>

extern int gst_init_check(int *, char ***, void **);
extern void *gst_pipeline_new(const char *);
extern void *gst_element_factory_make(const char *, const char *);
extern void g_object_set(void *, const char *, ...);
extern int gst_bin_add(void *, void *);
extern int gst_element_link(void *, void *);
extern void *gst_element_get_bus(void *);
extern int gst_element_set_state(void *, int);
extern void *gst_bus_timed_pop_filtered(void *, uint64_t, unsigned);
extern void gst_mini_object_unref(void *);
extern void gst_object_unref(void *);

enum { GST_STATE_NULL = 1, GST_STATE_PLAYING = 4, GST_MESSAGE_EOS = 1 };

int main(void) {
    alarm(10);
    if (getuid() != 1000 || !gst_init_check(NULL, NULL, NULL))
        return 1;
    void *pipeline = gst_pipeline_new("startup");
    if (!pipeline)
        return 2;
    const char *elements[] = {"filesrc", "mpegaudioparse", "nokiamp3dec", "audioconvert", "pulsesink"};
    void *last = NULL;
    for (unsigned i = 0; i < sizeof elements / sizeof elements[0]; ++i) {
        void *part = gst_element_factory_make(elements[i], NULL);
        if (!part || !gst_bin_add(pipeline, part))
            return 10 + i;
        if (!last)
            g_object_set(part, "location", "/etc/startup.mp3", NULL);
        else if (!gst_element_link(last, part))
            return 20 + i;
        last = part;
    }
    g_object_set(last, "server", "unix:/var/run/pulse/native", "device", "fajita", NULL);
    void *bus = gst_element_get_bus(pipeline);
    if (!bus || !gst_element_set_state(pipeline, GST_STATE_PLAYING))
        return 3;
    void *eos = gst_bus_timed_pop_filtered(bus, 8000000000ULL, GST_MESSAGE_EOS);
    int completed = eos != NULL;
    if (eos)
        gst_mini_object_unref(eos);
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(bus);
    gst_object_unref(pipeline);
    return completed ? 0 : 4;
}
