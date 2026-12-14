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
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <limits.h>
#include "touch.h"
#include "contacts.h"
#include "windows.h"
#include "presentation.h"

#define STRIDE_MAX 4608
_Alignas(16) static unsigned char back[STRIDE_MAX * H], frame[STRIDE_MAX * H];
static int stride, fb, vt, updates, real_events;
#if !defined(WITH_HARDWARE) || defined(UI_CHECK)
static unsigned last_hash;
#endif
static long ready;
static struct touch finger;
static struct contacts panel;
#ifdef WITH_RETAIL_UI
#include "lock_session.h"
#endif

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
#ifdef WITH_RETAIL_UI
#include "page_flip.h"
#endif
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

#ifdef WITH_HARDWARE
#include "volume.h"
#include "compose.h"
static int indicator = -1, media_active, level_frames;
static unsigned opacity;
#ifdef UI_CHECK
static int observed_volume = -1;
#endif

static int read_level(long now) {
    char text[48];
    int level, playing;
    long until;
    int last = indicator;
    unsigned alpha = opacity;
    opacity = 0;
    if (!get(VOLUME_STATUS, text, sizeof text) &&
        sscanf(text, "%d %d %ld", &level, &playing, &until) == 3 &&
        level >= 0 && level <= 5 && (playing == 0 || playing == 1)) {
        indicator = now < until && until - now <= VOLUME_HOLD_MS ? level : -1;
        if (indicator >= 0)
            opacity = until - now >= 160 ? 255 : (until - now) * 255 / 160;
        media_active = playing;
#ifdef UI_CHECK
        /* This record is written by the hardware service, independent of
         * the menu's own cached value. Only report actual level changes. */
        if (observed_volume != level) {
            printf("MAIN_VOLUME %s=%d\n", observed_volume < 0 ? "read" : "set", level);
            observed_volume = level;
        }
#endif
    } else {
        indicator = -1;
        media_active = 0;
#ifdef APPS_CHECK
        observed_volume = -1;
#endif
    }
    return last != indicator || alpha != opacity;
}

static void adjust_light(struct light *l, long now, long left, int active, int refreshed) {
    char buf[4];
    int pref = 0;
    if (now >= l->poll) {
        if (!get("/run/brightness", buf, sizeof buf) && !buf[1])
            pref = buf[0] - '0';
        l->poll = now + 300;
    }
    int level = target_light(l, now, left, active, refreshed, pref);
#ifdef WITH_RETAIL_UI
    level = lock_light(level, guard.phase == LOCKED, guard.standby ? STANDBY_MS : now - l->activity, left);
#endif
    if (level != l->applied && !refreshed) {
        int err = set_brightness(levels[level-1]);
        if (err || !(l->seen & (1 << level)))
            printf("LIGHT target=%s status=%d\n", levels[level-1], err);
        l->seen |= 1 << level;
        /* Never continuously retry a failing write. */
        l->applied = level;
    }
}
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

static void scale_cpu(const XImage *im) {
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
}

#ifdef WITH_HARDWARE
#include "frame_time.h"
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
static long x_read_us;
#endif
#include "adreno.h"
_Alignas(16) static unsigned char previous[2 * SURFACE_BYTES], composite[SURFACE_BYTES];
static struct scene view = {.level = -1};
static int unverified;
static unsigned requested;

static XImage logical_reference(void) {
    int layers = view.pair || view.level >= 0;
    if (layers)
        compose_reference(composite, previous, view);
    return (XImage){.data = (char *)(layers ? composite : previous), .bytes_per_line = WIDTH * 4};
}

static void scale_reference(void) {
    XImage shadow = logical_reference();
    scale_cpu(&shadow);
}
#endif

static int readback(const unsigned char *pixels) {
#ifdef WITH_HARDWARE
    long checking = frame_us();
#endif
    int n = H * stride;
#ifdef WITH_RETAIL_UI
    if (pages.fd >= 0) {
        if (!read_page(back))
            return 0;
    } else
#endif
    if (lseek(fb, 0, SEEK_SET) || read(fb, back, n) != n)
        return 0;
    for (int y = 0; y < H; y++)
        if (!same_pixels(pixels + y * stride, back + y * stride, W * 4))
            return 0;
#ifdef WITH_HARDWARE
    totals.check_us += frame_us() - checking;
    ++totals.checks;
    unverified = 0;
#endif
    return 1;
}

static int write_rows(const unsigned char *pixels, struct rows rows) {
#ifdef WITH_RETAIL_UI
    if (pages.fd >= 0)
        return flip_rows(pixels, rows);
#endif
    int offset = rows.begin * stride, n = (rows.end - rows.begin) * stride;
    return lseek(fb, offset, SEEK_SET) == offset && write(fb, pixels + offset, n) == n;
}

