/* PR1.3 system mode drops to the pulse account before loading its
 * profile. Playback clients run as UID 1000. Only the PCM worker can
 * change the 6T mixer route. */
#include <grp.h>
#include <sys/mman.h>

static struct audio_meter {
#ifdef PR13_UPSTART
    volatile int received;
#endif
    volatile int volume, frames, drained, error, playing, active, starved, interrupted;
#ifdef WCN739_DAILY
    volatile int voice_speaker, speaker_open;
#endif
#ifdef APPS_CHECK
    volatile int muted_frames;
#ifdef PR13_UPSTART
    volatile int silent_frames;
#endif
#endif
} *meter;
static pid_t pulse, sink, player;
static long sound_since;
static int startup_tone, client_tested;

#ifdef WITH_RETAIL_UI
#define SOUND_SERVER "/usr/bin/pulseaudio"
static pid_t monitor;
#else
#define SOUND_SERVER "/bin/pulseaudio"
#endif

static pid_t sound_process(char *const args[], int output) {
    pid_t pid = fork();
    if (!pid) {
#ifndef PR13_UPSTART
        int server = !strcmp(args[0], SOUND_SERVER);
        if (server) {
            int log = open("/run/pulse-start", O_CREAT | O_EXCL | O_CLOEXEC | O_WRONLY, 0600);
            if (log >= 0) {
                dup2(log, 2);
                close(log);
            }
        }
#endif
        if (dup2(output, 1) < 0 || setgroups(0, NULL))
            _exit(126);
#if defined(WITH_RETAIL_UI) && !defined(PR13_UPSTART)
        if (server) {
            /* System mode does its own initgroups/setresgid/setresuid.
             * Only the pinned program and script can use this path. */
            unsetenv("PULSE_RUNTIME_PATH");
            unsetenv("PULSE_STATE_PATH");
            unsetenv("PULSE_COOKIE");
            unsetenv("DBUS_SESSION_BUS_ADDRESS");
        } else
#endif
        if (setgid(1000) || setuid(1000) || getuid() != 1000)
            _exit(126);
#ifdef WITH_RESIDENT
        if (access("/run/resident", F_OK))
#endif
#ifdef WITH_MCOMPOSITOR
            alarm(COMPOSITOR_LIFETIME);
#else
            alarm(UI_SECONDS + 10);
#endif
        execv(args[0], args);
        _exit(127);
    }
    return pid;
}

#ifndef PR13_UPSTART
static pid_t desktop_process(char *const args[]) {
    return sound_process(args, 2);
}
#endif

/* Read complete stereo frames even when a PulseAudio FIFO write is split.
 * Pace silent periods without leaving the physical speaker powered on. */
