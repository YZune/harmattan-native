/* Probe only. Read PR1.3 playback metadata without recording samples. */
#include <pulse/pulseaudio.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static uint32_t client;
static int streams, matches;

static void playback(pa_context *c, const pa_sink_input_info *i, int end, void *data) {
    (void)c;
    (void)data;
    if (!end && i && i->client == client) {
        ++streams;
#ifdef MUSIC_PCM_CHECK
        printf("MUSIC stream=%u client=%u sink=%u rate=%u channels=%u mute=%d volume=%u\n",
               i->index, client, i->sink, i->sample_spec.rate, i->sample_spec.channels,
               i->mute, pa_cvolume_max(&i->volume));
#else
        printf("GAME stream=%u client=%u sink=%u rate=%u channels=%u mute=%d\n",
               i->index, client, i->sink, i->sample_spec.rate, i->sample_spec.channels, i->mute);
#endif
    }
}

static void owner(pa_context *c, const pa_client_info *i, int end, void *data) {
    (void)c;
    if (!end && i && i->proplist) {
        const char *pid = pa_proplist_gets(i->proplist, PA_PROP_APPLICATION_PROCESS_ID);
        if (pid && !strcmp(pid, data)) {
            client = i->index;
            ++matches;
        }
    }
}

static int finish(pa_mainloop *loop, pa_operation *op) {
    if (!op)
        return 0;
    while (pa_operation_get_state(op) == PA_OPERATION_RUNNING)
        if (pa_mainloop_iterate(loop, 1, NULL) < 0)
            break;
    int ok = pa_operation_get_state(op) == PA_OPERATION_DONE;
    pa_operation_unref(op);
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 2 || getuid() != 1000)
        return 1;
    alarm(2);
    pa_mainloop *loop = pa_mainloop_new();
    pa_context *c = loop ? pa_context_new(pa_mainloop_get_api(loop), "Playback observer") : NULL;
    if (!c || pa_context_connect(c, "unix:/var/run/pulse/native", PA_CONTEXT_NOAUTOSPAWN, NULL) < 0)
        return 2;
    while (pa_context_get_state(c) != PA_CONTEXT_READY)
        if (!PA_CONTEXT_IS_GOOD(pa_context_get_state(c)) || pa_mainloop_iterate(loop, 1, NULL) < 0)
            return 3;
    /* Stream labels are not unique. Resolve the application client by PID
     * before checking which sink input that client actually owns. */
    if (!finish(loop, pa_context_get_client_info_list(c, owner, argv[1])) || matches != 1)
        return 4;
    if (!finish(loop, pa_context_get_sink_input_info_list(c, playback, NULL)) || streams != 1)
        return 5;
#ifdef MUSIC_PCM_CHECK
    printf("MUSIC playback_pid=%s\n", argv[1]);
#else
    printf("GAME playback_pid=%s\n", argv[1]);
#endif
    pa_context_disconnect(c);
    pa_context_unref(c);
    pa_mainloop_free(loop);
    return 0;
}
