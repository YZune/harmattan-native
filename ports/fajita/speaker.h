/* Only the fajita HiFi speaker route. No capture PCM, amplifier calibration,
 * or analogue gain changes. All output passes through the same limiter. */
#include <tinyalsa/asoundlib.h>
#include <sound/asound.h>

enum { FRAMES = 1024, CHANNELS = 2, SAMPLES = FRAMES * CHANNELS };
#ifdef FAJITA_LINUX_739
/* 7.3 Q6ASM requires whole 10 ms fragments. The PulseAudio reader keeps
 * its 1024-frame blocks and ALSA queues complete hardware periods. */
enum { PLAYBACK_PERIOD = 2 * (48000 / 100) };
#else
enum { PLAYBACK_PERIOD = FRAMES };
#endif
struct speaker {
    struct mixer *mixer;
    struct mixer_ctl *route;
    struct pcm *pcm;
    int periods, peak, written;
};

#include "amplifier.h"

/* The packaged TinyALSA calls pcm_state() before each read/write. On
 * this kernel its sync_ptr fallback can commit a stale application offset.
 * Open/configure with TinyALSA but prepare only once and leave both ring
 * pointers with ALSA. A successful ioctl alone is not proof of progress. */
static int transfer_frames(struct pcm *pcm, unsigned long operation, int16_t *data, unsigned frames) {
    struct snd_xferi transfer = {.buf = data, .frames = frames};
    int rc;
    do {
        rc = ioctl(pcm_get_file_descriptor(pcm), operation, &transfer);
    } while (rc < 0 && errno == EINTR);
    return !rc && transfer.result == frames;
}

static int transfer_period(struct pcm *pcm, unsigned long operation, int16_t *data) {
    return transfer_frames(pcm, operation, data, FRAMES);
}

static int period(struct speaker *s, const int16_t *src, int volume) {
    int16_t samples[SAMPLES] = {0};
    /* The 6T has one loudspeaker. Send the same downmix in both slots. */
    if (src && volume >= 1 && volume <= 5)
        for (int i = 0; i < SAMPLES; i += 2) {
            int mono = (src[i] + src[i+1]) * volume / 32;
            samples[i] = samples[i+1] = mono;
            if (abs(mono) > s->peak)
                s->peak = abs(mono);
        }
    if (!transfer_period(s->pcm, SNDRV_PCM_IOCTL_WRITEI_FRAMES, samples)) {
        dprintf(1, "AUDIO write_error=%d attempted=%d\n", errno, s->written);
        return 8;
    }
    s->written += FRAMES;
    if (src && ++s->periods == 7)
        audio_path(s, volume, s->peak);
    return 0;
}

static int silence(struct speaker *s, int n) {
    for (int i = 0; i < n; i++)
        if (period(s, NULL, 0))
            return 8;
    return 0;
}

/* Try only the two read-only state attributes of the codec in the 6T DT.
 * Never read calibration or write to debugfs. */
static void amplifier_status(void) {
    static int sampled;
    if (sampled)
        return;
    char fw[32], dsp[32];
    int known = !get("/sys/kernel/debug/tfa9894-34/fw-state", fw, sizeof fw) &&
                !get("/sys/kernel/debug/tfa9894-34/dsp-state", dsp, sizeof dsp);
    dprintf(1, "AUDIO amplifier=%d firmware=%d active=%d\n", known,
            known && !strcmp(fw, "Ok"), known && !strcmp(dsp, "Init complete"));
    sampled = 1;
}