static int pump_pcm(int fd) {
    struct speaker s = {0};
    int16_t buf[SAMPLES];
    size_t have = 0;
    int quiet = 0;
    for (;;) {
        struct pollfd event = {fd, POLLIN, 0};
        /* Keep several of the eight playback periods in reserve. */
        int ready = poll(&event, 1, s.pcm ? 40 : 240);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0 || (ready && !(event.revents & POLLIN)))
            return speaker_close(&s, 11);
        if (ready) {
            ssize_t n = read(fd, (char *)buf + have, sizeof buf - have);
            if (n < 0 && (errno == EINTR || errno == EAGAIN))
                continue;
            if (n <= 0)
                return speaker_close(&s, 11);
            have += n;
            if (have < sizeof buf)
                continue;
#ifdef PR13_UPSTART
            meter->received = 1;
#endif
        } else if (!have && !s.pcm) {
            continue;
        } else {
            if (s.pcm && meter->playing && !quiet)
                ++meter->starved;
            if (have % (CHANNELS * sizeof(int16_t)))
                return speaker_close(&s, 12);
            memset((char *)buf + have, 0, sizeof buf - have);
        }
        have = 0;
#ifdef WCN739_DAILY
        /* Yield QUAT_MI2S_RX/TFA9894 while VoiceMMode1 owns the loudspeaker. */
        if (__atomic_load_n(&meter->voice_speaker, __ATOMIC_SEQ_CST)) {
            if (s.pcm) {
                int rc = speaker_close(&s, 0);
                __atomic_store_n(&meter->speaker_open, 0, __ATOMIC_SEQ_CST);
                meter->active = 0;
                if (rc)
                    return rc;
                ++meter->drained;
                quiet = 0;
            }
            continue;
        }
#endif
        int volume = meter->volume;
        int active = 0;
#ifdef APPS_CHECK
        /* Count only non-silent blocks received from the local PulseAudio
         * sink before attenuation. The normal speaker path stays muted. */
        if (!volume) {
            int i = 0;
            while (i < SAMPLES && !buf[i])
                ++i;
            if (i < SAMPLES)
                meter->muted_frames += FRAMES;
#ifdef PR13_UPSTART
            else if (ready) /* Exclude locally padded underruns. */
                meter->silent_frames += FRAMES;
#endif
        }
#endif
        for (int i = 0; i < SAMPLES && volume; ++i)
            active |= buf[i] * volume / 16;
        if (!active && !s.pcm) {
#ifndef WITH_RETAIL_UI
            usleep(1000000 * FRAMES / 48000);
#endif
            continue;
        }
        if (!s.pcm) {
#ifdef PR13_DATA_PREROLL
            /* The FIFO must continue draining while pre-movie notifications
             * are muted. Count these blocks separately, before opening ALSA. */
            extern int store_wait_for_preroll(int, int);
            static unsigned before_preroll;
            if (!meter->drained) {
                if (store_wait_for_preroll(!access("/tmp/mpi-playing", F_OK),
                                           !access("/tmp/mpi-done", F_OK))) {
                    before_preroll += FRAMES;
                    continue;
                }
                dprintf(1, "AUDIO preroll_muted=%u\n", before_preroll);
            }
#endif
#ifdef WCN739_DAILY
            __atomic_store_n(&meter->speaker_open, 1, __ATOMIC_SEQ_CST);
            if (__atomic_load_n(&meter->voice_speaker, __ATOMIC_SEQ_CST)) {
                __atomic_store_n(&meter->speaker_open, 0, __ATOMIC_SEQ_CST);
                continue;
            }
#endif
#ifdef MUTE_STARTUP
            /* Arm before the first sample, even if video preroll has not
             * been observed yet. Keep buffered audio silent through drain.
             * A failed movie must not mute the first song on the desktop. */
            s.mix.muted = !meter->drained && access("/tmp/mpi-done", F_OK) != 0;
#endif
            int rc = speaker_open(&s);
            if (rc) {
#ifdef WCN739_DAILY
                __atomic_store_n(&meter->speaker_open, 0, __ATOMIC_SEQ_CST);
#endif
                return rc;
            }
        }
        if (period(&s, buf, volume))
            return speaker_close(&s, 8);
        if (active) {
            meter->active = 1;
            meter->frames += FRAMES;
            quiet = 0;
        } else if (++quiet >= 20 && (!meter->playing || quiet >= 100)) {
            if (meter->playing)
                ++meter->interrupted;
            int rc = speaker_close(&s, 0);
#ifdef WCN739_DAILY
            __atomic_store_n(&meter->speaker_open, 0, __ATOMIC_SEQ_CST);
#endif
            meter->active = 0;
            if (rc)
                return rc;
            ++meter->drained;
            quiet = 0;
        }
    }
}

