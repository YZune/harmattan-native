/* Run the PID 1 gate against synthetic power, USB and kernel observations.
 * No real device nodes or root filesystem access. */
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#if !defined(WITH_WLAN_DRIVER) && !defined(WITH_WIFI_SCAN) && !defined(WITH_WIFI_JOIN) && \
    !defined(WCN739_MODEM) && !defined(WCN739_BASEBAND) && !defined(WCN739_ACTIVATION) && !defined(WCN739_ONLINE) && \
    !defined(WCN739_SERVICES) && !defined(WCN739_DRIVER) && !defined(WCN739_DAILY)
#define WITH_MODEM_POWER 1
#define WITH_HOST_POWER 1
#endif
#define WITH_USB 1
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include "../battery.h"
#include "../controls.h"

static int grant, revoked, lost, failed, connected = 1, unsafe;
#ifdef WCN739_RESIDENT
static int wlan_request[2] = {22, 23}, contact, local, request, pending = -1;
static pid_t hardware_service;
static int marker_fd = -1;
#ifdef WCN739_DAILY
static int cellular, bluetooth, wlan;
static int first = 0x44;
#define SWITCH_ON first
#define SWITCH_OFF (first & 0xf0)
#else
#define SWITCH_ON 1
#define SWITCH_OFF 0
#endif
static long current = 9000;
#ifndef WCN739_DAILY
static int guest_access(const char *name, int mode) {
    assert(mode == F_OK && !strcmp(name, "/run/wcn-connected"));
    return -1;
}
#define access guest_access
#endif
#endif
#ifdef INSTALLED_DESKTOP
static int resident_supply_ok(void) { return connected; }
#else
static int port = 7;
static char controller[] = "mock";
#endif
static char report[4096];
static int samples, index_now;
static const char *messages[] = {
    "6,11,5500000,-;booting 4080000.remoteproc PRIVATE\n",
    "11,22,6600000,-;Kernel panic from userspace\n",
    "6,33,7700000,-;other\n EXTRA=kernel panic\n", NULL
};
static void say(const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    size_t start = strlen(report);
    int n = vsnprintf(report+start, sizeof report-start, fmt, args);
    va_end(args);
    assert(n >= 0 && (size_t)n < sizeof report-start);
}
#ifdef WCN739_RESIDENT
static long ms(void) { return current; }
/* The separate modem harness owns a real lock in the private test directory.
 * Advance it explicitly so cancellation and event delivery can be reordered. */
