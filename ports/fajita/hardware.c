/* 6T hardware service in the RAM session. Executed only after pack receipt.
 * Only fixed-format subsystem counters go to PID 1. Child stdout/stderr,
 * network identities and credentials stay off the USB status interface. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/klog.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "sysread.h"
#include "key_device.h"
#include "volume.h"
#include "speaker.h"
#include "controls.h"

static struct controls state = {.version = CONTROL_VERSION, .volume = 1, .brightness = 4};

static long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int modules(const char *group) {
    char path[128];
    snprintf(path, sizeof path, "/etc/modules.%s", group);
    FILE *f = fopen(path, "re");
    if (!f)
        return 0;
    int count = 0, error = 0;
    while (fgets(path, sizeof path, f)) {
        path[strcspn(path, "\n")] = 0;
        if (strncmp(path, "/modules/", 9) || strstr(path, ".."))
            break;
        int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd < 0 || syscall(SYS_finit_module, fd, "", 0)) {
            error = errno;
            if (fd >= 0)
                close(fd);
            break;
        }
        close(fd);
        ++count;
    }
    int ok = count && feof(f) && !error;
    fclose(f);
    dprintf(1, "DRIVER group=%s count=%d errno=%d\n", group, count, error);
    return ok;
}

static pid_t service(char *const args[]) {
    pid_t pid = fork();
    if (!pid) {
        if (dup2(2, 1) < 0)
            _exit(126);
#ifdef WITH_WEB
        if (!strcmp(args[0], "udhcpc"))
            execv("/bin/netbox", args);
        else
#endif
            execv(args[0], args);
        _exit(127);
    }
    return pid;
}

static int running(pid_t pid) {
    return pid > 0 && !waitpid(pid, NULL, WNOHANG);
}

static int remote(const char *name, const char *state, int start) {
    char path[160], buf[256];
    for (int i = 0; i < 8; ++i) {
        snprintf(path, sizeof path, "/sys/class/remoteproc/remoteproc%d/firmware", i);
        if (get(path, buf, sizeof buf) || strcmp(buf, name))
            continue;
        snprintf(path, sizeof path, "/sys/class/remoteproc/remoteproc%d/state", i);
        if (get(path, buf, sizeof buf) || strcmp(buf, state))
            return 0;
        if (!start)
            return 1;
        int fd = open(path, O_WRONLY | O_CLOEXEC);
        if (fd < 0)
            return 0;
        int ok = write(fd, "start", 5) == 5;
        int error = ok ? 0 : errno;
        close(fd);
        dprintf(1, "MODEM start_errno=%d\n", error);
        return ok;
    }
    return 0;
}
#define FW "qcom/sdm845/oneplus6/"

#ifdef WITH_WEB
#include "dhcp.h"

static void stop_client(pid_t pid) {
    if (pid > 1 && running(pid)) {
        kill(pid, SIGTERM);
        for (int i = 0; i < 20 && running(pid); i++)
            usleep(10000);
        if (running(pid)) {
            kill(pid, SIGKILL);
            waitpid(pid, NULL, 0);
        }
    }
}
#endif
#ifdef WITH_USB_NET
#include "usb_network.h"
#endif

#ifdef WITH_WIFI
#include "calibration.h"
#include "wifi.h"
#include "radio.h"
static struct radio radio_state;
static pid_t rmt = -1;
#endif
#ifdef WITH_STORAGE_SURVEY
#include "survey.h"
#endif
#include "sound.h"
#include "controls_server.h"

#ifdef WITH_WIFI
/* Keep modem loading separate from the first playback and UI startup.
 * Never attempt to recover a failing modem by cycling it or a partition. */