#ifdef WITH_RETAIL_UI
static pid_t start_sink(void) {
    int pair[2];
    if (pipe2(pair, O_CLOEXEC))
        return -1;
    int fd = pair[0];
    pid_t pid = -1;
    if (!fcntl(fd, F_SETFL, O_NONBLOCK)) {
        monitor = sound_process((char *[]){"/bin/pulse-output", NULL}, pair[1]);
        if (monitor > 0)
            pid = fork();
    }
    close(pair[1]);
#else
static pid_t start_sink(int direct) {
    if (direct && (mkfifo("/run/music", 0600) || chown("/run/music", 1000, 1000)))
        return -1;
    int fd = open(direct ? "/run/music" : "/run/pulse/out",
                  (direct ? O_RDWR : O_RDONLY) | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    struct stat st;
    pid_t pid = -1;
    if (!fstat(fd, &st) && S_ISFIFO(st.st_mode) && st.st_uid == 1000)
        pid = fork();
#endif
    if (!pid) {
#ifdef WITH_RESIDENT
        if (access("/run/resident", F_OK))
#endif
#ifdef WITH_MCOMPOSITOR
            alarm(COMPOSITOR_LIFETIME);
#else
            alarm(UI_SECONDS + 5);
#endif
        int rc = pump_pcm(fd);
        meter->error = rc;
        _exit(rc);
    }
    close(fd);
    return pid;
}

#ifdef WCN739_DAILY
void hardware_voice_speaker(int on) {
    if (meter)
        __atomic_store_n(&meter->voice_speaker, on ? 1 : 0, __ATOMIC_SEQ_CST);
}

int hardware_speaker_busy(void) {
    return meter ? __atomic_load_n(&meter->speaker_open, __ATOMIC_SEQ_CST) : 0;
}
#endif

static void start_audio(void) {
    meter = mmap(NULL, sizeof *meter, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (meter == MAP_FAILED) {
        meter = NULL;
        return;
    }
    meter->volume = state.volume;
    sound_since = now_ms();
#ifdef WITH_RETAIL_UI
    if (symlink("/var/run/pulse", "/run/pulse"))
        return;
#ifndef PR13_UPSTART
    unsetenv("PULSE_SERVER");
    pulse = desktop_process((char *[]){SOUND_SERVER, "--system", "-n", "-F", "/etc/pulse/fajita.pa",
        "-p", "/lib", "--daemonize=no", "--use-pid-file=no", "--high-priority=no", "--realtime=no",
        "--disallow-module-loading=yes", "--disallow-exit=yes", "--log-target=stderr", NULL});
#endif
#else
    if (mkdir("/run/pulse", 0700) || chown("/run/pulse", 1000, 1000))
        return;
    setenv("OMP_NUM_THREADS", "1", 1);
    setenv("PULSE_CONFIG", "/etc/pulse/daemon.conf", 1);
    setenv("PULSE_CLIENTCONFIG", "/etc/pulse/client.conf", 1);
    setenv("PULSE_DLPATH", "/xl/lib", 1);
    unsetenv("PULSE_SERVER");
    pulse = desktop_process((char *[]){"/bin/pulseaudio", "-n", "-F", "/etc/pulse/fajita.pa",
        "-p", "/xl/lib", "--daemonize=no", "--exit-idle-time=-1", "--disable-shm=yes",
        "--use-pid-file=no", "--high-priority=no", "--realtime=no", "--disallow-module-loading=yes",
        "--disallow-exit=yes", "--log-target=stderr", NULL});
#endif
    setenv("PULSE_SERVER", "unix:/run/pulse/native", 1);
}

static void stop_tone(void) {
    if (player > 0) {
        kill(player, SIGKILL);
        waitpid(player, NULL, 0);
        player = 0;
    }
    state.track = 0;
    if (meter)
        meter->playing = 0;
}

#ifndef WITH_RETAIL_UI
static void play_tone(unsigned track) {
    if (track > 5 || !state.volume)
        return;
    stop_tone();
    if (state.pulse || (track && state.direct)) {
        char index[] = {'0' + track, 0};
        player = track ? desktop_process((char *[]){"/bin/music", index, NULL})
                       : desktop_process((char *[]){"/bin/alert", NULL});
        if (player > 0) {
            state.track = track + 1;
            meter->playing = 1;
        }
    } else if (!track) {
        int rc = play_chime(state.volume);
        state.audio = rc ? 2 : 1;
        dprintf(1, "AUDIO card=0 pcm=2 rate=48000 chime=%d\n", rc);
    }
}
#endif

#ifdef WITH_ACOUSTIC
#include "route.h"
#include "acoustic.h"
#endif

#ifdef PR13_UPSTART
/* The hardware worker and initctl see the same guest PID namespace.
 * Take credentials from the live native socket, never a PID file. */
static pid_t sound_peer(void) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "/run/pulse/native"};
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 0;
    struct ucred peer;
    socklen_t n = sizeof peer;
    int ok = !connect(fd, (struct sockaddr *)&addr, sizeof addr) &&
             !getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &n) &&
             n == sizeof peer && peer.uid == 1002 && peer.gid == 1002 && peer.pid > 1;
    close(fd);
    return ok ? peer.pid : 0;
}
#endif

