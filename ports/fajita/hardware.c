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
#ifndef WITH_RETAIL_UI
#include "key_device.h"
#endif
#include "volume.h"
#include "speaker.h"
#include "controls.h"
#ifdef WCN739_DAILY
#include "screen.h"
#endif

static struct controls state = {.version = CONTROL_VERSION, .volume = 1,
#ifdef WITH_RETAIL_UI
                                .brightness = 3
#else
                                .brightness = 4
#endif
};

static long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

#include "module_loader.h"

static pid_t service(char *const args[]) {
    pid_t pid = fork();
    if (!pid) {
        if (dup2(2, 1) < 0)
            _exit(126);
#if defined(WITH_WEB) || defined(WITH_WIFI_JOIN)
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

static int remote_is(const char *name, const char *state) {
    char path[160], buf[256];
    for (int i = 0; i < 8; ++i) {
        snprintf(path, sizeof path, "/sys/class/remoteproc/remoteproc%d/firmware", i);
        if (get(path, buf, sizeof buf) || strcmp(buf, name))
            continue;
        snprintf(path, sizeof path, "/sys/class/remoteproc/remoteproc%d/state", i);
        if (get(path, buf, sizeof buf) || strcmp(buf, state))
            return 0;
        return 1;
    }
    return 0;
}
#define FW "qcom/sdm845/oneplus6/"
#ifdef WITH_RETAIL_UI
#include "sensor_dsp.h"
#endif

#if defined(WITH_WEB) || defined(WITH_WIFI_JOIN)
#include "dhcp.h"
#endif

#if defined(WITH_WEB) || defined(WITH_RADIO_TEST)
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

#if defined(WITH_WIFI) || defined(WITH_RADIO_TEST)
#include "calibration.h"
#endif
#ifdef WCN739_PREFLIGHT
#define WITH_MODEM_PREFLIGHT 1
#endif
#if defined(WITH_WIFI) || defined(WITH_MODEM_PREFLIGHT) || defined(WITH_RADIO_TEST)
#include <net/if.h>
#include <sys/sysmacros.h>
#include "qrtr_watch.h"
#endif
#ifdef WITH_STORAGE_SURVEY
#include "survey.h"
#endif
#ifdef WITH_BOOT_AUDIT
#include "boot_audit.h"
#endif
#include "sound.h"
#if defined(WITH_WIFI) || defined(WITH_MODEM_PREFLIGHT) || defined(WITH_RADIO_TEST)
#include "modem.h"
#endif
#ifdef WITH_WIFI_SCAN
#include "wifi_scan.h"
#endif
#if defined(WITH_WIFI) || defined(WITH_WIFI_JOIN)
#include "wifi.h"
#endif
#include "controls_server.h"

/* A root-owned RAM record of volume and media activity.
 * Publish on changes so the display path never waits on the audio worker. */
static void volume_tick(int fd, long now) {
    static int level = -1, playing = -1;
    int active = now < sound_focus_until || !!state.track || (meter && meter->active);
#ifdef WITH_RETAIL_UI
    /* qmkeyd2 owns both volume buttons. Only publish the audio state. */
    (void)fd;
#else
    static struct volume_keys keys;
    static unsigned steps;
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
#endif
    if (level == state.volume && playing == active)
        return;
    int out = open(VOLUME_STATUS ".new", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (out < 0)
        return;
    char value[48];
    int n = snprintf(value, sizeof value, "%u %d", (unsigned)state.volume, active);
    int ok = write(out, value, n) == n;
    if (!close(out) && ok && !rename(VOLUME_STATUS ".new", VOLUME_STATUS)) {
        level = state.volume;
        playing = active;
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
#if defined(PROBE_WLANCOND) || defined(WCN739_DRIVER)
        fails += strstr(p, "loaded regulatory.db is malformed") != NULL;
#endif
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
#if defined(WITH_WEB) || defined(WITH_WIFI_JOIN)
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
#ifdef WITH_BOOT_AUDIT
    boot_audit();
#endif
    if (!modules("common"))
        return 2;
#if defined(WITH_WIFI) || defined(WITH_RADIO_TEST)
    state.link = RADIO_OFF;
    dprintf(1, "MODEM deferred=1\n");
#endif
#ifdef WITH_USB_NET
    init_usb_network();
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_RETAIL_UI)
    /* Allocate the accelerometer's input and evdev numbers together, before
     * ASoC can allocate jack devices. Start the readers only once SLPI is up. */
    int sensor_modules = modules("sensors");
#endif
    int audio = modules("audio");
#ifdef WITH_CAMERA
    if (modules("camera") && fork() == 0) {
        execl("/bin/camss", "camss", (char *)NULL);
        _exit(127);
    }
#endif
    pid_t pd = service((char *[]){"/bin/pd-mapper", NULL});
    pid_t tftp = service((char *[]){"/bin/tqftpserv", NULL});
    usleep(400000);
    dprintf(1, "DSP pd=%d tftp=%d\n", running(pd), running(tftp));
    if (audio)
        start_audio();
#ifdef WITH_RETAIL_UI
#ifdef FAJITA_LINUX_739
    if (sensor_modules)
        start_sensors();
#else
    start_sensors();
#endif
#endif
    int keys = -1;
#ifndef WITH_RETAIL_UI
    keys = audio ? key_device("Volume keys") : -1;
    dprintf(1, "CONTROLS volume_keys=%d\n", keys >= 0);
#endif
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
#if defined(WITH_WIFI) || defined(WITH_MODEM_PREFLIGHT) || defined(WITH_RADIO_TEST)
#ifdef PR13_EARLY_RADIO
        /* Start in the idle interval before the player opens PCM. */
        int quiet = !state.track && sink > 0 && meter && !meter->playing &&
                    !meter->active && !meter->error;
#else
        int quiet = startup_tone && now - sound_since >= 8000 && !state.track && sink > 0 &&
                    meter && meter->drained && !meter->active && !meter->error;
#endif
#ifdef WITH_MODEM_PREFLIGHT
        modem_preflight(now_ms(), begin, quiet, pd, tftp);
#else
#ifdef WITH_RADIO_GUARD
#ifdef WCN739_DAILY
        /* The volume handshake needs this same control socket. Let its
         * first synchronous read finish before inserting the WLAN modules. */
        if (radio_state.stage == RADIO_IDLE && !access(VOLUME_ID, F_OK))
#endif
            request_host_power(now_ms(), begin, quiet);
#endif
        if (radio_active(&radio_state)) {
            if (!advance_radio(now_ms(), quiet, pd, tftp, now >= next)) {
                driver_status();
#ifdef WITH_WIFI_SCAN
                close_scan();
#endif
#if defined(WITH_WIFI) || defined(WITH_WIFI_JOIN)
                stop_client(wpa);
                wpa = -1;
                disconnect_wifi(RADIO_ERROR);
                state.count = 0;
                memset(state.networks, 0, sizeof state.networks);
#else
                state.link = RADIO_ERROR;
#endif
            }
        }
#endif
#endif
#ifdef WITH_WIFI_SCAN
        if (radio_state.stage == RADIO_RUNNING && scan_window && state.link != RADIO_ERROR)
            passive_scan_tick(now_ms());
#elif defined(WITH_WIFI_JOIN)
        if (radio_state.stage == RADIO_RUNNING && scan_window && state.link != RADIO_ERROR)
            wifi_tick(now_ms());
#elif defined(WITH_WIFI)
        if (radio_state.stage == RADIO_RUNNING)
            wifi_tick(now);
        publish_link();
#endif
#ifdef WITH_USB_NET
        usb_network_tick(now);
#endif
        if (now >= next) {
            dprintf(1, "DSP running=%d card=%d control=%d pd=%d tftp=%d\n",
                    remote_is(FW "adsp.mbn", "running"), card, !access("/dev/snd/controlC0", F_OK),
                    running(pd), running(tftp));
            driver_status();
#ifdef WITH_RETAIL_UI
            dprintf(1, "DSP slpi=%d rpc=%d reader=%d\n", remote_is(FW "slpi.mbn", "running"),
                    sensor_alive(&sensor_rpc), sensor_alive(&sensor_reader));
#endif
            next = now + (now - begin < 15000 ? 5000 : 60000);
        }
        poll_controls(listener);
    }
}
