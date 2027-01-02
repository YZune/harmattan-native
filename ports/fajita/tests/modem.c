/* Exercise the actual service loop with fake sysfs, QRTR and children.
 * No device, network, calibration data, kernel module or subprocess. */
#define _DARWIN_C_SOURCE
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef __linux__
#include <sys/sysmacros.h>
#endif
#include <unistd.h>
#ifndef UI_SECONDS
#define UI_SECONDS 300
#endif
#include "../controls.h"
#include "../radio.h"

#define FW "qcom/sdm845/oneplus6/"
#define MSS "/sys/class/remoteproc/remoteproc3/"
enum { PD = 10, TFTP, REMOTE_FS, WATCH, RECOVERY, START, MODULE };
enum { DROP_QRTR = 1, DROP_MSS, DROP_IPA, DROP_WLFW, DROP_MEMORY, DROP_TIME, EARLY_WLAN,
       DROP_RMTFS, DROP_ADSP, DRIVER_ERROR };

static struct controls state;
static struct radio_services services;
static int qrtr_fd, lost, bad_recovery, bad_start, watches, starts, copies, ipa, wlan, loads, netdev;
static int client, lost_event, adsp_down;
#ifdef WITH_RADIO_GUARD
static int revoked, lose_at_open;
#endif
#ifdef WCN739_RESIDENT
static int cancel_on_read, marker = -1;

