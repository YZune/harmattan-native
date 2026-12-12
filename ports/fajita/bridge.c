/* Local X11 surface on msmdrmfb and legacy core pointer events for PR1.3. */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/Xatom.h>
#include <X11/Xproto.h>
#include <X11/extensions/XTest.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/fb.h>
#include <linux/kd.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include "touch.h"
#include "contacts.h"
#include "windows.h"

#define STRIDE_MAX 4608
_Alignas(16) static unsigned char back[STRIDE_MAX * H], frame[STRIDE_MAX * H];
static int stride, fb, vt, updates, real_events;
static unsigned last_hash;
static long ready;
static struct touch finger;
static struct contacts panel;

/* Recover the selected type-B slot and the axes the kernel may suppress on
 * the next contact. Never continue a gesture across an evdev overrun. */
static int read_slots(int fd) {
    struct input_absinfo info;
    if (ioctl(fd, EVIOCGABS(ABS_MT_SLOT), &info) || info.minimum != 0 || info.maximum < 0 ||
        info.maximum >= SLOT_CAP || !init_contacts(&panel, info.maximum + 1, info.value))
        return 0;
    int ids[SLOT_CAP + 1] = {ABS_MT_TRACKING_ID};
    int x[SLOT_CAP + 1] = {ABS_MT_POSITION_X}, y[SLOT_CAP + 1] = {ABS_MT_POSITION_Y};
    unsigned size = sizeof(int) * (panel.count + 1);
    if (ioctl(fd, EVIOCGMTSLOTS(size), ids) < 0 || ioctl(fd, EVIOCGMTSLOTS(size), x) < 0 ||
        ioctl(fd, EVIOCGMTSLOTS(size), y) < 0)
        return 0;
    for (int i = 0; i < panel.count; ++i) {
        panel.slot[i] = (struct point){ids[i + 1], x[i + 1], y[i + 1]};
        panel.ignore |= ids[i + 1] >= 0;
    }
    if (!panel.ignore)
        finger.state = IDLE;
    printf("SLOTS count=%d selected=%d held=%d\n", panel.count, panel.current, panel.ignore);
    return 1;
}

static long msec(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

#ifndef DIAGNOSTIC
#include "sysread.h"
#include "key_device.h"
#include "panel.h"
#include "recovery.h"
#ifdef PANEL_STATE
#include <stdarg.h>
#include "panel_read.h"
static void report_to_init(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
}
#endif
#endif

static int find_touch(void) {
    for (int i = 0; i < 24; i++) {
        char path[128], name[128] = {0};
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0)
            continue;
        if (ioctl(fd, EVIOCGNAME(sizeof name - 1), name) < 0 || strcmp(name, "Synaptics S3706B")) {
            close(fd);
            continue;
        }
        struct input_absinfo x = {0}, y = {0};
        if (ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x) ||
            ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y) || x.minimum || y.minimum ||
            x.maximum != W - 1 || y.maximum != H - 1 || !read_slots(fd)) {
            close(fd);
            return -1;
        }
        printf("INPUT %s %s max=%dx%d\n", name, path, x.maximum, y.maximum);
        return fd;
    }
    return -1;
}

static int open_panel(void) {
    fb = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    vt = open("/dev/tty1", O_RDWR | O_NOCTTY | O_CLOEXEC);
    struct fb_var_screeninfo v = {0};
    struct fb_fix_screeninfo f = {0};
    if (fb < 0 || vt < 0 || ioctl(fb, FBIOGET_VSCREENINFO, &v) ||
        ioctl(fb, FBIOGET_FSCREENINFO, &f))
        return 0;
    stride = f.line_length;
    return v.xres == W && v.yres == H && v.bits_per_pixel == 32 && !v.xoffset && !v.yoffset &&
           v.red.offset == 16 && v.green.offset == 8 && !v.blue.offset && stride >= W * 4 &&
           stride <= STRIDE_MAX && !(stride % 4) && f.smem_len >= (unsigned)(H * stride);
}

static unsigned rgbhash(const XImage *im, int *different) {
    unsigned hash = 2166136261u, first = *(unsigned *)im->data & 0xffffff;
    int n = 0;
    for (int y = 0; y < HEIGHT; y++) {
        const unsigned *row = (const unsigned *)(im->data + y * im->bytes_per_line);
        for (int x = 0; x < WIDTH; x++) {
            unsigned pixel = row[x] & 0xffffff;
            n += pixel != first;
            hash = (hash ^ pixel) * 16777619u;
        }
    }
    *different = n;
    return hash;
}

