/* Previous-boot RAM only. No pmsg, EFI, block devices, deletion or raw
 * output. Run in PID 1 before the desktop and any optional helpers. */
#ifndef FAJITA_CRASH_REVIEW_H
#define FAJITA_CRASH_REVIEW_H
#include <sys/mount.h>
#include <sys/stat.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define PRIOR_STAMP "HARMATTAN_UTC=" REVIEW_UTC
#define STORE_DIR "/tmp/ramoops"
#define STORE_LIMIT (256 * 1024 + 4096)

/* Only these literal labels and numeric counters can reach the report.
 * A mention alone (especially in the module list) is not a fault. */
static const struct marker {
    const char *label, *terms[7];
} markers[] = {
    {"kernel", {"6.16.7-sdm845"}},
    {"panic", {"Kernel panic", "panic:", "not syncing", "Panic#"}},
    {"oops", {"Oops:", "Oops#", "BUG:", "Internal error:", "Fatal exception", "Call trace:"}},
    {"abort", {"SError", "asynchronous external abort", "Unable to handle kernel", "data abort"}},
    {"watchdog", {"watchdog bite", "watchdog bark", "lockup", "rcu_sched detected stalls", "blocked for more than"}},
    {"memory", {"out of memory", "oom-kill", "page allocation failure", "bad page state"}},
    {"smmu", {"Unhandled context fault", "arm-smmu", "iommu fault", "translation fault"}},
    {"scm", {"qcom_scm", "secure monitor", "hyp_assign", "xpu violation"}},
    {"remote", {"crash detected", "fatal error received", "remoteproc reported", "subsystem restart"}},
    {"modem", {"4080000.remoteproc", "qcom_q6v5_mss", "modem", "mpss"}},
    {"rmtfs", {"rmtfs", "remote file system"}},
    {"ipa", {"1e40000.ipa", "ipa_modem", "ipa_qmi", "ipa_endpoint", "ipa_uc", "gsi_channel"}},
    {"qrtr", {"qrtr", "qmi_handle", "qmi txn", "qmi transaction"}},
    {"wifi", {"ath10k", "18800000.wifi", "wcn3990", "wlanmdsp", "wlfw"}},
    {"msa", {"msa map", "msa mem", "msa_info", "msa_ready", "msa permissions"}},
    {"board", {"board data", "board-2.bin", "board file", "BDF download", "board id"}},
    {"firmware", {"firmware crashed", "firmware failed", "failed to load", "firmware: failed"}},
    {"gpu", {"adreno", "a630", "msm_gpu", "msm_gem", "gpu fault", "gmu fault"}},
    {"fence", {"fence timeout", "fence wait", "gpu hang", "hangcheck", "ring timeout"}},
    {"regulator", {"under-voltage", "brownout", "over-current", "regulator failure", "thermal shutdown"}},
    {"haptics", {"spmi_haptics_", "fajita_vibra", "spmi-haptics"}},
    {"spmi", {"pmic_arb_", "pmic_arbiter_", "regmap_spmi", "spmi_ext_register"}},
    {"vibraprobe", {"vibra_register", "spmi_haptics_probe", "spmi_haptics_init"}},
    {"vibrastop", {"vibra_close", "vibra_stop", "vibra_work"}},
    {"forcefeedback", {"input_ff_", "vibra_upload", "vibra_play", "vibra_erase"}},
    {"evdev", {"evdev_", "input_register_device", "input_set_capability"}},
    {"pidone", {"Attempted to kill init", "PID: 1 Comm: init"}},
    {"ecc", {"unrecoverable blocks", "ecc: bad", "corrected bytes"}},
};

static void summarize_record(char *data, const char *kind, int index) {
    enum { COUNT = sizeof markers / sizeof markers[0] };
    unsigned counts[COUNT] = {0}, lines = 0, errors[COUNT] = {0};
    int match = 0, other = 0;
    char *save;
    for (char *p = strtok_r(data, "\n", &save); p; p = strtok_r(NULL, "\n", &save)) {
        ++lines;
        if (strcasestr(p, "command line:") || strstr(p, "HARMATTAN_UTC=")) {
            const char *stamp = strstr(p, "HARMATTAN_UTC=");
            if (stamp && !strncmp(stamp, PRIOR_STAMP, sizeof PRIOR_STAMP - 1) &&
                strchr(" \"'\t\r", stamp[sizeof PRIOR_STAMP - 1]))
                match = 1;
            else if (stamp || strcasestr(p, "Kernel command line:"))
                other = 1;
            continue;
        }
        if (strcasestr(p, "Modules linked in:"))
            continue;
        int error = strcasestr(p, "fail") || strcasestr(p, "error") || strcasestr(p, "crash") ||
                    strcasestr(p, "fault") || strcasestr(p, "timeout") || strcasestr(p, "timed out") ||
                    strcasestr(p, "fatal") || strcasestr(p, "panic") || strcasestr(p, "abort");
        for (int i = 0; i < COUNT; ++i) {
            for (int j = 0; markers[i].terms[j]; ++j) {
                if (strcasestr(p, markers[i].terms[j])) {
                    ++counts[i];
                    errors[i] += error;
                    break;
                }
            }
        }
    }
    say("PSTORE record=%s index=%d clock=%s lines=%u\n", kind, index,
        other ? "different" : match ? "matched" : "unknown", lines);
    if (!other)
        for (int i = 0; i < COUNT; ++i)
            if (counts[i])
                say("PSTORE category=%s count=%u errors=%u\n", markers[i].label, counts[i], errors[i]);
}

static int read_record(int dir, const char *kind, int index) {
    char name[48];
    snprintf(name, sizeof name, "%s-ramoops-%d", kind, index);
    int fd = openat(dir, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return errno == ENOENT ? 0 : -1;
    static char data[STORE_LIMIT+1];
    struct stat st;
    size_t n = 0;
    int ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size <= STORE_LIMIT;
    while (ok && n < (size_t)st.st_size) {
        ssize_t size = read(fd, data+n, st.st_size-n);
        if (size <= 0)
            ok = 0;
        else
            n += size;
    }
    close(fd);
    if (ok) {
        /* A ring buffer may contain padding or a corrupted fragment. */
        for (size_t i = 0; i < n; ++i)
            if (!data[i])
                data[i] = '\n';
        data[n] = 0;
        summarize_record(data, kind, index);
    }
    for (volatile char *p = data; p < data+n; ++p)
        *p = 0;
    return ok ? 1 : -1;
}

static void review_crash(void) {
    unsigned records = 0, errors = 0;
    int mounted = !mkdir(STORE_DIR, 0700) &&
                  !mount("pstore", STORE_DIR, "pstore", MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC | MS_NOATIME, NULL);
    int dir = mounted ? open(STORE_DIR, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW) : -1;
    if (dir >= 0) {
        /* 4 MiB reserved, 256 KiB per record. Never enumerate other backends. */
        for (int i = -1; i < 16; ++i) {
            int rc = i < 0 ? read_record(dir, "console", 0) : read_record(dir, "dmesg", i);
            records += rc == 1;
            errors += rc < 0;
        }
        close(dir);
    }
    int detached = mounted && !umount2(STORE_DIR, MNT_DETACH);
    say("PSTORE mounted=%d opened=%d records=%u errors=%u detached=%d\n",
        mounted, dir >= 0, records, errors, detached);
    if (mounted && !detached)
        reboot_loader();
}
#endif
