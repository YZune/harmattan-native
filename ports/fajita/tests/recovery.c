/* Run the real interactive wake logic without real hardware. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>

enum { O_WRONLY = 1, O_CLOEXEC = 2, O_NOFOLLOW = 4, EV_SYN = 0, SYN_REPORT = 0,
       EV_KEY = 1, SYN_DROPPED = 3, KEY_VOLUMEUP = 115 };
struct input_event { unsigned type, code; int value; };
static struct input_event input[8];
static int count, key_closed, opened, writes, commits;
static long now;
static char current[5] = "1023";
enum { OK, MODEL, ASLEEP, MAXIMUM, POWER, OPEN, SHORT, IO, MISMATCH,
       GEOMETRY, OFFSET, DEPTH, VIRTUAL, WRAP, QUERY_FAIL, COMMIT_FAIL, MOVED } fault;
enum { FBIOGET_VSCREENINFO = 10, FBIOPAN_DISPLAY = 11, FB_VMODE_YWRAP = 256 };
struct fb_var_screeninfo {
    unsigned xres, yres, xres_virtual, yres_virtual, xoffset, yoffset, bits_per_pixel, vmode;
};
static long msec(void) { return now; }
static int is_fajita_panel(void) { return fault != MODEL; }
static int display_active(void) { return fault != ASLEEP; }
static int test_ioctl(int fd, int op, struct fb_var_screeninfo *v) {
    assert(fd == 7);
    if (op == FBIOGET_VSCREENINFO) {
        if (fault == QUERY_FAIL) {
            errno = EIO;
            return -1;
        }
        *v = (struct fb_var_screeninfo){1080, fault == GEOMETRY ? 2280 : 2340,
            1080, fault == VIRTUAL ? 4680 : 2340, fault == OFFSET, 0,
            fault == DEPTH ? 16 : 32, fault == WRAP ? FB_VMODE_YWRAP : 0};
        return 0;
    }
    assert(op == FBIOPAN_DISPLAY && !v->xoffset && !v->yoffset && v->xres == 1080 &&
           v->yres == 2340 && v->yres_virtual == 2340 && v->bits_per_pixel == 32 && !v->vmode);
    commits++;
    if (fault == COMMIT_FAIL) {
        errno = EBUSY;
        return -1;
    }
    if (fault == MOVED)
        v->xoffset = 1;
    now += 20;
    return 0;
}
static int field_is(const char *, const char *);
static int test_open(const char *, int);
static ssize_t test_write(int fd, const void *v, size_t n) {
    assert(fd == 8 && opened && n == 3);
    writes++;
    if (fault == SHORT)
        return 2;
    if (fault == IO) {
        errno = EBUSY;
        return -1;
    }
    memcpy(current, v, n);
    current[n] = 0;
    return n;
}
static int test_close(int fd) {
    if (fd == 9) {
        assert(!key_closed);
        key_closed++;
    } else {
        assert(fd == 8 && opened);
        opened--;
    }
    return 0;
}
static ssize_t test_read(int fd, void *v, size_t n) {
    assert(fd == 9 && !key_closed && n >= sizeof input);
    if (count < 0)
        return 1;
    if (!count) {
        errno = EAGAIN;
        return -1;
    }
    size_t bytes = count * sizeof *input;
    memcpy(v, input, bytes);
    count = 0;
    return bytes;
}
#define open test_open
#define close test_close
#define write test_write
#define read test_read
#define ioctl test_ioctl
#define WITH_MCOMPOSITOR 1
#include "../recovery.h"

static int test_open(const char *path, int flags) {
    assert(!strcmp(path, "/sys/class/backlight/ae94000.dsi.0/brightness"));
    assert(flags == (O_WRONLY | O_CLOEXEC | O_NOFOLLOW) && !opened);
    if (fault == OPEN) {
        errno = EACCES;
        return -1;
    }
    opened++;
    return 8;
}
static int field_is(const char *path, const char *match) {
    if (!strcmp(path, BACKLIGHT "/max_brightness"))
        return fault != MAXIMUM && !strcmp(match, "1023");
    if (!strcmp(path, BACKLIGHT "/bl_power"))
        return fault != POWER && !strcmp(match, "0");
    assert(!strcmp(path, BACKLIGHT "/brightness") || !strcmp(path, BACKLIGHT "/actual_brightness"));
    return !strcmp(match, current) && fault != MISMATCH;
}

static void tap(void) {
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 1};
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 0};
}
static struct recovery control = {.fd=9};
static const char *tick(long age, int idle, long left) {
    now = age + 10000;
    return refresh_display(&control, 7, now, 10000, idle, left);
}
int main(void) {
    assert(set_brightness("0") == ENODEV && set_brightness("1023") == ENODEV);
    for (fault = MODEL; fault <= MISMATCH; fault++) {
        int before = writes;
        assert(set_brightness("512") != 0 && !opened);
        assert(writes == before + (fault >= SHORT));
    }
    for (fault = GEOMETRY; fault <= MOVED; fault++) {
        int before = commits;
        assert(recommit_display(7) != 0);
        assert(commits == before + (fault >= COMMIT_FAIL));
    }
    fault = MODEL;
    assert(recommit_display(7) == ENODEV);
    fault = ASLEEP;
    assert(recommit_display(7) == ENODEV);
    fault = OK;
    commits = 0;
    writes = 0;
    tap();
    assert(!refresh_display(&control, 7, 1000, 0, 1, 90000));
    assert(!tick(349, 1, 90000) && !writes);
    const char *first = tick(350, 1, 90000);
    assert(!strcmp(first, "first") && writes == 1 && !strcmp(current, "480"));
    assert(recovery_frame(&control, first, 0, now));
    assert(tick(366, 1, 90000) == first && writes == 1);
    assert(recovery_frame(&control, first, 0, now));
    struct recovery stuck = control;
    assert(!recovery_frame(&stuck, first, 0, 10850));
    assert(!recovery_frame(&stuck, first, 1, 10851));
    assert(tick(385, 1, 90000) == first && writes == 1);
    assert(recovery_frame(&control, first, 1, now) && !control.deferred);
    assert(!tick(450, 1, 90000) && writes == 1);
    tap();
    assert(!tick(1899, 1, 90000));
    assert(!strcmp(tick(1900, 1, 90000), "settled") && writes == 2 && !strcmp(current, "512"));
    assert(recovery_frame(&control, "settled", 0, now));
    assert(!strcmp(tick(1920, 1, 90000), "settled") && writes == 2);
    assert(recovery_frame(&control, "settled", 1, now) && !control.deferred);
    assert(!tick(3000, 1, 90000) && !commits);
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 0};
    input[count++] = (struct input_event){EV_KEY, 114, 1};
    input[count++] = (struct input_event){EV_KEY, 114, 0};
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 1};
    input[count++] = (struct input_event){EV_SYN, SYN_DROPPED, 0};
    tap();
    input[count++] = (struct input_event){EV_SYN, SYN_REPORT, 0};
    assert(!tick(3600, 1, 90000));
    tap();
    assert(!tick(3900, 0, 90000) && !commits);
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 1};
    assert(!tick(4100, 1, 90000));
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 2};
    input[count++] = (struct input_event){EV_KEY, KEY_VOLUMEUP, 0};
    tap();
    assert(!strcmp(tick(4200, 1, 90000), "manual") && commits == 1 && !strcmp(current, "480"));
    tap();
    assert(!tick(4669, 1, 90000));
    assert(!strcmp(tick(4670, 1, 90000), "restored") && !strcmp(current, "512"));
    tap();
    assert(!tick(7719, 1, 90000) && !tick(7720, 1, 90000));
    tap();
    assert(!strcmp(tick(8950, 1, 90000), "manual"));
    assert(!strcmp(tick(9450, 1, 90000), "restored"));
    tap();
    assert(!tick(15000, 1, 4000));
    tap();
    assert(!strcmp(tick(18000, 1, 90000), "manual"));
    assert(!strcmp(tick(18500, 1, 90000), "restored"));
    tap();
    assert(!tick(30000, 1, 90000) && writes == 8 && commits == 3);
    count = -1;
    assert(!tick(31000, 1, 90000) && control.fd == -1 && key_closed == 1);
    return 0;
}