static int show(const XImage *im) {
    static int map[W], initialized;
    if (!initialized) {
        for (int x = 0; x < W; x++)
            map[x] = ui_x(x);
        initialized = 1;
    }
    int previous = -1;
    for (int y = TOP; y < TOP + VIEW; y++) {
        unsigned *dest = (unsigned *)(frame + y * stride);
        int sy = ui_y(y);
        if (sy == previous)
            memcpy(dest, frame + (y - 1) * stride, W * 4);
        else {
            const unsigned *row = (const unsigned *)(im->data + sy * im->bytes_per_line);
            for (int x = 0; x < W; x++)
                dest[x] = 0xff000000 | row[map[x]];
            previous = sy;
        }
    }
    int n = H * stride;
    if (lseek(fb, 0, SEEK_SET) || write(fb, frame, n) != n || lseek(fb, 0, SEEK_SET) ||
        read(fb, back, n) != n)
        return 0;
    for (int y = 0; y < H; y++)
        if (memcmp(frame + y * stride, back + y * stride, W * 4))
            return 0;
    return 1;
}

/* A coarse non-black check of the verified fb0 copy. Report just one bit,
 * never the pixels or their positions. This says nothing about panel light. */
static int frame_has_content(void) {
    int visible = 0;
    for (int y = TOP; y < TOP + VIEW; y += 16) {
        const unsigned *row = (const unsigned *)(back + y * stride);
        for (int x = 0; x < W; x += 16)
            if ((row[x] & 0xe0e0e0) && ++visible >= 80)
                return 1;
    }
    return 0;
}

static int present_frame(const char *refresh) {
    XImage *im = XGetImage(d, root, 0, 0, WIDTH, HEIGHT, AllPlanes, ZPixmap);
    if (!im)
        return 0;
    int valid = im->bits_per_pixel == 32 && im->byte_order == LSBFirst &&
                im->bytes_per_line >= WIDTH * 4 && im->red_mask == 0xff0000 &&
                im->green_mask == 0xff00 && im->blue_mask == 255;
    if (valid) {
        int distinct = 0;
        unsigned hash = rgbhash(im, &distinct);
        if ((ready || (win[DESKTOP] && distinct > 3)) && (refresh || hash != last_hash)) {
            if (!ready && ioctl(vt, KDSETMODE, KD_GRAPHICS))
                valid = 0;
            if (valid && show(im)) {
                if (!ready)
                    ready = msec();
                last_hash = hash;
                updates++;
                if (updates == 1 || updates % 50 == 0)
                    printf("PRESENT updates=%d contacts=%d\n", updates, real_events);
                if (refresh)
                    printf("REFRESH phase=%s updates=%d content=%d\n", refresh, updates,
                           frame_has_content());
            } else
                valid = 0;
        }
    }
    XDestroyImage(im);
    return valid;
}

/* Ignore multi-touch sequences for this single-pointer UI rather than
 * releasing an application action on behalf of a second finger. */
static int physical(int input) {
    struct input_event ev[128];
    static int dropped;
    ssize_t n = read(input, ev, sizeof ev);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return 1;
    if (n <= 0 || n % sizeof ev[0])
        return 0;
    for (int i = 0; i < (int)(n / sizeof ev[0]); i++) {
        struct input_event e = ev[i];
        if (e.type == EV_SYN && e.code == SYN_DROPPED) {
            if (ready)
                handle(cancel_touch(&finger), &finger);
            dropped = 1;
            continue;
        }
        if (dropped) {
            if (e.type == EV_SYN && e.code == SYN_REPORT) {
                dropped = 0;
                if (!read_slots(input))
                    return 0;
            }
            continue;
        }
        if (e.type == EV_ABS) {
            if (e.code == ABS_MT_SLOT && !select_slot(&panel, e.value))
                return 0;
            if (e.code == ABS_MT_TRACKING_ID) {
                tracking_id(&panel, e.value);
                if (e.value >= 0) {
                    real_events++;
                    if (real_events <= 10 || real_events % 10 == 0)
                        printf("CONTACT count=%d ready=%d\n", real_events, ready != 0);
                }
            }
            if (e.code == ABS_MT_POSITION_X)
                panel.slot[panel.current].x = e.value;
            if (e.code == ABS_MT_POSITION_Y)
                panel.slot[panel.current].y = e.value;
        }
        if (e.type != EV_SYN || e.code != SYN_REPORT)
            continue;
#ifdef DIAGNOSTIC
        if (real_events)
            return 1;
#else
        handle(route_contacts(&panel, &finger, ready != 0), &finger);
#endif
    }
    return 1;
}