#ifdef WITH_HARDWARE
#include "scanout.h"
#ifdef WITH_RETAIL_UI
#include "cards.h"
#endif
#endif

/* A coarse non-black check of the verified display copy. Report just one bit,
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

#ifdef WITH_MCOMPOSITOR
/* A banner can map over an unpainted compositor surface while Home is
 * starting. Wait for content in the body before revealing the panel. */
static int body_painted(const XImage *im) {
    const unsigned first = *(const unsigned *)(im->data + 184 * im->bytes_per_line) & 0xffffff;
    int count = 0;
    for (int y = 184; y < HEIGHT - 48; y += 4) {
        const unsigned *row = (const unsigned *)(im->data + y * im->bytes_per_line);
        for (int x = 0; x < WIDTH; x += 4)
            if ((row[x] & 0xffffff) != first && ++count >= 512)
                return 1;
    }
    return 0;
}
#endif

#ifdef MOTION_CHECK
#include "motion_sample.h"
#endif

static int render_frame(const char *refresh, int snapshot) {
#ifdef WITH_HARDWARE
    if (!retire_frames(refresh || snapshot ? 0 : FRAME_SLOTS))
        return 0;
#ifdef WITH_MCOMPOSITOR
    if (overlay_pending)
        return !snapshot;
#endif
    long source = frame_us();
    unsigned bypasses = layers.bypasses;
    int paired = layer_frame(previous, ready && gpu_frames && !gpu_off && damage);
    XImage *im = paired ? NULL : desktop_image();
#ifdef WITH_MCOMPOSITOR
    /* Do not let a transient root exposure reach either the CPU shadow
     * or the flip queue. A requested readback must never pass on old data. */
    if (im && !overlay_ready()) {
        release_image(im);
        return !snapshot;
    }
#endif
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
    x_read_us += frame_us() - source;
#endif
#else
    XImage *im = XGetImage(d, root, 0, 0, WIDTH, HEIGHT, AllPlanes, ZPixmap);
#endif
    int valid = im && im->bits_per_pixel == 32 && im->byte_order == LSBFirst &&
                im->bytes_per_line >= WIDTH * 4 && im->red_mask == 0xff0000 &&
                im->green_mask == 0xff00 && im->blue_mask == 255;
#ifdef WITH_HARDWARE
    valid |= paired;
#else
    if (!im)
        return 0;
#endif
    if (valid) {
        int distinct = 0;
#ifdef WITH_HARDWARE
        int repaint = !ready || refresh;
        int check = repaint || snapshot;
        if (!ready) {
            rgbhash(im, &distinct);
#ifdef WITH_MCOMPOSITOR
            if (!body_painted(im))
                distinct = 0;
#endif
        }
#ifdef MOTION_CHECK
        int sampled = !snapshot && im && sample_moving_image(im);
        if (sampled)
            snapshot = check = 1;
#endif
        struct scene target = {.level = ready ? indicator : -1, .opacity = ready ? opacity : 0};
        struct rows rows = {0, 0};
        if (paired) {
            ++layers.samples;
            target.pair = layers.serial;
            target.dx = layers.x;
            target.dy = layers.y;
            if (repaint || target.pair != view.pair || target.dx != view.dx || target.dy != view.dy) {
                rows = repaint ? (struct rows){0, H} : (struct rows){TOP, TOP + VIEW};
                layers.reuses += target.pair == view.pair;
            }
        } else {
            /* The previous background alone cannot describe a translated
             * framebuffer. A failed capture may also have read just one layer. */
            rows = update_rows(previous, (unsigned char *)im->data, im->bytes_per_line,
                               repaint || view.pair || bypasses != layers.bypasses);
        }
        if (target.level != view.level || target.opacity != view.opacity) {
            int begin = row_boundary(64), end = row_boundary(126);
            if (rows.begin == rows.end || rows.begin > begin)
                rows.begin = begin;
            if (rows.end < end)
                rows.end = end;
        }
        view = target;
        int changed = rows.end > rows.begin;
#ifdef UI_CHECK
        if (snapshot) {
            XImage logical = logical_reference();
            last_hash = rgbhash(&logical, &distinct);
        }
        /* Check the actual composite left by partial updates. A full repaint
         * just before reading fb0 would conceal stale rows in the live path. */
        if (snapshot && !changed) {
            if (!retire_frames(0)) {
                if (im)
                    release_image(im);
                return 0;
            }
            totals.source_us += frame_us() - source;
            long scaling = frame_us();
            scale_reference();
            totals.scale_us += frame_us() - scaling;
            valid = readback(frame);
        }
#endif
#else
        (void)snapshot;
        unsigned hash = rgbhash(im, &distinct);
        int changed = refresh || hash != last_hash;
#endif
        if ((ready || (win[DESKTOP] && distinct > 3)) && changed) {
#ifdef MOTION_CHECK
            if (motion.name && !strcmp(motion.name, "home"))
                pan_observe(&pan_watch, previous);
#endif
#ifdef WITH_HARDWARE
            totals.source_us += frame_us() - source;
#endif
            if (!ready && ioctl(vt, KDSETMODE, KD_GRAPHICS))
                valid = 0;
#ifdef WITH_RETAIL_UI
            if (valid && !ready) {
                int step = open_pages();
                if (step) {
                    printf("KMS unavailable=%d errno=%d\n", step, errno);
                    close_pages();
                }
            }
            if (pages.fd >= 0)
                rows = page_rows(&pages.missed, rows);
#endif
#ifdef WITH_HARDWARE
            if (valid && show(rows, check, source)) {
                ++requested;
#else
            if (valid)
                scale_cpu(im);
            if (valid && write_rows(frame, (struct rows){0, H}) && readback(frame)) {
                last_hash = hash;
                updates++;
                if (updates == 1 || updates % 50 == 0)
                    printf("PRESENT updates=%d contacts=%d\n", updates, real_events);
#endif
                if (!ready)
                    ready = msec();
                if (refresh)
                    printf("REFRESH phase=%s updates=%d content=%d\n", refresh, updates,
                           frame_has_content());
            } else
                valid = 0;
        }
    }
#ifdef WITH_HARDWARE
#ifdef MOTION_CHECK
    if (valid && motion_sampled)
        save_motion();
#endif
    if (im)
        release_image(im);
#else
    XDestroyImage(im);
#endif
    return valid;
}

static int present_frame(const char *refresh) { return render_frame(refresh, 0); }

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
                cancel_input(&finger);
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
#ifdef WITH_HARDWARE
                    if (real_events <= 10 || (real_events <= 1000 && real_events % 10 == 0) ||
                        (real_events <= 20000 && real_events % 250 == 0))
#else
                    if (real_events <= 10 || real_events % 10 == 0)
#endif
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
#if defined(DIAGNOSTIC) || defined(UI_CHECK)
        if (real_events)
            return 1;
#else
        int enabled = ready != 0;
#ifdef WITH_RETAIL_UI
        enabled = enabled && !guard.first;
#endif
        handle(route_contacts(&panel, &finger, enabled), &finger);
#endif
    }
    return 1;
}

