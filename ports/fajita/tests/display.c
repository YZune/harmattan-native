/* Run the production wake sequence with no device files or real ioctls. */
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

enum { O_RDWR = 1, O_CLOEXEC = 2, FBIOBLANK = 11, FB_BLANK_POWERDOWN = 4, FB_BLANK_UNBLANK = 0 };
enum fault { NONE, MODEL, NAME, SIZE, LINK, MODE, OPEN, DOWN, STILL_ON, UP, STILL_OFF, DISABLED };
static enum fault fault;
static int opens, calls, closes;
static long now;
static char result[150];

static void say(const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    vsnprintf(result, sizeof result, fmt, args);
    va_end(args);
}
static long ms(void) { return now; }
static int test_sleep(unsigned us) {
    assert((calls == 1 && us == 260000) || (calls == 2 && us == 200000));
    now += us / 1000;
    return 0;
}
static int test_open(const char *path, int flags) {
    assert(!strcmp(path, "/dev/fb0") && flags == (O_RDWR | O_CLOEXEC));
    opens++;
    return fault == OPEN ? -1 : 8;
}
static int test_ioctl(int fd, unsigned long op, unsigned long value) {
    assert(fd == 8 && op == FBIOBLANK && !closes);
    assert((calls == 0 && value == FB_BLANK_POWERDOWN) ||
           (calls == 1 && value == FB_BLANK_UNBLANK));
    calls++;
    if (fault == (calls == 1 ? DOWN : UP)) {
        errno = EIO;
        return -1;
    }
    return 0;
}
static int test_close(int fd) {
    assert(fd == 8 && calls == 2);
    return closes++;
}
static int get(const char *path, char *buf, size_t size);
#define open test_open
#define close test_close
#define ioctl test_ioctl
#define usleep test_sleep
#include "../display.h"

static int get(const char *path, char *buf, size_t size) {
    const char *value = NULL;
    if (!strcmp(path, "/proc/device-tree/model"))
        value = fault == MODEL ? "OnePlus 6" : "OnePlus 6T";
    if (!strcmp(path, "/sys/class/graphics/fb0/name"))
        value = fault == NAME ? "simple" : "msmdrmfb";
    if (!strcmp(path, "/sys/class/graphics/fb0/virtual_size"))
        value = fault == SIZE ? "1080,2280" : "1080,2340";
    if (!strcmp(path, DSI "/status"))
        value = fault == LINK ? "disconnected" : "connected";
    if (!strcmp(path, DSI "/modes"))
        value = fault == MODE ? "unknown" : "1080x2340";
    if (!strcmp(path, DSI "/dpms"))
        value = calls == 1 ? (fault == STILL_ON ? "On" : "Off") : (fault == STILL_OFF ? "Off" : "On");
    if (!strcmp(path, DSI "/enabled"))
        value = fault == DISABLED ? "disabled" : "enabled";
    assert(value && strlen(value) < size);
    strcpy(buf, value);
    return 0;
}

int main(void) {
    for (fault = NONE; fault <= DISABLED; fault++) {
        now = opens = calls = closes = 0;
        assert(cycle_display() == (fault == NONE));
        if (fault >= MODEL && fault <= OPEN) {
            assert(opens == (fault == OPEN) && !calls && !closes);
        } else {
            /* Even an unsuccessful blank must be followed by unblank. */
            assert(opens == 1 && calls == 2 && closes == 1 && now == 460);
        }
        if (fault == NONE)
            assert(!strcmp(result, "DISPLAY_CYCLE down=0 off=1 up=0 on=1 elapsed=460\n"));
    }
    return 0;
}