#ifdef DIAGNOSTIC
static int present(void) { return present_frame(NULL); }
#include "capture.h"
#include "replay.h"
#endif

int main(int argc, char **argv) {
#ifdef DIAGNOSTIC
    if (argc != 2 || strcmp(argv[1], "--automatic"))
        return 1;
#ifdef APP_CYCLE
    const long limit = 100000;
#else
    const long limit = 90000;
#endif
#else
    if (argc != 2 || strcmp(argv[1], "--interactive"))
        return 1;
    const long limit = 120000;
#endif
    setvbuf(stdout, NULL, _IONBF, 0);
    alarm(limit / 1000 + 5);
    for (int i = 0; !d && i < 50; i++) {
        d = XOpenDisplay(":0");
        if (!d)
            usleep(50000);
    }
    if (!d) {
        printf("No X display\n");
        return 2;
    }
    XSetErrorHandler(xerror);
    root = DefaultRootWindow(d);
    if (!stacking_init()) {
        printf("Window manager setup failed\n");
        return 13;
    }
    if (!open_panel()) {
        printf("Panel geometry unavailable\n");
        return 3;
    }
    int input = find_touch();
    if (input < 0) {
        printf("Touch input unavailable\n");
        return 4;
    }
    printf("DISPLAY stride=%d view=%dx%d y=%d\n", stride, W, VIEW, TOP);
    int marker = open("/tmp/stacking-ready", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
    if (marker < 0)
        return 12;
    close(marker);
    long start = msec(), next = 0, inspect_at = 0;
    int status = 0;
#ifndef DIAGNOSTIC
    struct recovery wake = {.fd = key_device("Volume keys")};
    printf("WAKE_KEY available=%d\n", wake.fd >= 0);
#endif
    while (msec() < start + limit) {
        long now = msec();
        if (now >= inspect_at && !sliding) {
            inspect();
            inspect_at = now + 160;
        }
        if (!physical(input)) {
            printf("Input error\n");
            status = 5;
            break;
        }
        if (now < next) {
            usleep(4500);
            continue;
        }
        const char *refresh = NULL;
#ifndef DIAGNOSTIC
        int idle = !sliding && finger.state == IDLE && panel.primary < 0 && !panel.ignore;
        refresh = refresh_display(&wake, fb, now, ready, idle, start + limit - now);
#endif
        if (!present_frame(refresh)) {
            printf("Frame readback failed\n");
            status = 6;
            break;
        }
#ifdef PANEL_STATE
        if (refresh)
            report_dcs(refresh, report_to_init);
#endif
        if (!ready && now - start > 12500) {
            printf("Home timeout\n");
            status = 7;
            break;
        }
#ifdef DIAGNOSTIC
        if (real_events) {
            printf("Physical contact stopped replay\n");
            status = 8;
            break;
        }
        if (ready) {
            int result = replay(now);
            if (result) {
                status = result == 1 ? 0 : 9;
                break;
            }
        }
#endif
        next = now + (sliding ? 21 : (finger.state == FORWARD ? 32 : 64));
    }
#ifdef DIAGNOSTIC
    if (!complete && !status)
        status = 10;
#else
    if (wake.fd >= 0)
        close(wake.fd);
#endif
    /* Let Qt drop the check window before it is destroyed on disconnect. */
    XDeleteProperty(d, root, XInternAtom(d, "_NET_SUPPORTING_WM_CHECK", False));
    XDeleteProperty(d, root, XInternAtom(d, "_NET_SUPPORTED", False));
    XSync(d, False);
    usleep(60000);
    if (!ready || !updates || errors)
        status = 11;
    printf("END status=%d updates=%d touch=%d swipes=%d cancelled=%d errors=%d\n", status, updates,
           real_events, returning, restored, errors);
    ioctl(vt, KDSETMODE, KD_TEXT);
    close(fb);
    close(input);
    close(vt);
    return status;
}
