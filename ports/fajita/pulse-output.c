/* Read only the original server's final stereo mix, never a microphone.
 * The unprivileged ARM32 client has the write end of a single RAM pipe. */
#include <errno.h>
#include <pulse/simple.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void) {
    struct stat st;
    if (getuid() != 1000 || fstat(1, &st) || !S_ISFIFO(st.st_mode))
        return 1;
    const pa_sample_spec format = {PA_SAMPLE_S16LE, 48000, 2};
    const pa_buffer_attr buffer = {19200, (uint32_t)-1, (uint32_t)-1, (uint32_t)-1, 3840};
    int error;
    pa_simple *mix = pa_simple_new("unix:/var/run/pulse/native", "Fajita", PA_STREAM_RECORD,
                                   "fajita.monitor", "Speaker", &format, NULL, &buffer, &error);
    if (!mix)
        return 2;
    for (;;) {
        char samples[3840];
        if (pa_simple_read(mix, samples, sizeof samples, &error))
            return 3;
        for (size_t done = 0; done < sizeof samples;) {
            ssize_t n = write(1, samples+done, sizeof samples-done);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0)
                return 4;
            done += n;
        }
    }
}
