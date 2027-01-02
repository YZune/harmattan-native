/* Fajita's pinned SDM845 kernel. The preflight build excludes the state
 * writer and the calibration path entirely. No data calls. */
#ifndef FAJITA_MODEM_H
#define FAJITA_MODEM_H
#include "radio.h"

#define IPA_DEVICE "/sys/bus/platform/drivers/ipa/1e40000.ipa"
#define RMTFS_DEVICE "/sys/class/rmtfs/qcom_rmtfs_mem1"

static int attr_is(const char *path, const char *value) {
    char data[128];
    return !get(path, data, sizeof data) && !strcmp(data, value);
}

/* rmtfs_mem subtracts a 4 KiB guard at both ends of the 0x202000
 * reservation. Check the live export and the actual character device. */
static int rmtfs_window(void) {
    struct stat st;
    char dev[48];
    if (lstat("/dev/qcom_rmtfs_mem1", &st) || !S_ISCHR(st.st_mode))
        return 0;
    snprintf(dev, sizeof dev, "%u:%u", (unsigned)major(st.st_rdev), (unsigned)minor(st.st_rdev));
    return attr_is(RMTFS_DEVICE "/dev", dev) && attr_is(RMTFS_DEVICE "/client_id", "1") &&
           attr_is(RMTFS_DEVICE "/phys_addr", "0x00000000f5b01000") &&
           attr_is(RMTFS_DEVICE "/size", "0x0000000000200000");
}

/* The driver's first ipa_modem_start() registers this netdev only after
 * the initial IPA handshake. Never bring it up or assign it an address. */
static int flags_match(const char *path, unsigned mask, unsigned expected) {
    char flags[32], *end;
    if (get(path, flags, sizeof flags))
        return -1;
    if (strncmp(flags, "0x", 2) || !flags[2] || flags[2 + strspn(flags + 2, "0123456789abcdefABCDEF")])
        return -1;
    errno = 0;
    unsigned long value = strtoul(flags, &end, 0);
    return !errno && !*end && value <= UINT32_MAX && (value & mask) == expected ? 1 : -1;
}

#ifdef WCN739_RMNET
extern int baseband_link_up(void);
#endif

static int ipa_link(void) {
    if (access("/sys/class/net/rmnet_ipa0", F_OK))
        return errno == ENOENT ? 0 : -1;
    unsigned expected = 0;
#ifdef WCN739_RMNET
    expected = baseband_link_up() ? IFF_UP : 0;
#endif
    return flags_match(IPA_DEVICE "/net/rmnet_ipa0/flags", IFF_UP, expected);
}

static char mss_dir[96];

static int mss_attr(const char *name, const char *value) {
    char path[128];
    snprintf(path, sizeof path, "%s/%s", mss_dir, name);
    return attr_is(path, value);
}

static int find_offline_modem(void) {
    for (int i = 0; i < 8; ++i) {
        snprintf(mss_dir, sizeof mss_dir, "/sys/class/remoteproc/remoteproc%d", i);
        if (mss_attr("name", "4080000.remoteproc"))
            return mss_attr("firmware", FW "mba.mbn") && mss_attr("state", "offline");
    }
    return 0;
}

#ifdef WITH_MODEM_PREFLIGHT
#include "modem_preflight.h"
#else
static int mss_state(const char *state) {
    return mss_attr("name", "4080000.remoteproc") && mss_attr("firmware", FW "mba.mbn") &&
           mss_attr("state", state) && mss_attr("recovery", "disabled");
}

#ifdef WITH_RADIO_GUARD
static long host_expires;

/* The viewer may already be returning to fastboot while the service is
 * blocked in module setup. Re-read both the UDC and PID 1's revocable
 * permission before touching calibration or starting the modem. */
static int host_token(void) {
#ifndef WCN739_RESIDENT
    char udc[256], path[320], state_text[64];
    if (get("/config/usb_gadget/h/UDC", udc, sizeof udc) || !*udc ||
        udc[0] == '.' || strchr(udc, '/'))
        return -1;
    snprintf(path, sizeof path, "/sys/class/udc/%s/state", udc);
    if (get(path, state_text, sizeof state_text) || strcmp(state_text, "configured"))
        return -1;
#endif
    struct stat st;
    if (lstat("/run/host-power-once", &st))
        return errno == ENOENT ? 0 : -1;
#ifdef WCN739_RESIDENT
    /* PID 1 can withdraw a pending request between the idle check and
     * lstat. Once a permit exists both markers are mandatory. */
    if (access("/run/wcn-request", F_OK))
        return -1;
#endif
    return S_ISREG(st.st_mode) && (st.st_mode & 07777) == 0600 && st.st_uid == 0 &&
           st.st_nlink == 1 && !st.st_size ? 1 : -1;
}