#ifdef PR13_OVERLAY
/* Opened exclusively by the desktop worker, passed to the retail player
 * as stderr. This never runs on the PCM thread. A bad or replaced log
 * leaves the gap monitor armed through the normal interruption limit. */
struct audio_progress {
    uint64_t device, inode, size, offset;
    int movie, eos, returned, failed;
};
struct audio_update { int playing, tested, report_error; };
extern struct audio_update up_mpi_audio(struct audio_progress *, uint64_t, uint64_t, uint64_t,
                                       const unsigned char *, size_t, size_t, int);

static int movie_owned(const struct stat *st) {
    return S_ISREG(st->st_mode) && !st->st_uid && !st->st_gid &&
           st->st_nlink == 1 && (st->st_mode & 07777) == 0600;
}

static struct audio_update movie_audio(struct audio_progress *progress) {
    struct stat st = {0}, done;
    int exited = !lstat("/tmp/mpi-done", &done) && movie_owned(&done) && !done.st_size;
    unsigned char buf[8192], *data = NULL;
    size_t count = 0;
    int fd = progress->failed ? -1 : open("/tmp/mpi.log", O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0) {
        if (!fstat(fd, &st) && movie_owned(&st) && st.st_size >= 0 && (uint64_t)st.st_size >= progress->offset) {
            uint64_t remaining = st.st_size - progress->offset;
            count = remaining < sizeof buf ? remaining : sizeof buf;
            if (pread(fd, buf, count, progress->offset) == (ssize_t)count)
                data = buf;
        }
        close(fd);
    }
    return up_mpi_audio(progress, st.st_dev, st.st_ino, st.st_size, data, count, sizeof buf, exited);
}
#endif