static int speaker_close(struct speaker *s, int rc) {
    if (s->pcm) {
        if (!rc)
            rc = silence(s, 4);
#ifdef FAJITA_LINUX_739
        /* A partial last period would never be submitted to the DSP. Only
         * pad the silent tail. The active and muted frame counters are upstream. */
        int remainder = s->written % PLAYBACK_PERIOD;
        if (!rc && remainder) {
            int16_t zeros[PLAYBACK_PERIOD * CHANNELS] = {0};
            int pad = PLAYBACK_PERIOD - remainder;
            if (!transfer_frames(s->pcm, SNDRV_PCM_IOCTL_WRITEI_FRAMES, zeros, pad))
                rc = 8;
            else
                s->written += pad;
        }
#endif
        if (!rc) {
            amplifier_status();
            static int flows;
            if (flows++ < 6) {
                struct snd_pcm_status pcm = {0};
                if (!ioctl(pcm_get_file_descriptor(s->pcm), SNDRV_PCM_IOCTL_STATUS, &pcm))
                    dprintf(1, "AUDIO flow written=%d hw=%lu app=%lu state=%d peak=%d\n",
                            s->written, (unsigned long)pcm.hw_ptr, (unsigned long)pcm.appl_ptr,
                            (int)pcm.state, s->peak);
            }
        }
        if (!rc && ioctl(pcm_get_file_descriptor(s->pcm), SNDRV_PCM_IOCTL_DRAIN))
            rc = 9;
        pcm_close(s->pcm);
    }
    if (s->route && mixer_ctl_set_value(s->route, 0, 0) && !rc)
        rc = 10;
    if (s->mixer)
        mixer_close(s->mixer);
    memset(s, 0, sizeof *s);
    return rc;
}

static int speaker_open(struct speaker *s) {
    s->mixer = mixer_open(0);
    if (!s->mixer)
        return 4;
    const char *name = mixer_get_name(s->mixer);
    if (!name || (!strstr(name, "OnePlus 6T") && !strstr(name, "OnePlus6T")))
        return speaker_close(s, 5);
    s->route = mixer_get_ctl_by_name(s->mixer, "QUAT_MI2S_RX Audio Mixer MultiMedia3");
    if (!s->route || mixer_ctl_set_value(s->route, 0, 1) || mixer_ctl_get_value(s->route, 0) != 1)
        return speaker_close(s, 6);
    struct pcm_config config = {.channels = CHANNELS, .rate = 48000, .format = PCM_FORMAT_S16_LE,
                                .period_size = PLAYBACK_PERIOD, .period_count = 8,
                                .start_threshold = 8 * PLAYBACK_PERIOD};
    s->pcm = pcm_open(0, 2, PCM_OUT, &config);
    if (!s->pcm || !pcm_is_ready(s->pcm) ||
        ioctl(pcm_get_file_descriptor(s->pcm), SNDRV_PCM_IOCTL_PREPARE))
        return speaker_close(s, 7);
#ifdef FAJITA_LINUX_739
    struct snd_pcm_status initial = {0};
    if (ioctl(pcm_get_file_descriptor(s->pcm), SNDRV_PCM_IOCTL_STATUS, &initial) ||
        initial.state != SNDRV_PCM_STATE_PREPARED || initial.hw_ptr || initial.appl_ptr ||
        initial.avail != 8 * PLAYBACK_PERIOD)
        return speaker_close(s, 7);
    dprintf(1, "AUDIO q6asm prepared=%lu period=%u\n", (unsigned long)initial.avail, config.period_size);
#endif
    return silence(s, 8) ? speaker_close(s, 8) : 0;
}

#ifndef WITH_RETAIL_UI
/* Local fallback if the application sound server cannot start. */
static int play_chime(int volume) {
    if (volume < 1 || volume > 5)
        return 1;
    int fd = open("/etc/chime.wav", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    static unsigned char wav[101756] __attribute__((aligned(4)));
    if (fd < 0)
        return 2;
    ssize_t length = read(fd, wav, sizeof wav);
    close(fd);
    if (length != sizeof wav || memcmp(wav, "RIFF", 4) || memcmp(wav + 8, "WAVEfmt ", 8) ||
        memcmp(wav + 20, "\1\0\2\0\200\273\0\0", 8) || memcmp(wav + 32, "\4\0\20\0data", 8))
        return 3;
    struct speaker s = {0};
    int rc = speaker_open(&s);
    if (rc)
        return rc;
    for (size_t pos = 44; pos < sizeof wav && !rc; pos += SAMPLES * 2) {
        int16_t samples[SAMPLES] = {0};
        size_t left = sizeof wav - pos;
        memcpy(samples, wav + pos, left < sizeof samples ? left : sizeof samples);
        rc = period(&s, samples, volume);
    }
    return speaker_close(&s, rc);
}
#endif
