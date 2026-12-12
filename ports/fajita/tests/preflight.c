/* The preflight has no calibration, state writer or RMTFS launcher.
 * Drive the real preflight loop with fake, read-only observations. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "../radio.h"

#define FW "qcom/sdm845/oneplus6/"
#define IPA_DEVICE "/fake/ipa"
static struct radio_services services;
static int qrtr_fd = -1, loads, reads;

static int running(pid_t pid) { return pid == 8 || pid == 9; }
static int remote_is(const char *fw, const char *state) {
    return !strcmp(fw, FW "adsp.mbn") && !strcmp(state, "running");
}
static int ipa_link(void) { return 0; }
static int no_wifi(const char *path, int mode) {
    assert(!strcmp(path, "/sys/class/net/wlan0") && mode == F_OK);
    errno = ENOENT;
    return -1;
}
static int rmtfs_window(void) { return 1; }
static int modules(const char *group) {
    assert(loads < 2 && !strcmp(group, loads ? "ipa" : "modem"));
    dprintf(1, "DRIVER group=%s count=%d errno=0\n", group, loads ? 1 : 2);
    ++loads;
    return 1;
}
static int find_offline_modem(void) { return loads == 1; }
static int mss_attr(const char *name, const char *value) {
    return (!strcmp(name, "state") && !strcmp(value, "offline")) ||
           (!strcmp(name, "recovery") && !strcmp(value, "enabled"));
}
static int attr_is(const char *path, const char *value) {
    return !strcmp(path, IPA_DEVICE "/version") && !strcmp(value, "3.5.1");
}
static int watch_services(void) {
    assert(loads == 2 && qrtr_fd == -1);
    qrtr_fd = 17;
    return 1;
}
static int read_services(void) {
    assert(qrtr_fd == 17);
    ++reads;
    return 1;
}
static int close_watch(int fd) {
    assert(fd == 17);
    qrtr_fd = -1;
    return 0;
}
#define access no_wifi
#define close close_watch
#include "../modem_preflight.h"

int main(void) {
    modem_preflight(11999, 0, 1, 8, 9);
    modem_preflight(12000, 0, 0, 8, 9);
    assert(!loads && !reads);
    services = (struct radio_services){HOST_PREREQS, RADIO_LOOKUPS - 1};
    modem_preflight(12500, 0, 1, 8, 9);
    assert(loads == 2 && reads == 1);
    ++services.listings;
    for (long ms = 13000; ms <= 73000; ms += 100)
        modem_preflight(ms, 0, 1, 8, 9);
    assert(reads == 602);
    services.present |= RMTFS; /* An unexpected registration is terminal. */
    modem_preflight(73100, 0, 1, 8, 9);
    services.present = HOST_PREREQS;
    modem_preflight(85000, 0, 1, 8, 9);
    assert(loads == 2 && reads == 603 && qrtr_fd == -1);
}