static void hardware_poll(long now, int quiet, char expected) {
    assert(hardware_service > 1);
    printf("%ld %d %d\n", now, quiet, grant && !revoked);
    assert(!fflush(stdout));
    assert(getchar() == expected);
}
#else
static long ms(void) { return 9000; }
#endif
static int guest_open(const char *name, int mode, ...) {
    if (!strcmp(name, "/dev/kmsg")) {
        assert(mode == (O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
        return 12;
    }
#ifdef WCN739_RESIDENT
#ifdef WCN739_DAILY
    if (!strcmp(name, "/run/cellular-request") || !strcmp(name, "/run/bluetooth-request") ||
        !strcmp(name, "/run/wlan-request")) {
        assert(mode == (O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW));
        int *item = !strcmp(name, "/run/cellular-request") ? &cellular :
                    !strcmp(name, "/run/bluetooth-request") ? &bluetooth : &wlan;
        assert(!*item);
        *item = 1;
        return 13;
    }
#endif
    if (!strcmp(name, "/run/ui-alive"))
        return 14;
    if (!strcmp(name, "/run/wcn-request")) {
        if (mode & O_CREAT) {
            assert(!request && mode == (O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW));
            request = 1;
        }
        assert(marker_fd == -1);
        return marker_fd = open("wcn-request", mode, 0600);
    }
    if (!strcmp(name, "/run/wcn-local")) {
        assert(mode == (O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW));
        assert(!local);
        local = 1;
        return 13;
    }
#endif
    assert(!strcmp(name, "/run/host-power-once"));
    assert(mode == (O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW));
    assert(grant++ == 0);
    return 13;
}
static int guest_close(int fd) {
#ifdef WCN739_RESIDENT
    if (fd == marker_fd) {
        marker_fd = -1;
        return close(fd);
    }
#endif
    assert(fd == 13 || fd == 14);
    return 0;
}
static int guest_unlink(const char *name) {
#ifdef WCN739_RESIDENT
    if (strcmp(name, "/run/host-power-once")) {
        int *item = !strcmp(name, "/run/wcn-contact") ? &contact :
                    !strcmp(name, "/run/wcn-local") ? &local : &request;
        if (!*item) {
            errno = ENOENT;
            return -1;
        }
        if (item == &request)
            assert(!strcmp(name, "/run/wcn-request") && !unlink("wcn-request"));
        *item = 0;
        return 0;
    }
#endif
    assert(grant == 1 && !strcmp(name, "/run/host-power-once") && !revoked);
    ++revoked;
    return 0;
}
static off_t seek_tail(int fd, off_t offset, int whence) {
    assert(fd == 12 && !offset && whence == SEEK_END);
    return 0;
}
static ssize_t read_log(int fd, void *dest, size_t n) {
#ifdef WCN739_RESIDENT
    if (fd == 14) {
        assert(n == sizeof current);
        memcpy(dest, &current, n);
        return n;
    }
    if (fd == wlan_request[0]) {
        if (pending < 0) {
            errno = EAGAIN;
            return -1;
        }
        assert(n == 1);
        *(unsigned char *)dest = pending;
        pending = -1;
        return 1;
    }
#endif
    assert(fd == 12);
    if (!messages[index_now]) {
        errno = lost ? EPIPE : EAGAIN;
        return -1;
    }
    const char *next = messages[index_now++];
    assert(strlen(next) < n);
    memcpy(dest, next, strlen(next));
    return strlen(next);
}
#ifndef INSTALLED_DESKTOP
static int get(const char *path, char *dst, size_t n) {
    assert(!strcmp(path, "/sys/class/udc/mock/state"));
    snprintf(dst, n, "%s", connected ? "configured" : "not attached");
    return 0;
}
#endif
static int gauge(struct reading *r, int verbose) {
    assert(verbose);
    ++samples;
    *r = (struct reading){40, 3810000, 12000, unsafe ? 430 : 301, 1};
    return 1;
}
#define open guest_open
#define lseek seek_tail
#define read read_log
#define close guest_close
#define unlink guest_unlink
#include "../host_power.h"

int main(int argc, char **argv) {
#ifdef WCN739_DAILY
    assert(argc == 3);
    first = !strcmp(argv[2], "cellular") ? 0x22 : !strcmp(argv[2], "bluetooth") ? 0x88 : 0x44;
#else
    assert(argc == 2);
#endif
    int normal = !strcmp(argv[1], "normal");
    assert(!strcmp(radio_event("kernel panic - not syncing"), "kernel"));
    assert(!strcmp(radio_event("qcom mss: fatal error received"), "remote"));
    assert(!strcmp(radio_event("arm-smmu Unhandled context fault"), "memory"));
    assert(!strcmp(radio_event("GPU hang"), "gpu"));
    assert(!strcmp(radio_event("firmware crashed"), "remote"));
    assert(!strcmp(radio_event("ath10k failed to load wlanmdsp.mbn"), "firmware"));
    assert(!strcmp(radio_event("ath10k wlanmdsp.mbn"), "wlan"));
#if defined(WITH_WLFW_CHECK) || defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
    assert(!strcmp(radio_event("loading wlanmdsp.mbn"), "wlfw"));
#else
    assert(!strcmp(radio_event("loading wlanmdsp.mbn"), "wlan"));
#endif
    assert(!radio_event("unknown PRIVATE"));
    lost = !strcmp(argv[1], "lost");
    unsafe = !strcmp(argv[1], "hot");
    connected = strcmp(argv[1], "offline") != 0;
    failed = !strcmp(argv[1], "crash");
    monitor_host_power();
    assert(!grant && !strstr(report, "PRIVATE") && !strstr(report, "event=kernel"));
    assert(strstr(report, "RADIO_LOG event=mss ms=9000\n"));
    say("PACK result=0\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\nEXIT music-check=0\n"
        "DSP running=1 card=1 control=1 pd=1 tftp=1\nGPU device=630 backend=turnip compare=exact\n"
        "AUDIO pcm=2 rate=48000 frames=8000 drained=1\n");
#if defined(WCN739_MODEM) || defined(WCN739_WLAN)
    say("PANEL controls=ready\nOWNER Compositor pid=12 uid=1000 gid=1000\nWM observer=1 composite=0.4\n"
        "WCN739 settings=1\nGLES swaps=10 draws=23 uploads=22 programs=6 errors=0\n"
        "OWNER Swipe pid=12 uid=1000 gid=1000\nDRIVER reset=0 auth=0 timeouts=0 fatal=0 board=0 qmi=0\n");
    if (!strcmp(argv[1], "driver"))
        say("DRIVER events adsp=18 slim=7 tfa=7 ath=0 mss=0 crashes=0 load_errors=1\n");
#endif
    if (failed)
        say("RADIO_LOG event=remote ms=9700\n");
#ifdef WCN739_RESIDENT
    const char *child = getenv("MODEM_PID");
    assert(child);
    hardware_service = atoi(child);
    pending = SWITCH_ON;
    monitor_host_power();
    assert(!grant && !request);  /* MCE alone cannot start any device. */
    contact = 1;
    monitor_host_power();
    assert(!grant && !request);
    if (!strcmp(argv[1], "expired"))
        current += 15000;
    pending = SWITCH_ON;
    monitor_host_power();
    if (!strcmp(argv[1], "expired") || !strcmp(argv[1], "preview") || lost) {
        say("MODEM awaiting=settings\n");
        monitor_host_power();
        assert(!grant && !request);
        return 0;
    }
    assert(!grant && request);
    int retry = !strcmp(argv[1], "retry") || !strcmp(argv[1], "delayed");
    if (retry || !strcmp(argv[1], "cancel")) {
        hardware_poll(30000, 1, 'A');
        if (!strcmp(argv[1], "retry"))
            say("MODEM awaiting=settings\n");
        contact = 1;
        pending = SWITCH_OFF;
        monitor_host_power();
        assert(!request && !grant && !host_stop_deadline(1, strlen(report)));
    }
    if (retry) {
#ifdef WCN739_DAILY
        pending = SWITCH_ON;
        monitor_host_power();
        assert(!request && !grant && !local); /* no reuse of the cancellation touch */
#endif
        contact = 1;
        pending = SWITCH_ON;
        monitor_host_power();
        assert(request && !grant && !samples);
        if (!strcmp(argv[1], "delayed"))
            say("MODEM awaiting=settings\n");
        current += 6000; /* The first wait has expired. */
        hardware_poll(36000, 0, 'I');
        hardware_poll(36100, 0, 'I');
        monitor_host_power();
        assert(!grant && !samples && !host_stop_deadline(1, strlen(report)));
        normal = 1;
    }
#ifdef WCN739_DAILY
    assert(!wlan && !cellular && !bluetooth);
    if (!strcmp(argv[1], "peer")) {
        contact = 1;
        pending = first == 0x22 ? 0x88 : 0x22;
        monitor_host_power();
        assert(!local && request && !cellular && !bluetooth);
        contact = 1;
        pending = SWITCH_OFF;
        monitor_host_power();
        assert(!local && request && !cellular && !bluetooth);
        first = first == 0x22 ? 0x88 : 0x22;
        normal = 1;
    }
    int cancel_after_grant = !strcmp(argv[1], "inflight") || !strcmp(argv[1], "master-off") ||
                             !strcmp(argv[1], "ready-off") || !strcmp(argv[1], "cancel-fault");
    if (cancel_after_grant || !strcmp(argv[1], "handover"))
        normal = 1;
#endif
    if (!strcmp(argv[1], "cancel")) {
        hardware_poll(36000, 1, 'I');
        say("MODEM awaiting=settings\n");
        monitor_host_power();
        assert(!grant && !request && !host_stop_deadline(1, strlen(report)));
        return 0;
    }
    hardware_poll(37000, 1, 'A');
    if (retry) {
        /* Even a live lock must come from the supervised hardware child. */
        pid_t owner = hardware_service;
        hardware_service = getpid();
        monitor_host_power();
        assert(!grant && !samples && !host_stop_deadline(1, strlen(report)));
        hardware_service = owner;
    } else if (!normal) {
        say("MODEM awaiting=settings\n");
    }
#elif defined(WCN739_LOCAL)
    if (!strcmp(argv[1], "wlan"))
        say("RADIO_LOG event=wlan ms=9700\n");
    say("MODEM confirm=volume-keys\nCONTACT count=1 ready=1\n");
    monitor_host_power();
    assert(!grant);
    if (!strcmp(argv[1], "contact"))
        return 0;
    say("MODEM confirmed=volume-keys\n");
#elif defined(WITH_WLAN_TRIAL) && !defined(WCN739_DIRECT)
    assert(!strcmp(radio_event("ath10k qmi failed"), "ath_error"));
    assert(!strcmp(radio_event("ath10k msa event"), "ath_msa"));
    assert(!strcmp(radio_event("ath10k board id"), "ath_board"));
    assert(!strcmp(radio_event("ath10k qmi version"), "ath_qmi"));
    if (!strcmp(argv[1], "wlan"))
        say("RADIO_LOG event=ath_error ms=9700\n");
    if (strcmp(argv[1], "contact"))
        say("CONTACT count=1 ready=1\n");
    monitor_host_power();
    assert(!grant);
    say("WLAN armed=button\n");
    monitor_host_power();
    assert(grant == normal);
    if (!strcmp(argv[1], "contact"))
        return 0;
    assert((strstr(report, "WLAN permit=1\n") != NULL) == normal);
    say("RADIO_LOG event=wlan ms=10000\n");
#else
    if (!strcmp(argv[1], "wlan"))
        say("RADIO_LOG event=wlan ms=9700\n");
    if (!strcmp(argv[1], "contact"))
        say("CONTACT count=1 ready=1\n");
    monitor_host_power();
    assert(!grant);
    say("MODEM awaiting=host\n");
#if defined(WCN739_WEB) || defined(WCN739_INTERACTIVE)
    monitor_host_power();
    assert(!grant);
    say("REFRESH phase=first updates=184 content=1\n");
    monitor_host_power();
    assert(!grant);
    say("REFRESH phase=settled updates=192 content=1\n");
#endif
#endif
    monitor_host_power();
    assert(grant == normal);
    connected = 1;
    lost = unsafe = 0;
    monitor_host_power();
    assert(grant == normal && samples <= 1);
#ifdef WCN739_DAILY
    assert(!wlan && !cellular && !bluetooth);
#endif
#ifndef WITH_WLAN_TRIAL
    assert((strstr(report, "MODEM host_check=1\n") != NULL) == normal);
#endif
    assert(host_connected() && host_fault() != normal);
    if (normal) {
#ifdef WCN739_RESIDENT
        hardware_poll(37100, 1, 'S');
#endif
#ifdef WCN739_DAILY
        assert(!wlan && !cellular && !bluetooth);
        size_t before_ready = strlen(report);
        if (cancel_after_grant) {
            if (!strcmp(argv[1], "ready-off"))
                say("MODEM ready=1 ipa=1 link_down=1 wlfw=1\n");
            contact = 1;
            pending = !strcmp(argv[1], "master-off") ? 0x10 : SWITCH_OFF;
            monitor_host_power();
            assert(!host_stop_deadline(1, strlen(report)));
            assert(!local && request && host_granted && !revoked && !wlan && !cellular && !bluetooth);
            if (!strcmp(argv[1], "cancel-fault")) {
                say("MODEM failed=6 services=63 ipa_link=0 reason=ipa\n");
                monitor_host_power();
                assert(host_stop_deadline(1, strlen(report)) == current + 2600);
                revoke_host_power();
                assert(revoked && !host_granted && !wlan && !cellular && !bluetooth);
                return 0;
            }
        }
        if (!strcmp(argv[1], "handover")) {
            int other = first == 0x88 ? 0x44 : 0x88;
            contact = 1;
            pending = other;
            monitor_host_power();
            contact = 1;
            pending = SWITCH_OFF;
            monitor_host_power();
            assert(!local && request && host_granted && !revoked && !wlan && !cellular && !bluetooth);
            first = other;
        }
        if (strcmp(argv[1], "ready-off"))
            say("MODEM ready=1 ipa=1 link_down=1 wlfw=1\n");
        monitor_host_power();
        if (cancel_after_grant) {
            assert(!host_stop_deadline(1, strlen(report)));
            assert(daily_driver_ready && !wlan && !cellular && !bluetooth);
            current += 3000; /* beyond PID 1's early return deadline */
            pending = SWITCH_ON;
            monitor_host_power();
            assert(!host_stop_deadline(1, strlen(report)));
            assert(!wlan && !cellular && !bluetooth && !revoked);
            contact = 1;
            pending = SWITCH_ON;
            monitor_host_power();
            assert(!host_stop_deadline(1, strlen(report)) && grant == 1);
        }
        assert(wlan == (first == 0x44) && cellular == (first == 0x22) && bluetooth == (first == 0x88));
        /* A later contact need not find the handshake in the rotating log. */
        report[before_ready] = 0;
        current += 1800000;
        int next = first == 0x88 ? 0x22 : 0x88;
        pending = next;
        monitor_host_power();
        assert(wlan + cellular + bluetooth == 1); /* no reuse of the first contact */
        contact = 1;
        pending = next;
        monitor_host_power();
        assert(!local && wlan + cellular + bluetooth == 2);
        contact = 1;
        pending = next;
        monitor_host_power();
        assert(!local && wlan + cellular + bluetooth == 2); /* no duplicate marker */
        contact = 1;
        pending = wlan ? 0x22 : 0x44;
        monitor_host_power();
        assert(!local && wlan && cellular && bluetooth && grant == 1 && !revoked);
#endif
#ifdef WCN739_DRIVER
        say("WLAN inserting=7\nRADIO_LOG event=ath_qmi ms=10000\n");
        assert(!host_fault());
#ifdef WCN739_DIRECT
        size_t start = strlen(report);
        say("CONTACT count=1 ready=1\n");
        assert(host_fault());
#ifdef WCN739_INTERACTIVE
        say("WCN_DESK touch=1\n");
        assert(host_fault());
        report[start] = 0;
        say("WCN_STA connected=1\nWCN_STA target=1 band=5\nWCN_LINK state=lease ms=110000\n");
        say("WCN_DESK touch=1\nCONTACT count=1 ready=1\nCONTACT count=2 ready=1\n");
        assert(!host_fault());
#else
        report[start] = 0;
#endif
#endif
        say("EXIT wlancond=0\n");
        assert(host_fault());
#elif defined(WITH_WIFI_JOIN)
        say("WIFI association=completed\nWIFI lease=ipv4\nWIFI monitor carrier=1 ipv4=1 ms=0\n");
        assert(!host_fault());
        say("WIFI failed=8\n");
        assert(host_fault());
#elif defined(WITH_WIFI_SCAN)
        say("WIFI scan=opening\nWIFI scan=passive api=nl80211\n");
        assert(!host_fault());
        say("WIFI failed=1\n");
        assert(host_fault());
#endif
        connected = 0;
        assert(!host_connected());
        say("MODEM failed=6 services=63 ipa_link=0 reason=ipa\n");
        assert(host_fault());
    }
    revoke_host_power();
    revoke_host_power();
    monitor_host_power();
    assert(grant == normal && revoked == normal && !host_granted);
}