static int advance_radio(long now, pid_t pd, pid_t tftp) {
    if (!radio_busy(&radio_state))
        return 1;
    int quiet = startup_tone && now - sound_since >= 8000 && !state.track && meter &&
                meter->drained && !meter->active && !meter->error;
    enum radio_stage before = radio_state.stage;
    enum radio_stage stage = radio_next(&radio_state, now, quiet,
                                       !access("/sys/class/net/wlan0", F_OK));
    if (stage == before)
        return 1;
    if (stage == RADIO_STOPPED || !running(pd) || !running(tftp) ||
        !remote(FW "adsp.mbn", "running", 0))
        return 0;
    if (stage == LOAD_MODEM) {
        int nv = calibration();
        int modem = nv && modules("modem");
        dprintf(1, "MODEM calibration_ram=%d driver=%d\n", nv, modem);
        return modem;
    }
    if (stage == START_MODEM) {
        if (!remote(FW "mba.mbn", "offline", 0) || access("/dev/qcom_rmtfs_mem1", F_OK))
            return 0;
        rmt = service((char *[]){"/bin/rmtfs", NULL});
        usleep(400000);
        if (!running(rmt) || !remote(FW "mba.mbn", "offline", 1))
            return 0;
        dprintf(1, "MODEM started=1\n");
        radio_state.earliest = now_ms() + 4000;
    } else if (stage == LOAD_WLAN) {
        if (!running(rmt) || (!remote(FW "mba.mbn", "running", 0) &&
                              !remote(FW "modem.mbn", "running", 0)))
            return 0;
        dprintf(1, "MODEM ready=1\n");
        if (!modules("wifi"))
            return 0;
    } else if (stage == RADIO_RUNNING) {
        if (!running(rmt) || (!remote(FW "mba.mbn", "running", 0) &&
                              !remote(FW "modem.mbn", "running", 0)))
            return 0;
        dprintf(1, "MODEM running=1 rmtfs=1 interface=1\n");
        state.link = SEARCHING;
    }
    return 1;
}
#endif

/* A root-owned RAM record, containing only volume and overlay timing.
 * Publish on changes so the display path never waits on the audio worker. */
