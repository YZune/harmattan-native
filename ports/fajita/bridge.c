/* Scan out the PR1.3 X server on msmdrmfb and translate panel coordinates. */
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
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <limits.h>
#include "touch.h"
#include "contacts.h"
#ifdef WITH_RETAIL_UI
#include "mode_evdev.h"
#include "../../adapters/graphics/canvas.h"
#include "mtev.h"

/* MCE monitors touchscreen activity and the controller's MSC_GESTURE.
 * No contact IDs or positions enter the system service. */
static int activity_event(int gesture, int pressed) {
    static int fd = -1;
    if (fd < 0)
        fd = open(MODE_INPUT "/event1", O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    return fd >= 0 && (gesture ? mode_event(fd, EV_MSC, MSC_GESTURE, 4) :
                                mode_event(fd, EV_KEY, BTN_TOUCH, pressed));
}
#endif
#ifdef UI_TRACE
#define TRACE_BRIDGE
#include "replay_trace.h"
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
#include "launch_metrics.h"
#include "boost_sys.h"
static struct launch_metrics metrics;
static struct boost_sys governor;
static long msec(void);
static void bridge_active_window(unsigned long pid) {
    long now = msec();
    int change = lm_active_window(&metrics, now, pid);
    if (change) {
        if (pid) {
            governor.has_activation = 1;
            governor.last_activation_ms = now;
        }
        boost_sys_request_focus(&governor, pid);
    }
}
static void bridge_completed_flip(long started_us, long finished_us) {
    long done_ms = finished_us / 1000;
    lm_flip(&metrics, started_us / 1000, done_ms);
    governor.has_frame = 1;
    governor.last_frame_ms = done_ms;
}
#endif
#include "windows.h"
#include "presentation.h"

#include "fb_layout.h"
_Alignas(16) static unsigned char back[STRIDE_MAX * H], frame[STRIDE_MAX * H];
static int stride, fb, vt, updates, real_events;
#if !defined(WITH_HARDWARE) || defined(UI_CHECK)
static unsigned last_hash;
#endif
static long ready;
#if defined(PR13_SETUP) && defined(UI_CHECK) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
static long home_presented;
#endif
static int panel_started;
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

#if defined(PR13_OVERLAY) && (defined(PR13_FIRST_BOOT_EXTRA_MS) || defined(PR13_CELL_WAIT_MS))
static int cell_first_boot;
#endif
#if defined(PR13_OVERLAY) && defined(PR13_CELL_WAIT_MS)
/* The guest cannot see this private RAM directory. */
extern int scanout_cell_wait(int *, int64_t, int64_t, int64_t (*)(void),
                             void (*)(int64_t, int64_t, int64_t, int));
static void report_cell_wait(int64_t start, int64_t deadline, int64_t stamp, int allowed) {
    /* Negative stamps are open errors or rejected metadata. Never expose
     * file contents or credentials beyond the fixed monotonic clock fields. */
    printf("CELL_WAIT first_boot=%d start=%ld deadline=%ld check=%ld stamp=%ld root=%d allowed=%d\n",
           cell_first_boot, (long)start, (long)deadline, msec(), (long)stamp, geteuid() == 0, allowed);
}
static int64_t observed_cell_wait(void) {
    int fd = open("/run/pr13/cell-wait", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -errno;
    struct stat st;
    int64_t stamp;
    int valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && st.st_nlink == 1 &&
                (st.st_mode & 07777) == 0600 && st.st_size == sizeof stamp &&
                read(fd, &stamp, sizeof stamp) == sizeof stamp;
    close(fd);
    return valid ? stamp : -EBADMSG;
}
#endif

#include "sysread.h"
#ifndef WITH_RETAIL_UI
#include "key_device.h"
#endif
#include "panel.h"
#ifdef WITH_RETAIL_UI
#define DIRECT_SCANOUT
#include "page_flip.h"
#ifdef WITH_COMPANION
#include "companion.h"
#endif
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

#ifdef WITH_HARDWARE
#include "volume.h"
static int media_active;
#ifdef WITH_RETAIL_UI
/* Emulate FBIOBLANK at scanout. Never power-cycle the actual controller.
 * An active PR1.3 low-power clock leaves this register unblanked. */
static int blanked;
static int panel_blanking(int *repaint) {
    char state[4];
    if (get("/run/mode-light/blank", state, sizeof state) ||
        (strcmp(state, "0") && strcmp(state, "1")))
        return 0;
    int blank = state[0] == '1';
    if (blank != blanked) {
        blanked = blank;
        *repaint = 1;
    }
    return 1;
}
#endif
#ifdef UI_CHECK
static int observed_volume = -1;
#endif

static void read_level(void) {
    char text[48];
    int level, playing;
    if (!get(VOLUME_STATUS, text, sizeof text) &&
        sscanf(text, "%d %d", &level, &playing) == 2 &&
        level >= 0 && level <= 5 && (playing == 0 || playing == 1)) {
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
        media_active = 0;
#ifdef APPS_CHECK
        observed_volume = -1;
#endif
    }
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
    level = lock_light(level, guard.standby || guard.dim, left);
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

#ifdef LIVE_DRIVER
static int driver_light(void) {
#ifdef DRIVER_DESK
    char level[16];
    return !get(BACKLIGHT "/brightness", level, sizeof level) && known_level(level) &&
        !set_brightness(level);
#else
    return field_is(BACKLIGHT "/brightness", "384") && !set_brightness("384");
#endif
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
    stride = fb_stride(fb);
    return vt >= 0 && stride > 0;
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

#ifdef WITH_BILINEAR
#include "bilinear.h"
static void scale_cpu(const XImage *im) {
    scale_bilinear(frame, stride, (const unsigned char *)im->data, im->bytes_per_line);
}
#else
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

#endif
#ifdef WITH_HARDWARE
#include "frame_time.h"
#if defined(WITH_THREADS) && defined(WITH_WORKLOAD)
static long x_read_us;
#endif
#include "adreno.h"
#include "source_cache.h"
#ifdef SHARED_SCREEN
#include "screen_reader.h"
#endif
#ifdef FAJITA_LINUX_739
#include <sys/syscall.h>
#include "render_hint.h"
static int get_render_attr(struct render_attr *attr) {
    return syscall(SYS_sched_getattr, 0, attr, sizeof *attr, 0);
}
static int set_render_attr(const struct render_attr *attr) {
    return syscall(SYS_sched_setattr, 0, attr, 0);
}
#endif
static int unverified;
#ifdef PROBE_DENSITY
static long density_start;
#endif
static unsigned requested;
#ifdef WITH_RETINA
#include "retina_scan.h"
#endif

static XImage logical_reference(void) {
    return (XImage){.data = (char *)previous, .bytes_per_line = WIDTH * 4};
}

static void scale_reference(void) {
#if defined(PROBE_DENSITY) || defined(WITH_RETINA)
    if (density_active) {
        for (int y = TOP; y < TOP+VIEW; ++y) {
            unsigned *line = (unsigned *)(frame + stride*y);
            for (int x = 0; x < W; ++x)
                line[x] = 0xff000000 | density_texel(map_pixel(x, W, WIDTH*2),
                                                     map_pixel(y-TOP, VIEW, HEIGHT*2));
        }
        return;
    }
#endif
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
    if (pages.fd >= 0) {
        int ok = flip_rows(pixels, rows);
#ifdef WITH_COMPANION
        if (ok)
            share_page(pixels, rows);
#endif
        return ok;
    }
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

#ifdef DRIVER_DESK
/* Keep the normal readback and pixel comparison. The small PR1.3 clock on
 * black needs the exact logical-pixel test from retail_ui.check_render.
 * A 16-pixel sampling grid can miss almost every digit. */
static int driver_content(void) {
    if (!guard.standby)
        return frame_has_content();
    if (blanked || guard.phase != LOCKED || !guard.window || guard.switching)
        return 0;
    int black = 0, bright = 0;
    for (int i = 0; i < SURFACE_BYTES; i += 4) {
        const unsigned char *p = previous + i;
        black += !p[0] + !p[1] + !p[2];
        bright += p[0] >= 218 && p[1] >= 218 && p[2] >= 218;
    }
    return black * 100 >= WIDTH * HEIGHT * 3 * 95 && bright >= 1300;
}
#else
#define driver_content frame_has_content
#endif

#ifdef WITH_MCOMPOSITOR
#include "startup_sample.h"
static int startup_active(void) {
#ifdef PR13_GRAPHICS_RECOVERY
    /* Only the diagnostic delays UI input until both new bus owners exist. */
    return !ready && access("/tmp/graphics-ready", F_OK);
#else
    return !ready && access("/tmp/mpi-done", F_OK);
#endif
}

static void startup_scan(const XImage *im) {
    static int fd = -1;
    if (!im) {
        if (fd >= 0)
            close(fd);
        fd = -1;
        return;
    }
    if (fd < 0)
        fd = open("/tmp/mpi-scan", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd >= 0) {
        unsigned pair[] = {(unsigned)msec(), startup_grid(im, 1)};
        if (write(fd, pair, sizeof pair) != sizeof pair) {
            close(fd);
            fd = -1;
        }
    }
}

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

#if defined(MOTION_CHECK) || defined(APPS_CHECK)
static const char *snapshot_label;
#endif
#ifdef MOTION_CHECK
#include "motion_sample.h"
static void observe_switcher(const char *label);
#endif
#ifdef APPS_CHECK
static void player_strip(const char *label);
#endif

#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
static void observe_keyboard_scene(void);
#endif

#ifdef FAJITA_LINUX_739
static void pace_ime(int may_wait) {
    if (!ime.damage)
        return;
    collect_ime();
    if (!may_wait || !occupied_slots()) {
        /* This read consumes the pending paints even when it cannot wait. */
        ime.paints.pending = 0;
        return;
    }
    long start = frame_us();
    long budget = ime_budget(&ime.paints, start, last_write, ASYNC_REDRAW_MS);
    if (!budget)
        return;
    ++ime.waits;
    ime.budget_us += budget;
    long left = budget;
#ifdef DESKTOP_CHECK
    while (keyboard_until && front == CONTACTS_APP && left > 0) {
        long delay = keyboard_wait_us(frame_us());
        if (delay < 0 || delay >= left)
            break;
        if (delay)
            usleep(delay);
        inspect_waiting_keyboard(frame_us() / 1000);
        left = start + budget - frame_us();
    }
#endif
    if (left > 0)
        usleep(left);
    ime.elapsed_us += frame_us() - start;
}
#endif

/* A negative result defers this same dirty read until the input loop
 * runs. No X image, GPU slot or acknowledgement belongs to it yet. */
#if defined(PR13_SETUP) && defined(UI_CHECK) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
static unsigned long flight_dialog(void);
#endif

static int render_frame(const char *refresh, int snapshot, int input) {
    (void)input;
#ifdef WITH_HARDWARE
#ifdef TRACE_SCANOUT
    if (motion.name)
        trace_acquire = frame_us();
#endif
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
    if (input >= 0 && !refresh && !snapshot && input_before_slot(input))
        return -1;
#endif
    if (!prepare_source_read(refresh || snapshot))
        return 0;
#ifdef WITH_MCOMPOSITOR
    if (root_pending())
        return !snapshot;
#endif
    long source = frame_us();
#ifdef FAJITA_LINUX_739
    /* Include any wait in the measured age. A forced capture or active
     * touch must never wait for a client repaint. */
    pace_ime(!refresh && !snapshot && finger.state == IDLE && panel.primary < 0);
#endif
#if defined(FAJITA_LINUX_739) && defined(MOTION_CHECK)
    /* Match the pending entry screenshot to the latest swap after
     * waiting for its regular FIFO slot. Keep the original tag check. */
    if (!refresh && !snapshot && motion_label && motion_role != DESKTOP)
        pending_swaps();
#endif
#ifdef TRACE_SCANOUT
    if (motion.name)
        trace_x_begin = frame_us();
#endif
    uint32_t *target = rotation_target();
    /* A pre-desktop exposure need not have advanced the ring. */
    if ((const void *)target == previous)
        preserve_source();
    XImage *im = NULL;
#ifdef SHARED_SCREEN
    /* Observers that inspect a second window need an independent X copy.
     * Keep the same rule for startup, blanking and explicit repaints. */
    int borrow = target && ready && share_source && gpu_frames && shared_surface && !blanked && !refresh;
#if defined(MOTION_CHECK) || defined(APPS_CHECK)
    borrow &= !snapshot_label;
#endif
#ifdef MOTION_CHECK
    borrow &= !motion_label && !(edge_probe.start && !edge_probe.redirects);
#endif
#ifdef DESKTOP_CHECK
    borrow &= !(keyboard_until && front == CONTACTS_APP && msec() < keyboard_until);
#endif
    if (borrow) {
        /* Two CPU-only references alternate. Never populate a Vulkan
         * upload buffer for a borrowed frame, even for verification. */
        uint32_t *audit = previous == saved_source ? cpu_portrait : saved_pixels;
        im = read_screen(audit);
        if (im)
            target = audit;
    }
    if (!im && !target && (const void *)previous == cpu_portrait)
        preserve_source();
#endif
    if (!im)
        im = desktop_image(target);
#ifdef APPS_CHECK
    /* Sample the player's own X window in the same instant as the root
     * read, before frame processing and readback can cross a 1 Hz
     * playback tick. */
    if (im && snapshot && snapshot_label)
        player_strip(snapshot_label);
#endif
#ifdef UI_TRACE
    trace_read = frame_us();
#endif
#ifdef SETTINGS_CHECK
    if (sheet)
        sheet_read_us = (unsigned)frame_us();
#endif
#ifdef MOTION_CHECK
    /* A queued icon update can finish its flip after the first swap
     * even though X11 had already returned its pixels before that swap. */
    if (stream_app || fade)
        entry_read_us = (unsigned)frame_us();
    /* Read the same X update, before waiting for the KMS flip. Home can
     * already have painted the next gesture position by flip completion. */
    if (im && snapshot_label)
        observe_switcher(snapshot_label);
#endif
#ifdef WITH_MCOMPOSITOR
    /* Do not let a transient root exposure reach either the CPU shadow
     * or the flip queue. A requested readback must never pass on old data. */
    int stable = im && overlay_ready();
#ifdef FAJITA_LINUX_739
    if (stable) {
        unsigned published = 0, generation = 0;
#ifdef SHARED_SCREEN
        if (selected_input.buffer) {
            published = screen_source.changes;
            generation = screen_source.generation;
        }
#endif
        stable = scanout_source_ready(&withdrawal, published, generation);
    }
#endif
    if (im && !stable) {
#ifdef SHARED_SCREEN
        release_screen();
#endif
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
#ifndef WITH_HARDWARE
    if (!im)
        return 0;
#endif
    if (valid) {
        int distinct = 0, startup = 0;
#ifdef WITH_MCOMPOSITOR
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE)
        /* Track the window at the successful read, not at flip completion.
         * The other connection can already have selected a new front. */
        Window owner = front > DESKTOP ? win[front] : None;
#ifdef SHARED_SCREEN
        if (selected_input.buffer && screen_source.generation)
            owner = None;
#endif
        scanout_root_owner(&withdrawal, owner);
#endif
        startup = startup_active();
#endif
#ifdef WITH_HARDWARE
        int repaint = !panel_started || (!ready && !startup) || refresh;
        int check = repaint || snapshot;
        if (!ready) {
            rgbhash(im, &distinct);
#ifdef WITH_MCOMPOSITOR
            if (!body_painted(im)) {
#ifdef FAJITA_LINUX_739
                /* A wakeup may catch the empty surface between the last
                 * wave and the movie. Never advance the row shadow for
                 * an exposure that will not reach either scanout page. */
                if (startup) {
                    release_image(im);
                    return !snapshot;
                }
#endif
                distinct = 0;
            }
#endif
        }
#ifdef MOTION_CHECK
        int sampled = !snapshot && im && sample_moving_image(im);
        if (sampled)
            snapshot = check = 1;
#endif
        const unsigned char *pixels = (unsigned char *)im->data;
        int pitch = im->bytes_per_line;
#ifdef WITH_RETAIL_UI
        if (blanked) {
            static const unsigned char dark[WIDTH * 4];
            pixels = dark;
            pitch = 0;
        }
#endif
        struct rows rows = remember_source(pixels, pitch, repaint, target);
#ifdef WITH_BILINEAR
        /* A changed texel contributes beyond its nearest-neighbour footprint.
         * Expand before merging the inactive page's outstanding damage. */
        if (rows.end > rows.begin && rows.begin >= TOP && rows.end <= TOP + VIEW) {
            rows.begin -= 2;
            rows.end += 2;
        }
#endif
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
        /* Compare the freshly read X11 scene with its sources before show()
         * can wait for a free scanout slot while the clients keep painting. */
        if (rows.end > rows.begin)
            observe_keyboard_scene();
#endif
#ifdef PROBE_DENSITY
        /* Return to the stock scanout on the first actual X change or
         * explicit read. The ring carries this repaint to all targets. */
        if (density_start && (snapshot || rows.end > rows.begin)) {
            printf("WM density_hold_us=%ld\n", frame_us() - density_start);
            density_start = 0;
            rows = (struct rows){0, H};
        }
#endif
#ifdef WITH_RETINA
        if (rows.end > rows.begin) {
            // A glyph can gain or lose detail without a change to its
            // 1x bounding rows. Cover both footprints before accounting
            // for each target's missed display updates.
            if (density_active)
                rows = include_ink(rows, qt_ink);
            density_active = qt_scan();
            if (density_active) {
                /* The dense representation replaces this slot's input. */
                preserve_source();
                rows = include_ink(rows, qt_ink);
            }
        }
#endif
        int changed = rows.end > rows.begin;
#ifdef SHARED_SCREEN
        if (!changed)
            release_screen();
        else if (selected_input.buffer && !(screen_source.verified & source_bit()) && !occupied_slots())
            check = 1;
#endif
#ifdef UI_CHECK
        if (snapshot) {
            XImage logical = logical_reference();
            last_hash = rgbhash(&logical, &distinct);
#ifdef WITH_RETINA
            if (density_active) {
                unsigned hash = 2166136261u;
                for (int y = 0; y < HEIGHT*2; ++y)
                    for (int x = 0; x < WIDTH*2; ++x)
                        hash = (hash ^ (density_texel(x, y) & 0xffffff)) * 16777619u;
                last_hash = hash;
            }
#endif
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
        int surface = startup || win[DESKTOP];
#if defined(PR13_SETUP) && defined(UI_CHECK) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
        /* PR1.3 leaves Home in -prestart until after Cell UI. Let the
         * real Cell UI window reach the existing pixel and PID checks. */
        if (!ready && !surface && distinct > 3 && changed)
            surface = flight_dialog() > 1;
#elif defined(PR13_FRESH) || defined(PR13_PENDING)
        /* A setup application may have focus for the whole session
         * without Home ever leaving -prestart. */
        if (!ready && !surface && distinct > 3 && changed) {
            Window focused;
            XWindowAttributes a;
            int revert;
            surface = XGetInputFocus(d, &focused, &revert) && focused > 1 &&
                      XGetWindowAttributes(d, focused, &a) && a.map_state == IsViewable &&
                      a.class == InputOutput && a.width == HEIGHT && a.height == WIDTH &&
                      owner_pid(focused) > 1;
        }
#endif
        if ((ready || (surface && distinct > 3)) && changed) {
#ifdef MOTION_CHECK
            observe_direct(source);
            if (motion.name && !strcmp(motion.name, "home"))
                pan_observe(&pan_watch, previous);
#endif
#ifdef WITH_HARDWARE
            totals.source_us += frame_us() - source;
#endif
            if (!panel_started && ioctl(vt, KDSETMODE, KD_GRAPHICS))
                valid = 0;
#ifdef WITH_RETAIL_UI
            if (valid && !panel_started) {
                int step = open_pages();
                if (step) {
                    printf("KMS unavailable=%d errno=%d\n", step, errno);
                    close_pages();
                }
            }
#endif
#ifdef WITH_HARDWARE
            if (valid && show(rows, check, source, previous)) {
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
#ifdef WITH_MCOMPOSITOR
                if (!ready)
                    startup_scan(startup ? im : NULL);
#endif
                panel_started = 1;
                if (!ready && !startup)
                    ready = msec();
#if defined(PR13_SETUP) && defined(UI_CHECK) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
                /* The pre-Home flight dialog starts its own input replay.
                 * Anchor the two desktop repaints to a submitted Home frame. */
                if (!home_presented && ready && front == DESKTOP && win[DESKTOP])
                    home_presented = msec();
#endif
#ifdef LIVE_MODULES
                if (refresh && strcmp(refresh, "live"))
#else
                if (refresh)
#endif
                    printf("REFRESH phase=%s updates=%d content=%d\n", refresh, updates,
                           frame_has_content());
            } else
                valid = 0;
        }
    }
#ifdef WITH_HARDWARE
#ifdef SHARED_SCREEN
    release_screen();
#endif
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

/* Retain type B slots until the controller completes a report. */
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
#ifdef WITH_COMPANION
        /* A real finger always wins. Never combine contacts from two sources. */
        if ((e.type == EV_SYN && e.code == SYN_DROPPED) ||
            (e.type == EV_ABS && e.code == ABS_MT_TRACKING_ID && e.value >= 0))
            pointer_stop(&pointer_state, &finger);
#endif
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
#if defined(WCN739_RESIDENT) || (defined(WCN739_SETTINGS) && !defined(WCN739_SETTINGS_CHECK))
                    /* PID 1 consumes every physical contact, including those
                     * omitted from the rate-limited contact report. */
#ifdef WCN739_RESIDENT
                    /* Only the panel opens the MCE request window. A
                     * separate, explicit switch request must follow. */
                    if (access("/run/wcn-connected", F_OK)) {
                        int fd = open("/run/wcn-contact", O_CREAT | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
                        if (fd < 0 || close(fd))
                            return 0;
                    } else
#else
                    if (!access("/run/wcn-connected", F_OK))
#endif
                    {
                        int fd = open("/run/wcn-touch", O_CREAT | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
                        if (fd < 0 || close(fd))
                            return 0;
                    }
#endif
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
#ifdef UI_CHECK
        if (real_events)
            return 1;
#else
#ifdef WITH_COMPANION
        if (pointer_state.count)
            continue;
#endif
        int enabled = ready != 0;
#ifdef WITH_RETAIL_UI
        enabled = enabled && !guard.first;
#endif
        input_report(&panel, &finger, enabled);
#endif
    }
    return 1;
}

#ifdef WCN739_SETTINGS_CHECK
#define FRAME_DIR "/run/wcn-ui"
#include "capture.h"
#include "ui_contacts.h"
#include "wcn_ui.h"
#elif defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE)
#define FRAME_DIR "/run/mobile-frames"
#include "capture.h"
/* Only the two foreground windows requested by the paired mobile run. */
static int mobile_frame(void) {
    static int index;
    if (index >= 2 || real_events || locking() || guard.standby || pages.fd < 0 ||
        front != (index ? BROWSER_APP : DCP_APP) || !win[front] ||
        access(index ? "/tmp/mobile-page" : "/tmp/mobile-settings", F_OK))
        return 1;
    if (!retire_frames(0) || !front_active())
        return 0;
    scale_reference();
    return readback(frame) && capture(index++);
}
#elif defined(WCN739_WEB)
#define FRAME_DIR "/run/wcn-frames"
#include "capture.h"
/* Collect two actual scanouts per requested page. Only the original
 * browser may be in front. The ordinary panel never captures a frame. */
static int web_frame(long now) {
    static int index;
    static long seen, next;
    if (index >= 4 || real_events || locking() || guard.standby || front != BROWSER_APP ||
        !win[BROWSER_APP] || pages.fd < 0 || now < next)
        return 1;
    /* Do not attribute a delayed frame to an earlier navigation. */
    if (index < 2 && !access(FRAME_DIR "/second", F_OK))
        return 1;
    if (!seen) {
        const char *marker = index < 2 ? FRAME_DIR "/first" : FRAME_DIR "/second";
        if (access(marker, F_OK)) {
            next = now + 250;
            return 1;
        }
        seen = now;
        next = now + 12000;
        return 1;
    }
    if (!retire_frames(0) || !front_active())
        return 0;
    scale_reference();
    if (!readback(frame) || !capture(index))
        return 0;
    ++index;
    if (!(index & 1))
        seen = 0;
    next = now + ((index & 1) ? 16000 : 250);
    return 1;
}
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
#ifdef UI_TRACE
    if (!trace_start())
        return 1;
#endif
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
#elif defined(WITH_MCOMPOSITOR) && defined(UI_CHECK)
    /* Keep the existing replay schedule relative to the revealed Home.
     * Account for the original desktop job and sensor delays before Home,
     * plus the final home pan, inside PID 1's budget. */
#ifdef SETTINGS_CHECK
    const long setup_seconds = 12;
#else
    const long setup_seconds = 6;
#endif
    const long limit = (UI_SECONDS + setup_seconds
#ifdef PR13_REPLAY_BOOT_SECONDS
                        + PR13_REPLAY_BOOT_SECONDS
#endif
                       ) * 1000L;
#else
    const long limit = UI_SECONDS * 1000L;
#endif
#else
    const long limit = 120000;
#endif
    setvbuf(stdout, NULL, _IONBF, 0);
#ifdef WITH_COMPANION
    if (!share_start())
        return 14;
#endif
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
#ifdef WITH_RETAIL_UI
    int screen = DefaultScreen(d), op, event, error;
    printf("XORG release=%d screen=%dx%d depth=%d xi=%d\n", VendorRelease(d), DisplayWidth(d, screen),
           DisplayHeight(d, screen), DefaultDepth(d, screen),
           XQueryExtension(d, "XInputExtension", &op, &event, &error));
#endif
    if (!observer_init()) {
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
#ifdef WITH_BILINEAR
    printf("DISPLAY filter=bilinear8\n");
#endif
    int marker = open("/tmp/observer-ready", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
    if (marker < 0)
        return 12;
    close(marker);
    long start = msec(), next = 0, inspect_at = 0;
    long home_start = start;
#if defined(PR13_OVERLAY) && defined(PR13_CELL_WAIT_MS)
    int cell_wait = 0;
#endif
#ifdef PR13_FIRST_BOOT_EXTRA_MS
    /* Interactive panels wait for Home or the setup window. Charge
     * the extra first-boot sleep to group-desktop, before init-done clears
     * the marker. Keep the normal watchdog and session clocks unchanged. */
#ifdef PR13_OVERLAY
    /* xbridge shares the guest PID view but keeps the outer /var/run. */
    struct stat first_boot_marker;
    cell_first_boot = !lstat("/proc/1/root/var/run/first-boot", &first_boot_marker) &&
                      S_ISREG(first_boot_marker.st_mode) && !first_boot_marker.st_uid;
    if (cell_first_boot)
#else
    if (!access("/var/run/first-boot", F_OK))
#endif
        home_start += PR13_FIRST_BOOT_EXTRA_MS;
#endif
    int status = 0, pending_read = 0;
#ifdef WITH_HARDWARE
    printf("GPU damage=%d\n", start_damage());
    printf("GPU shm=%d\n", attach_surface(1000));
    struct light light = {.selected = 4, .applied = 4};
    int previous_contacts = 0;
    long responsive = start + 14000, phase = 0;
    int idle_poll = 0;
#ifdef FAJITA_LINUX_739
    struct render_hint hint = {0};
    boost_sys_init(&governor);
    long boost_deadline = 0;
#endif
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
#ifdef WITH_RETAIL_UI
    struct recovery wake = {0};
#else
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
#ifdef WITH_COMPANION
        if (ready && __atomic_load_n(&mirror->request, __ATOMIC_ACQUIRE)) {
            pthread_mutex_lock(&output.mutex);
            if (!scanout_pending(&output.queue))
                share_page(NULL, (struct rows){0, H});
            pthread_mutex_unlock(&output.mutex);
        }
#endif
#endif
#ifdef WITH_RETAIL_UI
        if (gpu_frames && !gpu_off && !card_server.started)
            start_cards();
        if (gpu_off)
            stop_cards();
#endif
        int inspect_now = now >= inspect_at;
#ifdef WITH_HARDWARE
        /* Each inspection queries every top-level window. Root structure
         * changes still wake us immediately during a drag. Defer only the
         * periodic scan for legacy clients until the contact is released. */
        if (finger.state != IDLE && now < inspect_at + 1000)
            inspect_now = 0;
        inspect_now |= now >= next && XPending(d);
#endif
        if (inspect_now) {
            inspect();
            inspect_at = now + 160;
        }
        if (!physical(input)) {
            printf("Input error\n");
            status = 5;
            break;
        }
#ifdef WITH_COMPANION
        if (pointer_service()) {
            if (idle_poll)
                next = msec();
            responsive = msec() + 1800;
            light.activity = msec();
        }
#endif
#if defined(WCN739_SETTINGS_CHECK) || defined(WCN739_WEB) || (defined(WCN739_MOBILE) && !defined(WCN739_MOBILE_LIVE))
#ifdef WCN739_MOBILE
        if (ready && !mobile_frame()) {
#elif defined(WCN739_SETTINGS_CHECK)
        if (real_events || (ready && !settings_frame(now))) {
#else
        if (ready && !web_frame(now)) {
#endif
            status = 8;
            break;
        }
#endif
#ifdef UI_CHECK
        if (real_events) {
            printf("UI_TEST stopped=contact\n");
            status = 8;
            break;
        }
        if (ready)
            ui_check(now);
#endif
#ifdef LIVE_MODULES
#ifdef DRIVER_DESK
        int live_ready = ready && !guard.first;
#else
        int live_ready = probe_drain != 0;
#endif
#ifdef LIVE_DRIVER
        static long sample_due;
        if (live_ready && !unlink("/run/live-sample"))
            sample_due = now + 350;
        if (sample_due && now >= sample_due) {
            sample_due = 0;
            if (!driver_light()) {
                status = 6;
                break;
            }
        }
#endif
        if (live_ready && !unlink("/run/live-refresh")) {
#ifdef DRIVER_DESK
            if (!retire_frames(0)) {
                status = 6;
                break;
            }
#endif
            int before = updates;
            /* Drain XDamage and account for the forced root read just as for a UI snapshot. */
#ifdef LIVE_DRIVER
            sample_due = 0;
#ifdef DRIVER_CYCLE
            if (!unlink("/run/live-modes") && !driver_modes()) {
                status = 6;
                break;
            }
#endif
            if (!driver_light()) {
                status = 6;
                break;
            }
#endif
#ifdef DRIVER_DESK
            long read_us = frame_us();
#endif
            if (!need_frame(msec(), 1) || !render_frame("live", 0, -1) ||
                updates != before+1 || !driver_content()) {
                printf("Frame readback failed\n");
                status = 6;
                break;
            }
#ifdef DRIVER_DESK
            printf("DRIVER_PAGE page=%d read=%ld done=%ld clock=%d\n",
                   updates, read_us, frame_us(), guard.standby);
#endif
            int fd = open("/run/live-page.tmp", O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
            int ok = fd >= 0 && dprintf(fd, "%d\n", updates) > 0;
            if (fd >= 0)
                close(fd);
            if (!ok || rename("/run/live-page.tmp", "/run/live-page")) {
                status = 6;
                break;
            }
        }
#endif
#ifdef DRIVER_DESK
        /* The normal interactive desktop must run its full allotted time.
         * Finishing only closes the exchange and restores the bound driver. */
        static int desk_closed;
        if (!desk_closed && !access("/run/live-done", F_OK)) {
            desk_closed = 1;
            printf("DRIVER_END us=%ld\n", frame_us());
        }
        now = msec();
#elif defined(UI_CHECK)
#ifdef PROBE_NAME
        if (probe_drain && now >= probe_drain
#ifdef LIVE_SESSION
            && !access("/run/live-done", F_OK)
#endif
        ) {
            printf("WM probe=" PROBE_NAME " ms=%ld\n", now - ready);
            break;
        }
#endif
        now = msec();
#endif
#ifdef WITH_HARDWARE
        int activity = previous_contacts != real_events || finger.state != IDLE ||
                       panel.primary >= 0;
        int startup_damage = 0;
#if defined(FAJITA_LINUX_739) && defined(WITH_MCOMPOSITOR)
        /* XImage playback precedes Home. Follow root damage between the
         * first panel update and MPI exit. Force both boundaries and keep
         * the regular poll if there is no damage observer. */
        startup_damage = panel_started && damage && startup_active();
#endif
#ifdef FAJITA_LINUX_739
        render_activity(&hint, now, ready && output.running && activity, get_render_attr, set_render_attr);
        lm_tick(&metrics, now);
        {
            struct boost_inputs bin = {
                .touching = metrics.touching,
                .has_release = metrics.has_release,
                .last_release_ms = metrics.last_release_ms,
                .has_frame = governor.has_frame,
                .last_frame_ms = governor.last_frame_ms,
                .has_activation = governor.has_activation,
                .last_activation_ms = governor.last_activation_ms,
            };
            boost_deadline = boost_step(&governor.state, now, &bin, &governor.ops);
        }
#endif
        if (activity) {
            if (idle_poll && previous_contacts != real_events)
                next = now;
            responsive = now + 1800;
            previous_contacts = real_events;
            light.activity = now;
        }
#endif
#if defined(FAJITA_LINUX_739) && defined(WITH_HARDWARE) && defined(WITH_MCOMPOSITOR)
        if (withdrawal.until_ms && next > withdrawal.until_ms)
            next = withdrawal.until_ms;
        if (withdrawal.copy_until_ms && next > withdrawal.copy_until_ms)
            next = withdrawal.copy_until_ms;
#endif
        if (now < next) {
#ifdef WITH_HARDWARE
            /* Nokia's 16 ms Qt tick is faster than the 60 Hz poll. Wake
             * on its swaps so successive entrance frames stay distinct.
             * During a drag keep the frame budget to avoid input backlog. */
            int released = finger.state == IDLE && panel.primary < 0;
            int listen = startup_damage || idle_poll || (ready && released);
            long budget = next - now;
#ifdef FAJITA_LINUX_739
            if (boost_deadline > now && budget > boost_deadline - now)
                budget = boost_deadline - now;
            boost_sys_service_focus(&governor);
#endif
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
            /* Observe the source window between compositor swaps during
             * Maliit entry. Keep the next presentation and input deadlines. */
            if (keyboard_until > now) {
                long delay = keyboard_wait_us(frame_us());
                if (delay >= 0 && budget > delay / 1000)
                    budget = delay / 1000;
            }
#endif
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
            if (ringer_release_us)
                budget = scanout_ringer_wait(ringer_release_us, frame_us(), budget);
#endif
            if (poll_redraw(input, budget, listen)) {
                next = msec();
                phase = 0;
            }
#else
            usleep(4500);
#endif
            continue;
        }
        const char *refresh = NULL;
        int idle = finger.state == IDLE && panel.primary < 0 && !panel.ignore;
#ifdef WITH_HARDWARE
        read_level();
        idle = idle && !media_active;
#ifdef WITH_RETAIL_UI
        int lit;
        if (!lock_tick(now, &lit) || !panel_blanking(&lit)) {
            printf("LOCK service_failed=1\n");
            status = 14;
            break;
        }
#ifdef WITH_RESIDENT
        static int menu_active;
        int active = !locking() && front == POWER_APP;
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
#if defined(PR13_SETUP) && defined(UI_CHECK) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
        long first = home_presented;
#else
        long first = ready;
#endif
        refresh = refresh_display(&wake, fb, now, first, idle, start + limit - now);
#ifdef WITH_HARDWARE
        if (wake.stage == 2 && !wake.followup)
            adjust_light(&light, now, start + limit - now, activity, refresh != NULL);
#endif
#ifdef WITH_HARDWARE
        unsigned before = requested;
        int forwarded = damage && ready && finger.state == FORWARD && !refresh;
        /* At 60 Hz the asynchronous producer only needs to read and submit
         * before the next tick. Give a late Qt paint another 4 ms to arrive
         * instead of capturing a duplicate at the old half-frame cutoff. */
        long redraw_until = now + (output.running ? ASYNC_REDRAW_MS : 8);
        if (forwarded && !pending_read)
            poll_redraw(input, redraw_until - msec(), 1);
        /* A deferred read already consumed its XDamage notice. */
        int draw = pending_read || need_frame(now, (!ready && !startup_damage) || refresh ||
                                             (activity && !forwarded));
#else
        int draw = 1;
#endif
        int result = draw ? render_frame(refresh, 0, input) : 1;
        pending_read = result < 0;
        if (pending_read)
            continue;
        if (!result) {
            printf("Frame readback failed\n");
            status = 6;
            break;
        }
#ifdef WITH_HARDWARE
#ifdef WITH_MCOMPOSITOR
        if (refresh) {
            if (!recovery_frame(&wake, refresh, requested != before, msec())) {
                printf("Frame readback failed\n");
                status = 6;
                break;
            }
            if (wake.deferred)
                refresh = NULL;
        }
#endif
        /* The Qt raster client draws asynchronously after a motion event.
         * If we sampled the old frame, let XDamage wake us within this same
         * interval. Never hold a new physical contact or wait on a lock drag. */
        if (forwarded && before == requested && poll_redraw(input, redraw_until - msec(), 1) &&
            need_frame(msec(), 0)) {
            result = render_frame(NULL, 0, input);
            pending_read = result < 0;
            if (pending_read)
                continue;
            if (!result) {
                printf("Frame readback failed\n");
                status = 6;
                break;
            }
        }
#endif
#ifdef PANEL_STATE
        if (refresh)
            report_dcs(refresh, report_to_init);
#endif
#ifdef WITH_MCOMPOSITOR
        const int home_timeout = 20000;
#else
        const int home_timeout = 12500;
#endif
        if (!ready && now - home_start > home_timeout
#ifdef PR13_CELL_WAIT_MS
            /* Only a real VIDEO_END -> start-celluid can add the stock
             * no-modem wait. Never extend the session or replay clock. */
            && (now - home_start > home_timeout + PR13_CELL_WAIT_MS ||
#ifdef PR13_OVERLAY
                !scanout_cell_wait(&cell_wait, start, home_start + home_timeout,
                                   observed_cell_wait, report_cell_wait))
#else
                access("/run/start-celluid", F_OK))
#endif
#endif
        ) {
            printf("Home timeout\n");
            status = 7;
            break;
        }
#ifdef WITH_HARDWARE
#ifdef FAJITA_LINUX_739
        if (ready && output.running && requested != before)
            render_activity(&hint, now, 1, get_render_attr, set_render_attr);
#endif
        if (requested != before && responsive < now + 160)
            responsive = now + 160;
        idle_poll = now >= responsive;
#if defined(FAJITA_LINUX_739) && defined(DIRECT_SCANOUT)
        /* A displayed direct page provides a common phase reference for
         * all clients. Input keeps waking poll_redraw during this wait. */
        if (ready && activity && !refresh && requested != before && exported && !gpu_off) {
            next = direct_deadline(&phase, now, frame_us(), last_write, occupied_slots());
            continue;
        }
#endif
        long last_flip = 0;
        unsigned pending = 0;
        int home_drag = 0;
#ifdef FAJITA_LINUX_739
        if (forwarded && requested != before) {
            pending = occupied_slots();
            last_flip = last_write;
#if defined(WITH_RETAIL_UI) && defined(WITH_MCOMPOSITOR)
            home_drag = front == DESKTOP && !locking() && !overlay_pending;
#endif
        }
#endif
        next = idle_poll ? now + (damage ? 70 : 170) :
                           frame_deadline(&phase, now, last_flip, pending, home_drag);
#else
        next = now + (finger.state == FORWARD ? 32 : 64);
#endif
    }
#ifndef WITH_RETAIL_UI
    if (wake.fd >= 0)
        close(wake.fd);
#endif
#ifdef WITH_COMPANION
    pointer_stop(&pointer_state, &finger);
#endif
    XSync(d, False);
    usleep(60000);
#ifdef WITH_HARDWARE
    if (!retire_frames(0))
        status = 6;
    stop_writer();
#ifdef FAJITA_LINUX_739
    render_restore(&hint, get_render_attr, set_render_attr);
    boost_restore_idle(&governor.state, msec(), &governor.ops);
    printf("WM frame_hint started=%u stopped=%u unavailable=%d\n",
           hint.started, hint.stopped, hint.unavailable);
    printf("WM ime_damage=%u waits=%u budget_us=%ld elapsed_us=%ld\n",
           ime.changes, ime.waits, ime.budget_us, ime.elapsed_us);
    {
        char metrics_buf[768] = {0};
        if (lm_format(&metrics, metrics_buf, sizeof metrics_buf) > 0)
            fputs(metrics_buf, stdout);
        if (boost_format_summary(&governor.state, metrics_buf, sizeof metrics_buf) > 0)
            fputs(metrics_buf, stdout);
    }
#endif
#ifdef WITH_RETINA
    printf("WM retina frames=%u runs=%u diff=%u missed=%u\n", qt_frames, qt_runs, qt_diff, qt_misses);
#endif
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
    if (!status && gpu_frames && !gpu_off && !check_scaling())
        status = 6;
#endif
#endif
    if (!ready || !updates || errors)
        status = 11;
#ifdef UI_TRACE
    trace_event(TRACE_FINISH, trace_now(), status, updates, errors);
#endif
    printf("END status=%d updates=%d touch=%d swipes=%d cancelled=%d errors=%d\n", status, updates,
           real_events, returning, restored, errors);
#ifdef WITH_HARDWARE
#ifdef UI_CHECK
    report_cards();
#endif
    detach_surface();
    stop_damage();
    printf("GPU shared_reads=%d\n", shared_frames);
#ifdef SHARED_SCREEN
    report_screen();
#endif
    printf("GPU reads=%d skipped=%d\n", display_reads, idle_skips);
    printf("GPU partial_frames=%u\n", partial_frames);
    report_times();
    printf("GPU completed=%d dispatch_ms=%ld fallback=%d\n", gpu_frames, gpu_elapsed / 1000, gpu_off);
#endif
    ioctl(vt, KDSETMODE, KD_TEXT);
    close(fb);
    close(input);
    close(vt);
#ifdef SCREEN_REPLAY_DRAIN
    /* Publish the complete display report before the peer can exit.
     * PID 1 collects both statuses independently during the USB drain. */
    if (!status && !lock_finish(msec))
        return 14;
#endif
    return status;
}
