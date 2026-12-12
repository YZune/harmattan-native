/* Exercise the display identity, lifecycle counts and probe reporting without a phone. */
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

enum { OK, LINK, BAD_DRIVER, TRUNCATED, PREPARE, ENABLE, DISCONNECTED, POWER, NO_DCS } fault;
static int probes;
static char report[192];
static void say(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(report, sizeof report, fmt, ap);
    va_end(ap);
}
static ssize_t fake_readlink(const char *path, char *out, size_t limit) {
    assert(!strcmp(path, "/sys/bus/mipi-dsi/devices/ae94000.dsi.0/driver"));
    if (fault == LINK)
        return -1;
    if (fault == TRUNCATED)
        return limit;
    const char *s = fault == BAD_DRIVER ? "../../drivers/not-fajita-ams641rw" :
                                         "../../drivers/fajita-ams641rw";
    assert(strlen(s) < limit);
    memcpy(out, s, strlen(s));
    return (ssize_t)strlen(s);
}
static int get(const char *path, char *buf, size_t size);
#define readlink fake_readlink
#define FAJITA_AMS641RW 1
#include "../display.h"
#include "../panel_read.h"

static int get(const char *path, char *buf, size_t size) {
    const char *value = NULL;
    if (!strcmp(path, "/sys/module/fajita_ams641rw/parameters/prepared"))
        value = fault == PREPARE ? "2" : "1";
    if (!strcmp(path, "/sys/module/fajita_ams641rw/parameters/enabled"))
        value = fault == ENABLE ? "0" : "1";
    if (!strcmp(path, "/proc/device-tree/model"))
        value = "OnePlus 6T";
    if (!strcmp(path, "/sys/class/graphics/fb0/name"))
        value = "msmdrmfb";
    if (!strcmp(path, "/sys/class/graphics/fb0/virtual_size"))
        value = "1080,2340";
    if (!strcmp(path, DSI "/status"))
        value = fault == DISCONNECTED ? "disconnected" : "connected";
    if (!strcmp(path, DSI "/modes"))
        value = "1080x2340";
    if (!strcmp(path, DSI "/dpms"))
        value = fault == POWER ? "Off" : "On";
    if (!strcmp(path, DSI "/enabled"))
        value = "enabled";
    if (!strcmp(path, PANEL_STATUS)) {
        probes++;
        if (fault == NO_DCS)
            return -1;
        value = "seq=1 mode=159 control=-22 level=512";
    }
    assert(value && strlen(value) < size);
    strcpy(buf, value);
    return 0;
}

int main(void) {
    for (fault = OK; fault <= NO_DCS; ++fault) {
        probes = 0;
        assert(panel_initialized() == (fault == OK || fault == NO_DCS));
        if (fault == OK)
            assert(!strcmp(report, "DISPLAY_INIT driver=ams641rw bound=1 prepared=1 enabled=1 active=1\n"));
        report_dcs("online", say);
        if (fault == DISCONNECTED || fault == POWER)
            assert(!probes && !strcmp(report, "DCS phase=online inactive\n"));
        else if (fault == NO_DCS)
            assert(probes == 1 && !strcmp(report, "DCS phase=online unavailable\n"));
        else
            assert(probes == 1 && !strcmp(report, "DCS phase=online seq=1 mode=159 control=-22 level=512\n"));
    }
    return 0;
}
