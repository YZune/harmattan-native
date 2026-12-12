/* ARM32. Exercise the original PR1.3 PulseAudio client with a real sample. */
#include <pulse/simple.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    alarm(7);
    FILE *input = fopen("/etc/chime.wav", "rb");
    unsigned char header[44];
    static unsigned char pcm[101712];
    if (!input || fread(header, 1, sizeof header, input) != sizeof header ||
        memcmp(header, "RIFF", 4) || memcmp(header + 8, "WAVEfmt ", 8) ||
        memcmp(header + 20, "\1\0\2\0\200\273\0\0", 8) || memcmp(header + 32, "\4\0\20\0data", 8) ||
        fread(pcm, 1, sizeof pcm, input) != sizeof pcm || fgetc(input) != EOF)
        return 1;
    fclose(input);
    const pa_sample_spec format = {PA_SAMPLE_S16LE, 48000, 2};
    int error = 0;
    const pa_buffer_attr attr = {192000, 96000, 48000, 3840, (uint32_t)-1};
    pa_simple *out = pa_simple_new("unix:/run/pulse/native", "Harmattan", PA_STREAM_PLAYBACK,
                                   "fajita", "Chat", &format, NULL, &attr, &error);
    if (!out)
        return 2;
    int rc = pa_simple_write(out, pcm, sizeof pcm, &error) ? 3 : pa_simple_drain(out, &error) ? 4 : 0;
    pa_simple_free(out);
    return rc;
}