#ifdef DIAGNOSTIC
static int present(void) { return present_frame(NULL); }
#include "capture.h"
#include "replay.h"
#endif
#ifdef UI_CHECK
#include "capture.h"
#include "ui_check.h"

/* The isolated replay exports only unsigned counts from Home. */
static void report_cards(void) {
    Atom property = XInternAtom(d, "_FAJITA_CARD_COUNTS", True), type;
    unsigned char *data = NULL;
    int format;
    unsigned long n, rest;
    if (property && XGetWindowProperty(d, root, property, 0, 10, False, XA_CARDINAL,
                                       &type, &format, &n, &rest, &data) == Success &&
        type == XA_CARDINAL && format == 32 && n == 10 && !rest) {
        unsigned long *counts = (unsigned long *)data;
        printf("CARDS cached=%lu filtered=%lu invalidated=%lu gpu=%lu missed=%lu mismatch=%lu "
               "shared=%lu checked=%lu unavailable=%lu native=%lu\n",
               counts[0], counts[1], counts[2], counts[3], counts[4], counts[5], counts[6],
               counts[7], counts[8], counts[9]);
    }
    if (data)
        XFree(data);
}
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
#ifdef UI_CHECK
    if (argc != 2 || strcmp(argv[1], "--ui-check"))
#else
    if (argc != 2 || strcmp(argv[1], "--interactive"))
#endif
        return 1;
#ifdef WITH_HARDWARE
#ifdef WITH_RESIDENT
    int installed = !access("/run/resident", F_OK);
    const long limit = installed ? LONG_MAX / 2 : UI_SECONDS * 1000L;
#else
    const long limit = UI_SECONDS * 1000L;
#endif
#else
    const long limit = 120000;
#endif
#endif
    setvbuf(stdout, NULL, _IONBF, 0);
#ifdef WITH_RESIDENT
    if (!installed)
#endif
        alarm(limit / 1000 + 5);