static void volume_tick(int fd, long now) {
    static struct volume_keys keys;
    static int level = -1, playing = -1;
    static long until;
    static unsigned steps;
    int active = now < sound_focus_until || !!state.track || (meter && meter->active);
    struct input_event events[32];
    ssize_t bytes = fd < 0 ? -1 : read(fd, events, sizeof events);
    if (bytes > 0 && !(bytes % sizeof events[0])) {
        for (size_t i = 0; i < (size_t)bytes / sizeof events[0]; i++) {
            struct input_event e = events[i];
            int change = key_step(&keys, e.type, e.code, e.value, now, state.audio == 1, active);
            if (change) {
                state.volume = bounded_volume(state.volume, change);
                if (!state.volume && state.track)
                    stop_tone();
                ++steps;
                if (steps <= 10 || (steps % 50 == 0 && steps <= 1000))
                    dprintf(1, "CONTROLS volume_steps=%u\n", steps);
            }
        }
    }
    if (level == state.volume && playing == active && until == keys.until)
        return;
    int out = open(VOLUME_STATUS ".new", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (out < 0)
        return;
    char value[48];
    int n = snprintf(value, sizeof value, "%u %d %ld", (unsigned)state.volume, active, keys.until);
    int ok = write(out, value, n) == n;
    if (!close(out) && ok && !rename(VOLUME_STATUS ".new", VOLUME_STATUS)) {
        level = state.volume;
        playing = active;
        until = keys.until;
    }
}

/* Count known events instead of forwarding dmesg. */
static void driver_status(void) {
    static char log[524288];
    int n = klogctl(3, log, sizeof log - 1);
    if (n < 1)
        return;
    log[n] = 0;
    int adsp = 0, slim = 0, tfa = 0, ath = 0, modem = 0, crashes = 0, fails = 0;
    int reset = 0, auth = 0, timeout = 0, crash = 0, board = 0, qmi = 0;
    char *save;
    for (char *p = strtok_r(log, "\n", &save); p; p = strtok_r(NULL, "\n", &save)) {
        adsp += strcasestr(p, "adsp") != NULL;
        slim += strcasestr(p, "slim") != NULL;
        tfa += strcasestr(p, "tfa98") != NULL;
        ath += strstr(p, "ath10k") != NULL;
        modem += strstr(p, "4080000.remoteproc") != NULL;
        crashes += strstr(p, "crash detected") != NULL;
        fails += strstr(p, "failed to load") != NULL;
        reset += strstr(p, "failed to acquire pdc reset") != NULL;
        auth += strstr(p, "authentication failed") != NULL;
        timeout += strstr(p, "4080000.remoteproc") && strstr(p, "timed out");
        crash += strstr(p, "remoteproc") && strstr(p, "fatal error");
        board += strstr(p, "ath10k") && strstr(p, "board");
        qmi += strstr(p, "ath10k") && strstr(p, "qmi");
    }
    dprintf(1, "DRIVER reset=%d auth=%d timeouts=%d fatal=%d board=%d qmi=%d\n",
            reset, auth, timeout, crash, board, qmi);
    dprintf(1, "DRIVER events adsp=%d slim=%d tfa=%d ath=%d mss=%d crashes=%d load_errors=%d\n",
            adsp, slim, tfa, ath, modem, crashes, fails);
}

int main(int argc, char **argv) {
    if (getuid() != 0 || access("/run/loaded", R_OK))
        return 1;
    umask(0077);
#ifdef WITH_WEB
    if (argc == 2)
        return client_event(argv[1]);
#else
    (void)argv;
#endif
    if (argc != 1)
        return 1;
#ifdef WITH_STORAGE_SURVEY
    if (!storage_survey())
        return 3;
#endif
    if (!modules("common"))
        return 2;
#ifdef WITH_WIFI
    state.link = RADIO_OFF;
    dprintf(1, "MODEM deferred=1\n");
#endif
#ifdef WITH_USB_NET
    init_usb_network();
#endif
    int audio = modules("audio");
    pid_t pd = service((char *[]){"/bin/pd-mapper", NULL});
    pid_t tftp = service((char *[]){"/bin/tqftpserv", NULL});
    usleep(400000);
    dprintf(1, "DSP pd=%d tftp=%d\n", running(pd), running(tftp));
    if (audio)
        start_audio();
    int keys = audio ? key_device("Volume keys") : -1;
    dprintf(1, "CONTROLS volume_keys=%d\n", keys >= 0);
    int listener = start_controls();
    dprintf(1, "CONTROLS ready=%d\n", listener >= 0);
    long begin = now_ms(), next = begin;
    while (1) {
        long now = now_ms();
        int card = !access("/dev/snd/pcmC0D2p", F_OK);
        if (audio) {
            volume_tick(keys, now);
            audio_tick(now, card);
        }
#ifdef WITH_WIFI
        if (!advance_radio(now, pd, tftp)) {
            dprintf(1, "MODEM failed=%d\n", radio_state.stage);
            state.link = RADIO_ERROR;
            radio_state.stage = RADIO_STOPPED;
        }
        if (radio_state.stage == RADIO_RUNNING)
            wifi_tick(now);
        publish_link();
#endif
#ifdef WITH_USB_NET
        usb_network_tick(now);
#endif
        if (now >= next) {
            dprintf(1, "DSP running=%d card=%d control=%d pd=%d tftp=%d\n",
                    remote(FW "adsp.mbn", "running", 0), card, !access("/dev/snd/controlC0", F_OK),
                    running(pd), running(tftp));
#ifdef WITH_WIFI
            if (radio_state.stage == RADIO_RUNNING)
                dprintf(1, "MODEM running=%d rmtfs=%d interface=%d\n",
                        remote(FW "mba.mbn", "running", 0) || remote(FW "modem.mbn", "running", 0),
                        running(rmt), !access("/sys/class/net/wlan0", F_OK));
#endif
            driver_status();
            next = now + (now - begin < 15000 ? 5000 : 60000);
        }
        poll_controls(listener);
    }
}