static int host_start_allowed(void) {
    return host_token() == 1 && now_ms() < host_expires;
}
#endif

static int mss_write(const char *name, const char *value) {
    char path[128];
    snprintf(path, sizeof path, "%s/%s", mss_dir, name);
    int fd = open(path, O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return errno;
#ifdef WITH_RADIO_GUARD
    if (!strcmp(name, "state") && !host_start_allowed()) {
        close(fd);
        return ECANCELED;
    }
#endif
    ssize_t n = write(fd, value, strlen(value));
    int err = n < 0 ? errno : ((size_t)n == strlen(value) ? 0 : EIO);
    close(fd);
    return err;
}

/* The kernel otherwise automatically restarts a crashed remote processor
 * even when userspace never issues a second start. Only touch offline MSS. */
static int guard_modem(void) {
    return find_offline_modem() &&
           (mss_attr("recovery", "disabled") ||
            (mss_attr("recovery", "enabled") && !mss_write("recovery", "disabled"))) &&
           mss_state("offline");
}

static struct radio radio_state;
static pid_t rmt = -1;
#ifdef WITH_WIFI_SCAN
static int scan_window, scan_link_open;
#elif defined(WITH_WIFI_JOIN)
static int scan_window, station_started, station_up, join_requested;
#endif

#ifdef WITH_RADIO_GUARD
/* Every build needs a single live permit from PID 1. Only the dedicated
 * paired direct image can use host authorization for the WCN driver. */
#if defined(WITH_WLAN_TRIAL) && !defined(WCN739_WLAN)
static long armed_at;

static void arm_driver(long now) {
    if (!armed_at && radio_state.stage == RADIO_IDLE && state.link == RADIO_OFF &&
        state.seconds_left >= TEST_MIN_SECONDS) {
        armed_at = now;
        state.link = RADIO_STARTING;
        dprintf(1, "WLAN armed=button\n");
    }
}
#endif

#ifdef WCN739_DRIVER
struct wcn_down_state {
    int64_t last;
    uint32_t samples, failed;
};
_Static_assert(sizeof(struct wcn_down_state) == 16, "Rust WLAN monitor ABI");
extern int wcn_down(struct wcn_down_state *, int64_t);
#endif

#ifdef WCN739_LOCAL
#include "wcn_keys.h"
#endif

#ifdef WCN739_RESIDENT
struct pending_request { int64_t requested, awaiting; };
enum pending_action { REQUEST_STOP = -1, REQUEST_WAIT, REQUEST_ANNOUNCE, REQUEST_CHECK };
extern enum pending_action wcn_pending(struct pending_request *, int, int64_t, int64_t, int);

/* Keep the descriptor across polls. Unlinking the request drops its link
 * count even when PID 1 has already recreated the path by the next poll. */
static int request_fd = -1;

static void close_request(void) {
    if (request_fd >= 0)
        close(request_fd);
    request_fd = -1;
}

static int request_linked(void) {
    struct stat st;
    if (request_fd < 0 || fstat(request_fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink > 1 || st.st_size)
        return -1;
    if (st.st_nlink)
        return 1;
    /* Only a withdrawal before the permit is a normal cancellation. */
    return host_token() == 0 ? 0 : -1;
}
#endif

static void request_host_power(long now, long begin, int quiet) {
    if (radio_state.stage != RADIO_IDLE)
        return;
#if defined(WITH_WLAN_TRIAL) && !defined(WCN739_WLAN)
    (void)begin;
    long awaiting = armed_at;
    if (!awaiting)
        return;
#elif defined(WCN739_RESIDENT)
    static struct pending_request pending;
    int fresh = request_fd < 0;
    if (fresh) {
        request_fd = open("/run/wcn-request", O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
        if (request_fd < 0 && errno == ENOENT)
            return;
    }
    int linked = request_linked();
    if (linked < 0)
        goto failed;
    if (!linked) {
        close_request();
        return;
    }
    switch (wcn_pending(&pending, fresh, now, begin, quiet)) {
    case REQUEST_WAIT:
        return;
    case REQUEST_ANNOUNCE: {
        struct flock lock = {.l_type = F_WRLCK, .l_whence = SEEK_SET};
        if (fcntl(request_fd, F_SETLK, &lock))
            goto failed;
        dprintf(1, "MODEM awaiting=settings\n");
        return;
    }
    case REQUEST_STOP:
        goto expired;
    case REQUEST_CHECK:
        break;
    }
    long awaiting = pending.awaiting;
#elif defined(WCN739_LOCAL)
    static long awaiting;
    if (!awaiting) {
        int consent = wcn_consent(now, begin, quiet);
        if (!consent)
            return;
        if (consent == 1) {
            awaiting = now_ms();
            dprintf(1, "MODEM confirmed=volume-keys\n");
            return;
        }
    }
#else
    static long awaiting;
#ifdef PR13_MODEM_OBSERVER
    const long settle = 0, limit = 8000;
#elif defined(WCN739_DAILY)
    const long settle = 0, limit = 38000;
#elif defined(WCN739_MODEM) || defined(WCN739_DIRECT)
    /* Wait for original Settings, compositor, PCM drain and quiet desktop.
     * PID 1 separately verifies those observations and the live USB link. */
    const long settle = 30000, limit = 38000;
#else
    const long settle = 12000, limit = 30000;
#endif
    if (!awaiting && now - begin < limit) {
        if (now - begin >= settle && quiet) {
            awaiting = now;
            dprintf(1, "MODEM awaiting=host\n");
        }
        return;
    }
#endif
    if (awaiting && quiet && now >= awaiting && now - awaiting < 5000) {
        int permit = host_token();
        if (!permit)
            return;
        if (permit == 1) {
#ifdef WCN739_RESIDENT
            close_request();
#endif
#ifdef PR13_EARLY_RADIO
            /* X has no deadline file yet. Bound this earlier request by
             * the hardware session clock and the same compiled duration. */
            {
                const long until = begin + UI_SECONDS * 1000L;
                const char *end = "";
#else
            char text[32], *end;
            if (!get("/run/ui-until", text, sizeof text)) {
                long until = strtol(text, &end, 10);
#ifdef WCN739_RESIDENT
                /* The installed bridge publishes zero, never a borrowed RAM
                 * deadline. Bound driver bring-up using the same clock. */
                if (!*end && until == 0)
                    until = now + UI_SECONDS * 1000L;
#endif
#endif
                if (!*end && until >= now + 60000 && until <= now + UI_SECONDS * 1000L &&
                    radio_request(&radio_state, now, (unsigned)((until-now) / 1000))) {
                    host_expires = awaiting + 5000;
                    state.link = RADIO_STARTING;
#if defined(WITH_WLAN_TRIAL) && !defined(WCN739_DIRECT) && !defined(WCN739_RESIDENT)
                    dprintf(1, "MODEM requested=manual\n");
#elif defined(WCN739_RESIDENT)
                    dprintf(1, "MODEM requested=settings\n");
#elif defined(WCN739_SERVICES)
                    dprintf(1, "MODEM requested=local\n");
#else
                    dprintf(1, "MODEM requested=host\n");
#endif
                    return;
                }
            }
        }
    }
#ifdef WCN739_RESIDENT
    /* Cancellation can race the final quiet/timeout check, too. */
expired:
    if (request_fd >= 0 && !request_linked()) {
        close_request();
        return;
    }
failed:
    close_request();
#endif
    radio_state.stage = RADIO_STOPPED;
    state.link = RADIO_ERROR;
    dprintf(1, "MODEM failed=0 services=0 ipa_link=0 reason=host\n");
}
#endif

struct radio_inputs {
    pid_t pd, tftp;
    int ipa, wlan;
};

/* Record the first failed check, never a kernel string or a device name. */
static int radio_fail(const char *reason) {
    radio_state.fault = reason;
    return 0;
}

#ifdef WCN739_STATION
#include "wcn_link.h"
#endif
static int radio_health(struct radio_inputs *in, enum radio_stage stage, int quiet) {
    in->ipa = ipa_link();
    if (in->ipa < 0)
        return radio_fail("ipa");
    if (!running(in->pd))
        return radio_fail("pd");
    if (!running(in->tftp))
        return radio_fail("tftp");
    if ((quiet || stage != WAIT_FOR_SOUND) && !remote_is(FW "adsp.mbn", "running"))
        return radio_fail("adsp");
    if (stage >= START_RMTFS && !running(rmt))
        return radio_fail("rmtfs");
    in->wlan = !access("/sys/class/net/wlan0", F_OK);
    if (!in->wlan && errno != ENOENT)
        return radio_fail("interface");
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
    if (stage >= LOAD_WLAN && host_token() != 1)
        return radio_fail("host");
    /* Observe registration without opening a wireless socket. Linux
     * IFF_LOWER_UP is bit 16 and not available in every libc header. */
    unsigned expected = 0;
#ifdef WITH_WIFI_SCAN
    if (scan_link_open)
        expected = IFF_UP;
#endif
    unsigned mask = IFF_UP | 0x10000 | (expected ? 0 : IFF_RUNNING);
#ifdef WITH_WIFI_JOIN
    /* Only the new, empty supplicant may raise wlan0. Require the link
     * to stay up once ready and forbid carrier before local selection. */
    if (station_started) {
        mask = station_up ? IFF_UP : 0;
        expected = mask;
        if (station_up && !join_requested && !attr_is("/sys/class/net/wlan0/carrier", "0"))
            return radio_fail("interface");
    }
#endif
#ifdef WCN739_DAILY
    /* Association, carrier and IFF_UP stay forbidden until this radio's
     * own handoff. A shared permit alone never authorizes wlancond. */
    if (stage == RADIO_RUNNING
#ifdef WCN739_RESIDENT
        && !access("/run/wlan-request", F_OK)
#endif
    )
        mask = 0;
#endif
#ifdef WCN739_STATION
    if (wcn_listener) {
        /* wlancond can raise the interface when MCE enables WLAN, but
         * carrier is only valid after the one-shot IAP request. */
        int fixed = wcn_bound && !station_changing();
        mask = expected = fixed ? IFF_UP : 0;
        if (!in->wlan || (fixed && !attr_is("/sys/class/net/wlan0/carrier", "1")) ||
            (!station_authorized() && attr_is("/sys/class/net/wlan0/carrier", "1")))
            return radio_fail("interface");
    }
#endif
    if (in->wlan && (flags_match("/sys/class/net/wlan0/flags", mask, expected) != 1 ||
                     access("/sys/class/net/wlan0/phy80211", F_OK) ||
                     access("/sys/bus/platform/drivers/ath10k_snoc/18800000.wifi", F_OK)))
        return radio_fail("interface");
#endif
    if (stage >= LOAD_MODEM) {
        if (!mss_state(stage < START_MODEM ? "offline" : "running"))
            return radio_fail("mss");
        if (!read_services())
            return radio_fail("qrtr");
    }
    return 1;
}

/* The previous poll can precede a blocking load or sysfs access. Require
 * a fresh snapshot immediately before MSS start and each WLAN insertion,
 * including ath10k_snoc. Do not advance or renew a deadline here. */
static int radio_recheck(struct radio_inputs *in, const struct radio *phase) {
    int loading_wlan = phase->stage == LOAD_WLAN;
    unsigned expected = AP_SERVICES | (loading_wlan ? MODEM_SERVICES : 0);
    if (!rmtfs_window())
        return radio_fail("memory");
    if (!radio_health(in, phase->stage, 1))
        return 0;
    if (in->wlan)
        return radio_fail("interface");
    if (in->ipa != loading_wlan)
        return radio_fail("ipa");
    if (services.listings != RADIO_LOOKUPS || services.present != expected)
        return radio_fail("services");
    if (radio_expired(phase, now_ms()))
        return radio_fail("deadline");
    return 1;
}

#if !defined(WITH_MODEM_POWER) || defined(WCN739_MOBILE)
static int wlan_guard(void *context) {
#if defined(WITH_WLAN_TRIAL) || defined(WCN739_MOBILE)
    /* Let PID 1 publish the step before entering the kernel. Poll through
     * the pause and check again immediately before the syscall. */
    for (int i = 0; i < 3; ++i) {
        if (radio_state.stage != LOAD_WLAN || !radio_recheck(context, &radio_state))
            return 0;
        usleep(100000);
    }
#endif
    return radio_state.stage == LOAD_WLAN && radio_recheck(context, &radio_state);
}
#endif

#ifdef WCN739_BASEBAND
extern int baseband_tick(int64_t now, uint32_t local, int permit);
#endif
#ifdef WCN739_DAILY
int hardware_volume(void) {
    return state.volume;
}
#endif

#if defined(WCN739_DAILY) && defined(PR13_OVERLAY)
#include <linux/mount.h>
#include <sys/statvfs.h>
extern int baseband_carrier(void);

/* A detached, single-file mount must already be read-only when it
 * propagates. A later remount would only change the board's copy. */
int network_bind(const char *src, const char *dst) {
    const struct mount_attr attr = {
        .attr_set = MOUNT_ATTR_RDONLY | MOUNT_ATTR_NOSUID | MOUNT_ATTR_NODEV | MOUNT_ATTR_NOEXEC,
    };
    int fd = syscall(SYS_open_tree, AT_FDCWD, src, OPEN_TREE_CLONE | OPEN_TREE_CLOEXEC);
    if (fd < 0)
        return 0;
    int ok = !syscall(SYS_mount_setattr, fd, "", AT_EMPTY_PATH, &attr, sizeof attr) &&
             !syscall(SYS_move_mount, fd, "", AT_FDCWD, dst, MOVE_MOUNT_F_EMPTY_PATH);
    close(fd);
    return ok;
}

int network_visible(const char *src, const char *guest) {
    struct stat a, b;
    struct statvfs fs;
    return !stat(src, &a) && S_ISREG(a.st_mode) && !stat(guest, &b) &&
           a.st_dev == b.st_dev && a.st_ino == b.st_ino &&
           !statvfs(guest, &fs) && (fs.f_flag & ST_RDONLY);
}
#endif

/* Keep modem loading separate from the first playback and UI startup.
 * Never attempt to recover a failing modem by cycling it or a partition. */
static int radio_step(long now, int quiet, struct radio_inputs *in) {
    struct radio before = radio_state;
    if (!radio_health(in, before.stage, quiet))
        return 0;
    if (before.stage == START_MODEM)
        now = now_ms(); /* Timestamp after the last potentially blocking read. */
    enum radio_stage stage = radio_next(&radio_state, now, quiet, services, in->ipa, in->wlan);
#ifdef WCN739_BASEBAND
    if (stage == RADIO_RUNNING && before.stage == RADIO_RUNNING)
        return baseband_tick(now_ms(), local_node, host_token()) || radio_fail("baseband");
#endif
    if (stage == before.stage)
        return 1;
    if (before.stage == START_MODEM && (stage == LOAD_WLAN || stage == RADIO_RUNNING))
        dprintf(1, "RADIO_WINDOW ms=%ld samples=%u max_gap_ms=%ld\n",
                radio_state.last_ready - radio_state.first_ready, radio_state.samples, radio_state.max_gap);
    if (stage == LOAD_MODEM) {
        if (!rmtfs_window())
            return radio_fail("memory");
#ifdef WITH_RADIO_GUARD
        if (!host_start_allowed())
            return radio_fail("host");
#endif
        int nv = calibration();
        int modem = nv && modules("modem");
        dprintf(1, "MODEM calibration_ram=%d driver=%d\n", nv, modem);
        if (!modem)
            return radio_fail(nv ? "driver" : "calibration");
        if (!guard_modem())
            return radio_fail("mss");
        if (!modules("ipa") || !attr_is(IPA_DEVICE "/version", "3.5.1"))
            return radio_fail("ipa");
        return watch_services() || radio_fail("qrtr");
    }
    if (stage == START_RMTFS) {
        /* The initial listing must be complete and contain no rmtfs.
         * Require a fresh publication after launching our RAM-only one. */
        rmt = service((char *[]){"/bin/rmtfs", NULL});
        return rmt > 0 || radio_fail("rmtfs");
    }
    if (stage == START_MODEM) {
        dprintf(1, "MODEM services=1 recovery=disabled\n");
        if (!radio_recheck(in, &before))
            return 0;
        int error = mss_write("state", "start");
#ifdef WITH_RADIO_GUARD
        if (error == ECANCELED)
            return radio_fail("host");
#endif
        dprintf(1, "MODEM start_errno=%d\n", error);
        if (error || !mss_state("running"))
            return radio_fail("mss");
        dprintf(1, "MODEM started=1\n");
#ifdef WITH_MODEM_POWER
#ifdef WCN739_MOBILE
    } else if (stage == LOAD_WLAN) {
        if (!load_modules("wifi", wlan_guard, in))
            return 0;
#endif
    } else if (stage == RADIO_RUNNING) {
#ifdef WCN739_DAILY
#ifdef PR13_OVERLAY
        if (!baseband_carrier())
            return radio_fail("interface");
#endif
#define MODEM_ENDPOINT " wlfw=1"
#elif defined(WCN739_MOBILE)
#define MODEM_ENDPOINT " wlfw=1 wlan_down=1"
#elif defined(WITH_WLFW_CHECK)
#define MODEM_ENDPOINT " wlfw=1"
#else
#define MODEM_ENDPOINT ""
#endif
        dprintf(1, "MODEM ready=1 ipa=1 link_down=1" MODEM_ENDPOINT "\n");
    } else
        return 0;
#else
    } else if (stage == LOAD_WLAN) {
        dprintf(1, "MODEM ready=1 ipa=1 wlfw=1\n");
        if (!load_modules("wifi", wlan_guard, in))
            return 0;
    } else if (stage != RADIO_RUNNING)
        return 0;
#endif
    return 1;
}

static int advance_radio(long now, int quiet, pid_t pd, pid_t tftp, int report) {
    enum radio_stage before = radio_state.stage;
    if (!radio_active(&radio_state))
        return 1;
    struct radio_inputs in = {.pd = pd, .tftp = tftp};
    if (!radio_step(now, quiet, &in)) {
        enum radio_stage failed = radio_state.stage == RADIO_STOPPED ? before : radio_state.stage;
        dprintf(1, "MODEM failed=%d services=%u ipa_link=%d reason=%s\n", failed, services.present,
                in.ipa, radio_state.fault ? radio_state.fault : "driver");
        radio_state.stage = RADIO_STOPPED;
        if (qrtr_fd >= 0) {
            close(qrtr_fd);
            qrtr_fd = -1;
        }
        /* Keep serving the RAM copies if MSS may have started. */
        if (failed < START_MODEM && rmt > 0 && mss_state("offline"))
            stop_client(rmt);
        return 0;
    }
    /* Count settling from the end of the fork, start write or module load.
     * Never extend a stage deadline or the overall session budget. */
    if (before != radio_state.stage && radio_state.stage >= START_RMTFS && radio_state.stage <= LOAD_WLAN)
        radio_state.earliest += now_ms() - now;
    if (radio_state.stage == RADIO_RUNNING) {
#ifdef WITH_MODEM_POWER
        static long since, next;
        (void)report;
        if (before != RADIO_RUNNING) {
            since = next = now;
            state.link = MODEM_READY;
        }
        if (now >= next) {
#ifdef WCN739_RMNET
            dprintf(1, "MODEM monitor running=1 rmtfs=1 ipa=1 link_down=%d" MODEM_ENDPOINT " ms=%ld\n",
                    !baseband_link_up(), now - since);
#else
            dprintf(1, "MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1" MODEM_ENDPOINT " ms=%ld\n",
                    now - since);
#endif
            next = now + 10000;
        }
#else
        if (report || before != RADIO_RUNNING)
            dprintf(1, "MODEM running=1 rmtfs=1 interface=1\n");
#ifdef WITH_WLAN_TRIAL
        static long since, next;
        if (before != RADIO_RUNNING) {
            since = next = now;
            state.link = DRIVER_READY;
        }
#if defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN)
        if (scan_window)
            return 1;
#endif
#ifdef WCN739_STATION
        if (now >= next && wcn_listener) {
            if (!station_sample(now - since)) {
                dprintf(1, "WCN_DAEMON failed=1\n");
                radio_state.stage = RADIO_STOPPED;
                return 0;
            }
            next = now + 10000;
            return 1;
        }
#endif
        if (now >= next) {
            dprintf(1, "WLAN monitor down=1 ms=%ld\n", now - since);
#ifdef WCN739_DRIVER
            static struct wcn_down_state observed;
            int launch = wcn_down(&observed, now - since);
            if (launch < 0) {
                dprintf(1, "WCN_DAEMON failed=1\n");
                radio_state.stage = RADIO_STOPPED;
                return 0;
            }
            if (launch == 1) {
#ifdef WCN739_STATION
                wcn_listener = 1;
#endif
                dprintf(1, "WCN_DAEMON eligible=1\n");
            }
#endif
            next = now + 10000;
#if defined(WITH_WIFI_SCAN) || defined(WITH_WIFI_JOIN)
            if (now - since >= 30000) {
                scan_window = 1;
                state.link = SEARCHING;
            }
#endif
        }
#else
        if (before != RADIO_RUNNING)
            state.link = SEARCHING;
#endif
#endif
    }
    return 1;
}
#endif /* WITH_MODEM_PREFLIGHT */
#endif
