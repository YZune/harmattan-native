/* Unprivileged, bounded MP3 player for original, hash-checked PR1.3 tones.
 * The only argument is a track number. No file names or URLs from clients. */
#include <fcntl.h>
#include <mpg123.h>
#include <pulse/simple.h>
#include <string.h>
#include <unistd.h>

#ifdef WITH_ACOUSTIC
#include "tone_check.h"
/* Same local server and speaker worker as all ordinary playback. */
static int reference_playback(void) {
    alarm(5);
    int error;
    const pa_sample_spec format = {PA_SAMPLE_S16LE, 48000, 2};
    const pa_buffer_attr attr = {192000, 96000, 48000, 3840, (uint32_t)-1};
    pa_simple *out = pa_simple_new("unix:/run/pulse/native", "Harmattan", PA_STREAM_PLAYBACK,
                                   "fajita", "Test", &format, NULL, &attr, &error);
    if (!out)
        return 1;
    for (int n = 0; n < HOLD * STEPS; ++n) {
        int16_t stereo[BLOCK * 2];
        reference(stereo, n);
        if (pa_simple_write(out, stereo, sizeof stereo, &error))
            return 2;
    }
    int failed = pa_simple_drain(out, &error);
    pa_simple_free(out);
    return failed ? 3 : 0;
}
#endif

int main(int argc, char **argv) {
#ifdef WITH_ACOUSTIC
    if (argc == 2 && !strcmp(argv[1], "--reference"))
        return reference_playback();
#endif
    if (argc != 2)
        return 1;
    int check = !strcmp(argv[1], "--check");
    if (!check && (strlen(argv[1]) != 1 || argv[1][0] < '1' || argv[1][0] > '5'))
        return 1;
    alarm(60);
    char path[] = "/etc/tone1.mp3";
    path[9] = check ? '1' : argv[1][0];
    int error = 0, channels, encoding;
    long rate;
    if (mpg123_init() != MPG123_OK)
        return 2;
    mpg123_handle *in = mpg123_new(NULL, &error);
    int direct = !check && !access("/run/music", W_OK);
    if (!in || (direct && (mpg123_param(in, MPG123_FORCE_RATE, 48000, 0) != MPG123_OK ||
                           mpg123_param(in, MPG123_ADD_FLAGS, MPG123_FORCE_STEREO, 0) != MPG123_OK)) ||
        mpg123_open(in, path) != MPG123_OK ||
        mpg123_getformat(in, &rate, &channels, &encoding) != MPG123_OK ||
        rate < 8000 || rate > 48000 || (channels != 1 && channels != 2) ||
        encoding != MPG123_ENC_SIGNED_16)
        return 3;
    if (check) {
        unsigned char samples[8192];
        size_t length = 0;
        if (mpg123_read(in, samples, sizeof samples, &length) != MPG123_OK || !length)
            return 7;
        mpg123_close(in);
        mpg123_delete(in);
        mpg123_exit();
        return 0;
    }
    pa_sample_spec format = {PA_SAMPLE_S16LE, (uint32_t)rate, (uint8_t)channels};
    int fd = direct ? open("/run/music", O_WRONLY | O_NOFOLLOW | O_CLOEXEC) : -1;
    if (direct && (fd < 0 || rate != 48000 || channels != 2))
        return 8;
    /* Bound queued audio and request small refills. The normal desktop
     * defaults leave long gaps between bursts on a FIFO-backed sink. */
    unsigned bytes = (unsigned)rate * channels * sizeof(int16_t);
    pa_buffer_attr attr = {.maxlength = bytes, .tlength = bytes / 2, .prebuf = bytes / 4,
                           .minreq = (bytes / 50) & ~3u, .fragsize = (uint32_t)-1};
    pa_simple *out = direct ? NULL : pa_simple_new("unix:/run/pulse/native", "Harmattan",
                               PA_STREAM_PLAYBACK, "fajita", "Tones", &format, NULL, &attr, &error);
    if (!direct && !out)
        return 4;
    int rc;
    do {
        size_t len = 0;
        unsigned char pcm[8192];
        rc = mpg123_read(in, pcm, sizeof pcm, &len);
        if (direct) {
            for (size_t sent = 0; sent < len;) {
                ssize_t n = write(fd, pcm + sent, len - sent);
                if (n <= 0)
                    return 5;
                sent += n;
            }
        } else if (len && pa_simple_write(out, pcm, len, &error))
            return 5;
    } while (rc == MPG123_OK);
    int valid = rc == MPG123_DONE;
    if (direct)
        close(fd);
    else {
        valid &= !pa_simple_drain(out, &error);
        pa_simple_free(out);
    }
    mpg123_close(in);
    mpg123_delete(in);
    mpg123_exit();
    return valid ? 0 : 6;
}