#ifdef WITH_HARDWARE
#ifdef WITH_RETAIL_UI
    card_server.fd = card_endpoint();
#endif
    if (!XInitThreads())
        return 13;
#endif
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
#ifdef WITH_HARDWARE
    printf("GPU damage=%d\n", start_damage());
    printf("GPU shm=%d\n", attach_surface(1000));
    struct light light = {.selected = 4, .applied = 4};
    int previous_contacts = 0;
    long responsive = start + 14000, phase = 0;
    int idle_poll = 0;
    FILE *deadline = fopen("/run/ui-until", "we");
    if (deadline) {
#ifdef WITH_RESIDENT
        fprintf(deadline, "%ld\n", installed ? 0L : start + limit);
#else
        fprintf(deadline, "%ld\n", start + limit);
#endif
        fclose(deadline);
    }
#endif
#ifndef DIAGNOSTIC
    struct recovery wake = {.fd = key_device("Volume keys")};
    printf("WAKE_KEY available=%d\n", wake.fd >= 0);
#endif
    while (msec() < start + limit) {
        long now = msec();
#ifdef WITH_HARDWARE
        if (!retire_frames(FRAME_SLOTS)) {
            status = 6;
            break;
        }
#endif
#ifdef WITH_RETAIL_UI
        if (gpu_frames && !gpu_off && !card_server.started)
            start_cards();
        if (gpu_off)
            stop_cards();
        if (now >= next && settle.kind)
            settle_slide(now, 0);
#endif
        int inspect_now = now >= inspect_at;
#ifdef WITH_HARDWARE
        /* Each inspection queries every top-level window. Root structure
         * changes still wake us immediately during a drag. Defer only the
         * periodic scan for legacy clients until the contact is released. */
        if (finger.state != IDLE && now < inspect_at + 1000)
            inspect_now = 0;
        inspect_now |= !sliding && now >= next && XPending(d);
#endif
        if (!sliding && inspect_now) {
            inspect();
            inspect_at = now + 160;
        }
        if (!physical(input)) {
            printf("Input error\n");
            status = 5;
            break;
        }
#ifdef UI_CHECK
        if (real_events) {
            printf("UI_TEST stopped=contact\n");
            status = 8;
            break;
        }
        if (ready)
            ui_check(now);
        now = msec();
#endif
#ifdef WITH_RETAIL_UI
        /* Process any queued lift or second finger before expiring a hold. */
        bar_tick(&finger, now);
#endif
#ifdef WITH_HARDWARE
        int activity = previous_contacts != real_events || finger.state != IDLE ||
                       panel.primary >= 0 || sliding;
        if (activity) {
            if (idle_poll && previous_contacts != real_events)
                next = now;
            responsive = now + 1800;
            previous_contacts = real_events;
            light.activity = now;
#ifdef WITH_RETAIL_UI
            /* A single read may contain a complete tap, leaving no held
             * finger by the time the lock's idle timer runs. */
            guard.activity = now;
#endif
        }
#endif
        if (now < next) {
#ifdef WITH_HARDWARE
            /* Nokia's 16 ms Qt tick is faster than the 60 Hz poll. Wake
             * on its swaps so successive entrance frames stay distinct.
             * During a drag keep the frame budget to avoid input backlog. */
            int released = finger.state == IDLE && panel.primary < 0;
            int listen = idle_poll || (native_wm && ready && released);
            if (poll_redraw(input, next - now, listen)) {
                next = msec();
                if (native_wm)
                    phase = 0;
            }
#else
            usleep(4500);
#endif
            continue;
        }
        const char *refresh = NULL;
#ifndef DIAGNOSTIC
        int idle = !sliding && finger.state == IDLE && panel.primary < 0 && !panel.ignore;
#ifdef WITH_HARDWARE
        int overlay_changed = read_level(now);
        idle = idle && !media_active && indicator < 0;
#ifdef WITH_RETAIL_UI
        int lit;
        if (!lock_tick(now, idle, &lit)) {
            printf("LOCK service_failed=1\n");
            status = 14;
            break;
        }
        if (locking())
            hide_bar();
#ifdef WITH_RESIDENT
        static int menu_active;
        int active = !locking() && !sliding && front == POWER_APP;
        if (active != menu_active) {
            if (active) {
                int fd = open("/run/power-active", O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL, 0444);
                if (fd >= 0)
                    close(fd);
            } else {
                unlink("/run/power-active");
            }
            menu_active = active;
        }
        static long next_beat;
        if (now >= next_beat) {
            int fd = open("/run/ui-alive", O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
            if (fd >= 0) {
                if (write(fd, &now, sizeof now) != sizeof now)
                    unlink("/run/ui-alive");
                close(fd);
            }
            next_beat = now + 3000;
        }
#endif
        activity |= lit;
#endif
#endif
        refresh = refresh_display(&wake, fb, now, ready, idle, start + limit - now);
#ifdef WITH_HARDWARE
        if (wake.stage == 2 && !wake.followup)
            adjust_light(&light, now, start + limit - now, activity || indicator >= 0, refresh != NULL);
#endif
#endif
#ifdef WITH_HARDWARE
        unsigned before = requested;
        int forwarded = damage && ready && finger.state == FORWARD && !refresh && !overlay_changed &&
                        !sliding && !layers.owner;
        /* At 60 Hz the asynchronous producer only needs to read and submit
         * before the next tick. Give a late Qt paint another 4 ms to arrive
         * instead of capturing a duplicate at the old half-frame cutoff. */
        long redraw_until = now + (output.running ? 12 : 8);
        if (forwarded)
            poll_redraw(input, redraw_until - msec(), 1);
        int draw = need_frame(now, !ready || refresh || (activity && !forwarded) ||
                                   overlay_changed || layers.owner);
#else
        int draw = 1;
#endif
        if (draw && !present_frame(refresh)) {
            printf("Frame readback failed\n");
            status = 6;
            break;
        }
#ifdef WITH_HARDWARE
        /* The Qt raster client draws asynchronously after a motion event.
         * If we sampled the old frame, let XDamage wake us within this same
         * interval. Never hold a new physical contact or wait on a lock drag. */
        if (forwarded && before == requested && poll_redraw(input, redraw_until - msec(), 1) &&
            need_frame(msec(), 0) && !present_frame(NULL)) {
            printf("Frame readback failed\n");
            status = 6;
            break;
        }
#endif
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
#ifdef WITH_HARDWARE
        if (requested != before && responsive < now + 160)
            responsive = now + 160;
        idle_poll = !sliding && now >= responsive;
        next = idle_poll ? now + (damage ? 70 : 170) : frame_deadline(&phase, now);
#else
        next = now + (sliding ? 21 : (finger.state == FORWARD ? 32 : 64));
#endif
    }
#ifdef DIAGNOSTIC
    if (!complete && !status)
        status = 10;
#else
    if (wake.fd >= 0)
        close(wake.fd);
#endif
    if (!native_wm) {
        /* Let Qt drop our check window before it is destroyed on disconnect. */
        XDeleteProperty(d, root, XInternAtom(d, "_NET_SUPPORTING_WM_CHECK", False));
        XDeleteProperty(d, root, XInternAtom(d, "_NET_SUPPORTED", False));
    }
    XSync(d, False);
    usleep(60000);
#ifdef WITH_HARDWARE
    if (!retire_frames(0))
        status = 6;
    stop_writer();
#ifdef WITH_RETAIL_UI
    stop_cards();
    printf("GPU cards=%u declined=%u\n", card_server.completed, card_server.refused);
#endif
    if (!status && unverified)
        scale_reference();
    if (!status && unverified && !readback(frame)) {
        printf("Frame readback failed\n");
        status = 6;
    }
#ifdef WITH_RETAIL_UI
    if (pages.fd >= 0 && !restore_page())
        status = 6;
#endif
#ifdef UI_CHECK
    if (!status && gpu_frames && !gpu_off && !check_composition())
        status = 6;
#endif
#endif
    if (!ready || !updates || errors)
        status = 11;
    printf("END status=%d updates=%d touch=%d swipes=%d cancelled=%d errors=%d\n", status, updates,
           real_events, returning, restored, errors);
#ifdef WITH_HARDWARE
    close_layers();
#ifdef UI_CHECK
    report_cards();
#endif
    detach_surface();
    stop_damage();
    printf("GPU shared_reads=%d\n", shared_frames);
    printf("GPU volume_frames=%d\n", level_frames);
    printf("GPU reads=%d skipped=%d\n", display_reads, idle_skips);
    printf("GPU partial_frames=%u\n", partial_frames);
    printf("GPU layers=%u reused=%u captures=%u bypasses=%u fades=%u verified=%u samples=%u shm=%u\n",
           layered_frames, layers.reuses, layers.captures, layers.bypasses, faded_frames, verified,
           layers.samples, layers.shared);
    report_times();
    printf("GPU completed=%d dispatch_ms=%ld fallback=%d\n", gpu_frames, gpu_elapsed / 1000, gpu_off);
#endif
    ioctl(vt, KDSETMODE, KD_TEXT);
    close(fb);
    close(input);
    close(vt);
    return status;
}