static void create_request(void) {
    int fd = open("wcn-request", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(fd >= 0 && !close(fd));
}
#endif
static int fail_read, reads, wlan_index, inject_at, injection, module_open;
static const char *group;
static long clock_ms;
static const char *mss, *recovery, *flags, *bad_path, *bad_value;
static char events[2048];

static int trace(int fd, const char *fmt, ...) {
    assert(fd == 1);
    va_list args;
    va_start(args, fmt);
    size_t used = strlen(events);
    int n = vsnprintf(events + used, sizeof events - used, fmt, args);
    va_end(args);
    assert(n > 0 && (size_t)n < sizeof events - used);
    return n;
}

static long now_ms(void) { return clock_ms; }
static int running(pid_t id) { return id > 0 && id != lost; }
static int remote_is(const char *fw, const char *status) {
    assert(!strcmp(fw, FW "adsp.mbn") && !strcmp(status, "running"));
    return !adsp_down;
}
static int calibration(void) { assert(!copies); return ++copies; }
/* Exercise the production module loop. Only the list file, fd and kernel
 * call are fake. Lose a prerequisite after open, before finit_module. */
static FILE *module_list(const char *path, const char *mode) {
    assert(!strcmp(mode, "re") && copies == 1 && !module_open);
    FILE *f = tmpfile();
    assert(f);
    group = !strcmp(path, "/etc/modules.modem") ? "modem" :
            !strcmp(path, "/etc/modules.ipa") ? "ipa" : "wifi";
    int count = !strcmp(group, "modem") ? 2 : !strcmp(group, "ipa") ? 1 : 7;
    if (count == 7)
        assert(!strcmp(path, "/etc/modules.wifi") && !wlan_index && starts == 1);
    for (int i = 0; i < count; i++)
        fprintf(f, "/modules/test%d.ko\n", i);
    rewind(f);
    return f;
}
static int insert_module(int fd, const char *args, int flags_arg) {
    assert(module_open && fd == MODULE && !*args && !flags_arg);
    if (!strcmp(group, "modem"))
        return 0;
    assert(!strcmp(recovery, "disabled"));
    if (!strcmp(group, "ipa")) {
        assert(!ipa && !starts);
        ipa = 1;
        return 0;
    }
    assert(starts == 1 && netdev && !loads);
    if (wlan_index == inject_at && injection == DRIVER_ERROR) {
        errno = EIO;
        return -1;
    }
    if (++wlan_index == 7) {
        clock_ms += 200; /* WLAN probe time */
        ++loads;
    }
    return 0;
}

static int watch_services(void) {
    assert(ipa && !watches);
    ++watches;
    qrtr_fd = WATCH;
    return 1;
}
static int read_services(void) {
    assert(qrtr_fd == WATCH);
    return !lost_event && ++reads != fail_read;
}
static pid_t service(char *const args[]) {
    assert(!strcmp(args[0], "/bin/rmtfs") && !args[1] && !client && watches);
    assert(services.present == HOST_PREREQS && services.listings == RADIO_LOOKUPS);
    return client = REMOTE_FS;
}
static void stop_client(pid_t pid) {
    assert(pid == REMOTE_FS && !starts);
    client = 0;
}
static int device_stat(const char *path, struct stat *st) {
#ifdef WITH_RADIO_GUARD
    if (!strcmp(path, "/run/host-power-once")) {
#ifdef WCN739_RESIDENT
        if (cancel_on_read)
            assert(!unlink("wcn-request"));
#endif
        const char *token = getenv("HOST_TEST");
        if (revoked || (token && !strcmp(token, "absent"))) {
            errno = ENOENT;
            return -1;
        }
        *st = (struct stat){.st_mode = S_IFREG | 0600, .st_nlink = 1};
        if (token && !strcmp(token, "untrusted"))
            st->st_uid = 1000;
        if (token && !strcmp(token, "link"))
            st->st_mode = S_IFLNK;
        return 0;
    }
#endif
    assert(!strcmp(path, "/dev/qcom_rmtfs_mem1"));
    *st = (struct stat){.st_mode = S_IFCHR, .st_rdev = makedev(241U, 1)};
    return 0;
}
static int present(const char *path, int mode) {
    assert(mode == F_OK);
    errno = ENOENT;
#ifdef WCN739_RESIDENT
    if (!strcmp(path, "/run/wcn-request"))
        return access("wcn-request", mode);
#endif
    if (!strcmp(path, "/sys/class/net/rmnet_ipa0"))
        return netdev ? 0 : -1;
#ifdef WITH_WLAN_TRIAL
    if (!strcmp(path, "/sys/class/net/wlan0/phy80211") ||
        !strcmp(path, "/sys/bus/platform/drivers/ath10k_snoc/18800000.wifi"))
        return bad_path && !strcmp(path, bad_path) ? -1 : 0;
#endif
    assert(!strcmp(path, "/sys/class/net/wlan0"));
    return wlan ? 0 : -1;
}
static int open_attr(const char *path, int mode) {
#ifdef WCN739_RESIDENT
    if (!strcmp(path, "/run/wcn-request")) {
        assert(marker == -1);
        return marker = open("wcn-request", mode);
    }
#endif
    if (!strncmp(path, "/modules/", 9)) {
        assert(mode == (O_RDONLY | O_CLOEXEC | O_NOFOLLOW) && !module_open);
        module_open = 1;
        if (!strcmp(group, "wifi") && wlan_index == inject_at) {
            switch (injection) {
            case DROP_QRTR: lost_event = 1; break;
            case DROP_MSS: mss = "crashed"; break;
            case DROP_IPA: netdev = 0; break;
            case DROP_WLFW: services.present &= ~WLFW; break;
            case DROP_MEMORY: bad_path = "/sys/class/rmtfs/qcom_rmtfs_mem1/size"; break;
            case DROP_TIME: clock_ms += 20000; break;
            case EARLY_WLAN: wlan = 1; break;
            case DROP_RMTFS: lost = REMOTE_FS; break;
            case DROP_ADSP: adsp_down = 1; break;
            }
        }
        return MODULE;
    }
    assert(mode == (O_WRONLY | O_CLOEXEC | O_NOFOLLOW));
    if (!strcmp(path, MSS "recovery"))
        return RECOVERY;
    assert(!strcmp(path, MSS "state"));
#ifdef WITH_RADIO_GUARD
    if (lose_at_open == 1)
        revoked = 1;
    if (lose_at_open == 2) {
        bad_path = "/sys/class/udc/mock/state";
        bad_value = "not attached";
    }
    if (lose_at_open == 3)
        clock_ms += 3900;
#endif
    return START;
}
static ssize_t write_attr(int fd, const void *s, size_t size) {
    assert(!strcmp(mss, "offline"));
    if (fd == RECOVERY) {
        assert(!strcmp(recovery, "enabled") && size == 8 && !memcmp(s, "disabled", 8));
        if (!bad_recovery)
            recovery = "disabled";
        return size;
    }
    assert(fd == START && !strcmp(recovery, "disabled") && size == 5 && !memcmp(s, "start", 5));
    assert(client == REMOTE_FS && ipa && services.present == AP_SERVICES && services.listings == RADIO_LOOKUPS);
    assert(!starts);
    ++starts;
    if (bad_start)
        return size - 1;
    mss = "running";
    clock_ms += 800; /* The write itself is synchronous. */
    return size;
}
static int close_fd(int fd) {
#ifdef WCN739_RESIDENT
    if (fd == marker) {
        marker = -1;
        return close(fd);
    }
#endif
    if (fd == MODULE) {
        assert(module_open);
        module_open = 0;
        return 0;
    }
    assert(fd == RECOVERY || fd == START || fd == WATCH);
    return 0;
}
static int get(const char *, char *, size_t);
#define open open_attr
#define write write_attr
#define close close_fd
#define lstat device_stat
#define access present
#define dprintf trace
#define fopen module_list
#define syscall(n, fd, args, flags) insert_module(fd, args, flags)
#include "../module_loader.h"
#undef syscall
#undef fopen
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
#define usleep(t) ((void)0)
#endif
#ifdef WCN739_RMNET
int baseband_link_up(void) { return 0; }
#endif
#ifdef WCN739_BASEBAND
static const uint32_t local_node = 8;
static int observations;
int baseband_tick(int64_t now, uint32_t local, int permit) {
    assert(now == clock_ms && local == local_node && starts == 1 && !loads && !wlan && netdev);
    ++observations;
    return permit == 1;
}
#endif
/* Keep the real build guards above. This host harness isolates radio
 * requests from Linux-only network mount operations. */
#undef PR13_OVERLAY
#include "../modem.h"

static int get(const char *path, char *buf, size_t len) {
    const char *value = NULL;
    if (bad_path && !strcmp(path, bad_path)) value = bad_value;
#ifdef WITH_RADIO_GUARD
    else if (!strcmp(path, "/run/ui-until")) value = "300000";
    else if (!strcmp(path, "/config/usb_gadget/h/UDC")) value = "mock";
    else if (!strcmp(path, "/sys/class/udc/mock/state")) value = "configured";
    else if (!strcmp(path, "/sys/class/net/wlan0/flags")) value = "0x1002";
    else if (!strcmp(path, "/sys/class/net/wlan0/carrier")) value = "0";
#endif
    else if (!strcmp(path, RMTFS_DEVICE "/dev")) value = "241:1";
    else if (!strcmp(path, RMTFS_DEVICE "/client_id")) value = "1";
    else if (!strcmp(path, RMTFS_DEVICE "/phys_addr")) value = "0x00000000f5b01000";
    else if (!strcmp(path, RMTFS_DEVICE "/size")) value = "0x0000000000200000";
    else if (!strcmp(path, IPA_DEVICE "/version")) value = "3.5.1";
    else if (!strcmp(path, IPA_DEVICE "/net/rmnet_ipa0/flags")) value = flags;
    else if (!strcmp(path, "/sys/class/remoteproc/remoteproc0/name")) value = "remoteproc-adsp";
    else if (!strcmp(path, MSS "name")) value = "4080000.remoteproc";
    else if (!strcmp(path, MSS "state")) value = mss;
    else if (!strcmp(path, MSS "firmware")) value = FW "mba.mbn";
    else if (!strcmp(path, MSS "recovery")) value = recovery;
    if (!value)
        return -1;
    assert(strlen(value) < len);
    strcpy(buf, value);
    return 0;
}

static void reset(void) {
#ifdef WITH_WIFI_SCAN
    scan_link_open = scan_window = 0;
#elif defined(WITH_WIFI_JOIN)
    station_started = station_up = join_requested = scan_window = 0;
#endif
#ifdef WITH_RADIO_GUARD
    host_expires = 5000;
    revoked = lose_at_open = 0;
#endif
    radio_state = (struct radio){0};
    services = (struct radio_services){0};
    state = (struct controls){.link = RADIO_OFF};
    rmt = qrtr_fd = -1;
    client = lost = lost_event = adsp_down = bad_start = bad_recovery = watches = starts = 0;
    copies = ipa = wlan = loads = netdev = 0;
    assert(!module_open);
    reads = fail_read = wlan_index = injection = inject_at = 0;
    flags = "0x90";
    recovery = "enabled";
    mss = "offline";
    bad_path = bad_value = NULL;
    events[0] = 0;
    assert(advance_radio(0, 1, PD, TFTP, 1) && !copies && !watches && !starts);
    assert(radio_request(&radio_state, 0, 120));
}
static int tick(long now) {
    clock_ms = now;
    return advance_radio(now, 1, PD, TFTP, 0);
}
static void fail(long now) {
    int count = starts;
    assert(!tick(now) && qrtr_fd < 0 && strstr(events, "MODEM failed="));
    assert(radio_state.stage == RADIO_STOPPED && !radio_request(&radio_state, now+50, 300));
    assert(tick(now+1000) && count == starts && !module_open && strstr(events, " reason="));
}
static void prepared(void) {
    reset();
    assert(tick(500) && ipa && watches && !starts && !client);
    services = (struct radio_services){HOST_PREREQS, RADIO_LOOKUPS - 1};
    assert(tick(600) && !client);
    ++services.listings;
    assert(tick(700) && client == REMOTE_FS);
    assert(tick(900) && !starts); /* even with a live rmtfs process */
    services.present |= RMTFS;
    assert(tick(1099) && !starts);
}
static void powered(void) {
    prepared();
    assert(tick(1100) && starts == 1 && !loads);
    assert(strstr(events, "MODEM services=1 recovery=disabled\nMODEM start_errno=0\nMODEM started=1\n"));
#if defined(WITH_MODEM_POWER) && !defined(WITH_WLFW_CHECK)
    /* The physical modem-only session announced 31 (AP + remote IPA).
     * The service mask alone cannot establish the data path handshake. */
    services.present |= IPA_MODEM;
    assert(services.present == 31);
#else
    services.present |= MODEM_SERVICES;
#endif
    netdev = 1;
}
static void started(void) {
    powered();
    for (int i = 1900; i < 5900; i += 100)
        assert(tick(i) && !loads && radio_state.stage == START_MODEM);
    assert(tick(5899) && !loads);
}

int main(void) {
#ifdef WITH_RADIO_GUARD
    const char *token = getenv("HOST_TEST");
#ifdef WCN739_RESIDENT
    if (token && !strcmp(token, "gate")) {
        int quiet, grant;
        while (scanf("%ld %d %d", &clock_ms, &quiet, &grant) == 3) {
            revoked = !grant;
            events[0] = 0;
            request_host_power(clock_ms, 0, quiet);
            assert(!copies && !starts && !loads);
            if (radio_state.stage == WAIT_FOR_SOUND) {
                assert(grant && marker < 0 && host_start_allowed());
                putchar('S');
            } else {
                assert(radio_state.stage == RADIO_IDLE);
                assert(!*events || !strcmp(events, "MODEM awaiting=settings\n"));
                putchar(*events ? 'A' : 'I');
            }
            assert(!fflush(stdout));
        }
        return 0;
    }
    if (token && !strcmp(token, "cancel-wait")) {
        rmt = qrtr_fd = -1;
        create_request();
        revoked = 1; /* PID 1 has not issued a permit. */
        request_host_power(30000, 0, 1);
        assert(!strcmp(events, "MODEM awaiting=settings\n"));
        /* Cancel between observing the request and looking for the grant. */
        cancel_on_read = 1;
        request_host_power(30100, 0, 1);
        cancel_on_read = 0;
        request_host_power(40000, 0, 1);
        assert(marker < 0 && radio_state.stage == RADIO_IDLE && !strstr(events, "MODEM failed="));
        assert(!copies && !starts && !loads);
        create_request();
        request_host_power(50000, 0, 1);
        revoked = 0;
        clock_ms = 50100;
        request_host_power(clock_ms, 0, 1);
        assert(radio_state.stage == WAIT_FOR_SOUND && host_start_allowed());
        assert(!unlink("wcn-request"));
        assert(!host_start_allowed()); /* loss after the grant is still a fault */
        fail(50600);
        assert(!copies && !starts && !loads && strstr(events, "reason=host\n"));
        return 0;
    }
    if (token && (!strcmp(token, "timeout") || !strcmp(token, "lost-marker"))) {
        create_request();
        revoked = 1;
        request_host_power(30000, 0, 1);
        assert(marker >= 0 && !strcmp(events, "MODEM awaiting=settings\n"));
        if (!strcmp(token, "lost-marker")) {
            revoked = 0;
            assert(!unlink("wcn-request"));
            request_host_power(30100, 0, 1);
        } else {
            request_host_power(34999, 0, 1);
            assert(marker >= 0 && radio_state.stage == RADIO_IDLE);
            request_host_power(35000, 0, 1);
        }
        assert(marker < 0 && radio_state.stage == RADIO_STOPPED && strstr(events, "reason=host\n"));
        assert(!copies && !starts && !loads);
        return 0;
    }
#endif
    if (token) {
        if (!strcmp(token, "late")) {
            bad_path = "/run/ui-until";
            bad_value = "50000";
        }
        request_host_power(1000, 0, 1);
        request_host_power(12100, 0, 0);
        assert(!events[0] && radio_state.stage == RADIO_IDLE);
#ifdef WITH_WLAN_TRIAL
        request_host_power(40000, 0, 1);
        assert(!events[0] && radio_state.stage == RADIO_IDLE);
        state.link = RADIO_OFF;
        state.seconds_left = TEST_MIN_SECONDS-1;
        arm_driver(12100);
        assert(!armed_at);
        state.seconds_left = TEST_MIN_SECONDS;
        arm_driver(12200);
        arm_driver(12201);
        assert(armed_at == 12200 && !strcmp(events, "WLAN armed=button\n"));
#else
#ifdef WCN739_MODEM
        request_host_power(29999, 0, 1);
        assert(!events[0] && radio_state.stage == RADIO_IDLE);
        request_host_power(30200, 0, 1);
#else
        request_host_power(12200, 0, 1);
#endif
        assert(!strcmp(events, "MODEM awaiting=host\n"));
#endif
#ifdef WCN739_MODEM
        const long offset = 18000;
#else
        const long offset = 0;
#endif
        request_host_power(12300 + offset, 0, strcmp(token, "busy") != 0);
        request_host_power(17300 + offset, 0, 1);
        request_host_power(27000 + offset, 0, 1);
        if (!strcmp(token, "allow")) {
            assert(radio_state.stage == WAIT_FOR_SOUND && state.link == RADIO_STARTING);
            assert(host_expires == 17200 + offset);
#ifdef WITH_WLAN_TRIAL
            assert(!strcmp(events, "WLAN armed=button\nMODEM requested=manual\n"));
#else
            assert(!strcmp(events, "MODEM awaiting=host\nMODEM requested=host\n"));
#endif
        } else {
            assert(radio_state.stage == RADIO_STOPPED && state.link == RADIO_ERROR);
            assert(!strstr(events, "MODEM requested=") && strstr(events, "reason=host"));
        }
        assert(!copies && !starts && !loads);
        return 0;
    }
    reset();
    revoked = 1;
    fail(500);
    assert(!copies && !starts && strstr(events, "reason=host\n"));
    reset();
    bad_path = "/config/usb_gadget/h/UDC";
    bad_value = "../mock";
    fail(500);
    assert(!copies && !starts && strstr(events, "reason=host\n"));
    for (int cause = 1; cause <= 3; ++cause) {
        prepared();
        lose_at_open = cause;
        fail(1100);
        assert(!starts && !strstr(events, "MODEM start_errno=") && strstr(events, "reason=host\n"));
    }
#endif
    const char *invalid[][2] = {
        {RMTFS_DEVICE "/dev", "241:2"}, {RMTFS_DEVICE "/client_id", "2"},
        {RMTFS_DEVICE "/phys_addr", "0x00000000f5b00000"}, {RMTFS_DEVICE "/size", "0x0000000000202000"},
        {MSS "name", "other"}, {MSS "firmware", FW "adsp.mbn"}, {MSS "state", "running"},
        {MSS "recovery", NULL}, {IPA_DEVICE "/version", "4.0"}
    };
    for (size_t i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
        reset();
        bad_path = invalid[i][0];
        bad_value = invalid[i][1];
        fail(500);
        assert(!starts && !client && (i >= 4 || !copies));
    }
    reset();
    bad_recovery = 1;
    fail(500);
    assert(!ipa && !starts);
    reset();
    adsp_down = 1;
    fail(500);
    assert(!copies);
    reset();
    recovery = "disabled";
    assert(tick(500) && ipa);
    fail(10500); /* no host listing */
    assert(!starts && !client);
    reset();
    assert(tick(500));
    services = (struct radio_services){AP_SERVICES, RADIO_LOOKUPS};
    fail(700); /* stale publication */
    assert(!starts && !client);
    for (int id = PD; id <= REMOTE_FS; ++id) {
        prepared();
        lost = id;
        fail(1100);
        assert(!starts && !client);
    }
    prepared();
    recovery = "enabled";
    fail(1100);
    prepared();
    fail_read = reads + 2; /* fresh QRTR check just before the start write */
    fail(1100);
    assert(!starts && !strstr(events, "MODEM start_errno=") && strstr(events, "reason=qrtr\n"));
    prepared();
    mss = "running"; /* no longer safe to stop the RAM service */
    fail(1100);
    assert(!starts && client == REMOTE_FS);
    prepared();
    services.present &= ~RMTFS;
    fail(10500);
    assert(!starts && !client);
    prepared();
    bad_start = 1;
    assert(!tick(1100) && starts == 1 && !loads && strstr(events, "MODEM start_errno="));
    assert(tick(4000) && starts == 1 && !loads);
    started();
    mss = "crashed";
    fail(5900);
    assert(!loads && client == REMOTE_FS);
    started();
    adsp_down = 1;
    fail(5900);
    assert(!loads && client == REMOTE_FS);
    powered();
    netdev = 0;
    assert(tick(5900) && !loads);
    fail(21100); /* no IPA handshake */
    assert(client == REMOTE_FS && starts == 1 && !loads);
    powered();
    assert(tick(19000) && !loads && radio_state.stage == START_MODEM);
    assert(tick(20000) && tick(21000) && !loads);
    fail(21100); /* the late handshake cannot renew the deadline */
    started();
    netdev = 0;
    fail(5900);
    assert(!loads && strstr(events, " reason=ipa\n"));
    started();
    fail(6900);
    assert(!loads && strstr(events, " reason=sampling\n"));
    const char *invalid_flags[] = {NULL, "", "0x", "0x90!", "0x91"}; /* includes IFF_UP */
    for (size_t i = 0; i < sizeof invalid_flags / sizeof invalid_flags[0]; ++i) {
        started();
        flags = invalid_flags[i];
        fail(5900);
        assert(!loads);
    }
    started();
    lost_event = 1;
    fail(5900);
    started();
#ifdef WITH_MODEM_POWER
#ifdef WITH_WLFW_CHECK
    services.present &= ~WLFW;
    fail(5900);
    assert(!loads && strstr(events, " reason=services\n"));
    powered();
    services.present &= ~WLFW;
    assert(tick(5900) && state.link != MODEM_READY);
    fail(21100);
    assert(!loads && !wlan && starts == 1);
    started();
    assert(tick(5900) && state.link == MODEM_READY);
    services.present &= ~WLFW;
    fail(6300);
    assert(!loads && !wlan && starts == 1 && strstr(events, "reason=services\n"));
    started();
#endif
    assert(tick(5900) && !loads && !wlan && state.link == MODEM_READY);
    assert(!radio_request(&radio_state, 6000, 300));
    wlan = 1;
    fail(6100);
    powered();
    services.present &= ~IPA_MODEM;
    assert(tick(5900) && state.link != MODEM_READY);
    fail(21100);
    started();
    assert(tick(5900) && !loads);
    services.present &= ~IPA_MODEM;
    fail(6300);
    started();
    assert(tick(5900) && state.link == MODEM_READY);
    netdev = 0;
    fail(6100);
    started();
    assert(tick(5900) && state.link == MODEM_READY);
    assert(tick(15900) && tick(15901) && tick(25900) && tick(35900));
    fputs(events, stdout);
    lost = REMOTE_FS;
    fail(36000);
    assert(starts == 1 && !loads && !wlan);
#ifdef WCN739_BASEBAND
    assert(observations == 4);
    started();
    assert(tick(5900) && observations == 4);
    revoked = 1;
    fail(6100);
    assert(observations == 5 && strstr(events, "reason=baseband\n"));
#endif
#else
    const char *causes[] = {NULL, "qrtr", "mss", "ipa", "services", "memory", "deadline", "interface",
                            "rmtfs", "adsp", "driver"};
    for (int i = 0; i < 7; ++i) {
        for (int cause = DROP_QRTR; cause <= DRIVER_ERROR; ++cause) {
            started();
            inject_at = i;
            injection = cause;
            fail(5900);
            char detail[100];
            snprintf(detail, sizeof detail, "DRIVER group=wifi count=%d errno=%d\nMODEM failed=5 ",
                     i, cause == DRIVER_ERROR ? EIO : ECANCELED);
            assert(strstr(events, detail));
            snprintf(detail, sizeof detail, "reason=%s\n", causes[cause]);
            assert(strstr(events, detail));
            assert(!loads && wlan_index == i && starts == 1 && client == REMOTE_FS);
            if (cause == DROP_IPA)
                assert(strstr(events, "ipa_link=0 reason=ipa\n"));
        }
    }
    started();
    assert(tick(5900) && loads == 1);
    fail(25900);
    assert(strstr(events, "MODEM failed=5 services=63 ipa_link=1 reason=deadline\n"));
    started();
    assert(tick(5900) && loads == 1);
    mss = "crashed";
    fail(6200);
    assert(strstr(events, "MODEM failed=5 services=63 ipa_link=1 reason=mss\n"));
    started();
    assert(tick(5900) && loads == 1 && !wlan && !strstr(events, "MODEM running=1"));
    wlan = 1;
    assert(tick(10599) && !strstr(events, "MODEM running=1"));
#ifdef WITH_WLAN_TRIAL
    assert(tick(10600) && state.link == DRIVER_READY && strstr(events, "MODEM running=1"));
#if defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN)
    assert(!scan_window && tick(20600) && tick(30600) && tick(40599) && !scan_window);
    assert(tick(40600) && scan_window && state.link == SEARCHING);
#ifdef WITH_WIFI_JOIN
    station_started = 1;
    assert(tick(40650));
    station_up = 1;
    bad_path = "/sys/class/net/wlan0/flags";
    bad_value = "0x1003";
    assert(tick(40700));
    join_requested = 1;
    bad_value = "0x11003";
    assert(tick(40800));
    bad_value = "0x1002";
#else
    scan_link_open = 1;
    bad_path = "/sys/class/net/wlan0/flags";
    bad_value = "0x1003";
    assert(tick(40700));
    bad_value = "0x11003";
#endif
    fail(40900);
    assert(strstr(events, "reason=interface\n"));
    started();
    assert(tick(5900));
    wlan = 1;
    assert(tick(10600) && !scan_window);
#endif
    for (int i = 1; i <= 6; ++i)
        assert(tick(10600+10000*i));
    fputs(events, stdout);
    revoked = 1;
    fail(71000);
    assert(strstr(events, "reason=host\n"));
    const char *up[] = {NULL, "0x91", "0x40", "0x10000", "0x100000000", "0x90?"};
    for (size_t i = 0; i < sizeof up / sizeof up[0]; ++i) {
        started();
        assert(tick(5900));
        wlan = 1;
        bad_path = "/sys/class/net/wlan0/flags";
        bad_value = up[i];
        fail(10600);
        assert(strstr(events, "reason=interface\n"));
    }
    started();
    assert(tick(5900));
    wlan = 1;
    bad_path = "/sys/class/net/wlan0/phy80211";
    fail(10600);
    assert(strstr(events, "reason=interface\n"));
#else
    assert(tick(10600) && state.link == SEARCHING && strstr(events, "MODEM running=1"));
    assert(advance_radio(11000, 0, PD, TFTP, 1));
    fputs(events, stdout); /* Pass the production startup messages to the host verifier. */
    lost = REMOTE_FS;
    fail(12000);
    assert(starts == 1 && loads == 1);
#endif
#endif
}