static void audio_tick(long now, int card) {
    static int frames, drains;
#ifdef APPS_CHECK
    static int reported;
#ifdef PR13_UPSTART
    static int silent;
    if (meter && meter->silent_frames >= silent + 48000) {
        silent = meter->silent_frames;
        dprintf(1, "AUDIO silence=%d\n", silent);
    }
#endif
    if (meter && meter->muted_frames >= reported + 48000 && reported < 480000) {
        reported = meter->muted_frames;
        dprintf(1, "AUDIO muted=%d\n", reported);
    }
#endif
    if (meter)
        meter->volume = state.volume;
    int pulse_status = 0;
#ifdef PR13_UPSTART
    if (meter && !pulse && !access("/run/pulse/native", F_OK))
        pulse = sound_peer();
#else
    if (pulse > 0 && waitpid(pulse, &pulse_status, WNOHANG) == pulse) {
        pulse = -1;
        state.pulse = 0;
        char log[4096] = {0};
        int fd = open("/run/pulse-start", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd >= 0) {
            if (read(fd, log, sizeof log - 1) < 0)
                log[0] = 0;
            close(fd);
        }
        dprintf(1, "AUDIO server=0 rc=%d pipe=%d native=%d loader=%d denied=%d config=%d\n",
                WIFEXITED(pulse_status) ? WEXITSTATUS(pulse_status) : 128 + WTERMSIG(pulse_status),
                !!strstr(log, "module-pipe"), !!strstr(log, "module-native"),
                !!strstr(log, "Error loading"), !!strstr(log, "denied"),
                !!strstr(log, "configuration"));
        const char *causes[] = {"Invalid", "failed to open", "not found", "No such file", "unable",
            "refusing", "daemon.conf", "client.conf", "assertion", "error", "module", "directory",
            "No data", "not supported", "runtime", "unknown", "symbol", "dlsym", "failed to load",
            "shared memory", "No space", "too many", "machine-id", "cannot", "not permitted",
            "access", "user", "failed to create", "fajita.pa", "syntax", "argument"};
        unsigned bits = 0;
        for (unsigned i = 0; i < sizeof causes / sizeof causes[0]; ++i)
            if (strcasestr(log, causes[i]))
                bits |= 1u << i;
        dprintf(1, "AUDIO errors=%08x bus=%d policy=%d cookie=%d lock=%d\n", bits,
                !!strstr(log, "org.PulseAudio1"), !!strstr(log, "AccessDenied"),
                !!strcasestr(log, "cookie"), !!strstr(log, "autospawn"));
    }
#endif
    if (pulse > 0 && !sink && !access("/run/pulse/native", F_OK)) {
#ifdef WITH_RETAIL_UI
        sink = start_sink();
#ifdef PR13_UPSTART
    }
    /* Wait for the first real monitor block, including silence. Neither
     * the startup player nor radio power is needed to clock this sink. */
    if (card && sink > 0 && monitor > 0 && meter->received && !state.pulse) {
#endif
        dprintf(1, "AUDIO pr13=%d monitor=%d worker=%d\n", pulse, monitor, sink);
#else
        sink = start_sink(0);
#endif
        state.pulse = sink > 0;
        dprintf(1, "AUDIO server=1 fifo=%d\n", state.pulse);
    }
#ifdef WITH_RETAIL_UI
    if (monitor > 0 && waitpid(monitor, &pulse_status, WNOHANG) == monitor) {
        dprintf(1, "AUDIO monitor_exit=%d\n", WIFEXITED(pulse_status) ? WEXITSTATUS(pulse_status) :
                128 + WTERMSIG(pulse_status));
        monitor = -1;
        state.pulse = 0;
    }
#else
    if (pulse < 0 && !sink && meter) {
        sink = start_sink(1);
        state.direct = sink > 0;
        dprintf(1, "AUDIO direct=%d\n", state.direct);
    }
#endif
    if (sink > 0 && !running(sink)) {
        meter->active = 0;
        sink = -1;
        state.direct = 0;
        state.pulse = 0;
        state.audio = 2;
        dprintf(1, "AUDIO fifo=0 errno=%d\n", meter->error);
    }
    if (!startup_tone && card && now - sound_since > 3000 &&
#ifdef WITH_RETAIL_UI
        state.pulse) {
#else
        (state.pulse || pulse <= 0 || now - sound_since > 6000)) {
#endif
        startup_tone = 1;
#ifdef WITH_ACOUSTIC
        acoustic_check();
#endif
        state.audio = 1;
#ifndef WITH_RETAIL_UI
        play_tone(0);
#endif
    }
#ifdef WITH_RETAIL_UI
    /* The original movie owns its audio stream. Keep the gap monitor
     * armed until the player completes, including the quiet tail. */
    if (meter && !player && !client_tested) {
#ifdef PR13_OVERLAY
        static struct audio_progress progress;
        if (meter->playing || !access("/tmp/mpi-playing", F_OK)) {
            meter->playing = 1;
            struct audio_update next = movie_audio(&progress);
            meter->playing = next.playing;
            client_tested = next.tested;
            if (next.report_error)
                dprintf(1, "AUDIO movie_error=1\n");
        }
#else
        meter->playing = !access("/tmp/mpi-playing", F_OK);
        if (!access("/tmp/mpi-done", F_OK)) {
            meter->playing = 0;
            client_tested = 1;
        }
#endif
    }
#endif
    int status;
    if (player > 0 && waitpid(player, &status, WNOHANG) == player) {
        int rc = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        if (state.track == 1 && !client_tested) {
            dprintf(1, "AUDIO arm32=%d\n", rc);
            client_tested = 1;
        } else if (state.track > 1)
            dprintf(1, "AUDIO mp3=%d\n", rc);
        player = 0;
        state.track = 0;
        meter->playing = 0;
        state.audio = rc ? 2 : 1;
    }
    if (meter && meter->drained > drains && meter->frames > frames) {
        drains = meter->drained;
        frames = meter->frames;
        if (drains <= 12 || drains % 20 == 0) {
            dprintf(1, "AUDIO pcm=2 rate=48000 frames=%d drained=%d\n", frames, drains);
            dprintf(1, "AUDIO gaps=%d interrupted=%d\n", meter->starved, meter->interrupted);
        }
    }
}
