#include <sys/stat.h>

/* Dedicated offline check. Never accept remote commands or real contacts. */
/* Validate every target against the last desktop frame after restoring
 * fb0. No KMS requests are made by these offscreen dispatches. */
static int check_scaling(void) {
    scale_reference();
    for (int i = 0; i < FRAME_TARGETS; ++i)
        if (!gpu_submit(&slots[i], previous, (struct rows){0, H}))
            return 0;
    for (int i = 0; i < FRAME_TARGETS; ++i)
        if (gpu_finish(&slots[i]) != VK_SUCCESS || !same_pixels(frame, slots[i].output.data, stride * H))
            return 0;
    printf("GPU offscreen=3 scale=1 compare=exact\n");
    return 1;
}

#include "ui_contacts.h"
#include "volume_keys.h"

#if defined(SETTINGS_CHECK) || defined(APPS_CHECK) || defined(DESKTOP_CHECK) || \
    defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK) || defined(PROBE_SEARCH) || defined(PROBE_TERMINAL) || defined(PROBE_LOCAL_ACTIONS) || \
    defined(PROBE_MEDIA) || defined(PROBE_OFFICE) || defined(PROBE_VIDEO) || defined(PROBE_ACCOUNTS) || defined(PROBE_MAIL) || defined(PROBE_SYNC) || defined(PROBE_SHARE) || defined(PROBE_TRANSFER) || defined(PROBE_APPGL) || defined(PROBE_ANGRYBIRDS) || defined(PROBE_MAPS) || defined(PROBE_DRIVE) || defined(PROBE_MAPS_CLEAN) || defined(PROBE_DRIVE_CLEAN) || defined(PROBE_FEEDS) || defined(PROBE_HISTORY) || defined(PROBE_DENSITY) || defined(PROBE_RASTER)
#include "ui_owner.h"
#endif

#if defined(APPS_CHECK) || defined(DESKTOP_CHECK) || defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK)
/* Read the ARGB pixels of Maliit's own redirected window separately
 * from the RGB page. In X coordinates each portrait row is a column. */
static void observe_key_shadow(const char *label) {
#ifdef DESKTOP_CHECK
    if (strcmp(label, "form") && strcmp(label, "name"))
        return;
    int top = 523;
#else
    int pinyin = !strcmp(label, "layout_zh") || !strcmp(label, "candidates") || !strcmp(label, "committed");
    if (!pinyin && strcmp(label, "note") && strcmp(label, "text") && strcmp(label, "layout_en"))
        return;
    int top = pinyin ? 458 : 523;
#endif
    if (!keyboard)
        return;
    XImage *keys = XGetImage(d, keyboard, top, 0, 13, WIDTH, AllPlanes, ZPixmap);
    if (!keys)
        return;
    if (keys->depth == 32 && keys->bits_per_pixel == 32 && keys->bytes_per_line == 13*4 &&
        keys->byte_order == LSBFirst) {
        unsigned crc = crc32(0, (const unsigned char *)keys->data, WIDTH*13*4);
        printf("WM key_shadow=%s top=%d crc=%08x window=%lx pid=%lu\n",
               label, top, crc, keyboard, owner_pid(keyboard));
    }
    XDestroyImage(keys);
}
#endif

#ifdef APPS_CHECK
/* Read the player's own X window underneath the redirected volume
 * overlay. Collect only checksums of the progress strip and edges. */
static void player_strip(const char *label) {
    if (front != MUSIC_APP || !win[MUSIC_APP] || strcmp(label, "playing"))
        return;
    XImage *raw = XGetImage(screen_reader(), win[MUSIC_APP], 694, 0, 90, WIDTH, AllPlanes, ZPixmap);
    if (!raw)
        return;
    if (raw->depth == 24 && raw->bits_per_pixel == 32 && raw->byte_order == LSBFirst &&
        raw->bytes_per_line == 90*4) {
        const unsigned *pixels = (const unsigned *)raw->data;
        unsigned hash = 2166136261u, top = 2166136261u, bottom = 2166136261u;
        for (int y = 0; y < 90; ++y)
            for (int x = 0; x < WIDTH; ++x) {
                unsigned color = pixels[(WIDTH-1-x)*90+y] & 0xffffff;
                hash = (hash ^ color) * 16777619u;
                /* Both 50 px straight edges at 0:02. */
                if (x >= 30 && x < 80 && y == 30)
                    top = (top ^ color) * 16777619u;
                if (x >= 30 && x < 80 && y == 37)
                    bottom = (bottom ^ color) * 16777619u;
            }
        printf("WM player=%s id=%lx strip=%08x top=%08x bottom=%08x\n",
               label, win[MUSIC_APP], hash, top, bottom);
    }
    XDestroyImage(raw);
}
#endif

#ifdef MOTION_CHECK
/* Independently read Home while its two contacts are still down and
 * again at rest. Exclude the separate live status bar. The verifier
 * compares the entire portrait body with the active display page. */
static void observe_switcher(const char *label) {
    if (front != DESKTOP || !win[DESKTOP] ||
        (strcmp(label, "switcher") && strcmp(label, "inward") && strcmp(label, "overview") &&
         strcmp(label, "outward") && strcmp(label, "detail")))
        return;
    XImage *home = XGetImage(screen_reader(), win[DESKTOP], 36, 0, HEIGHT-36, WIDTH, AllPlanes, ZPixmap);
    if (!home)
        return;
    if (home->depth == 24 && home->bits_per_pixel == 32 && home->byte_order == LSBFirst &&
        home->bytes_per_line == (HEIGHT-36)*4) {
        const unsigned *pixels = (const unsigned *)home->data;
        unsigned hash = 2166136261u;
        for (int y = 0; y < HEIGHT-36; ++y)
            for (int x = WIDTH-1; x >= 0; --x)
                hash = (hash ^ (pixels[x*(HEIGHT-36)+y] & 0xffffff)) * 16777619u;
        printf("WM switcher=%s window=%lx contacts=%d body=%08x\n",
               label, win[DESKTOP], simulated.live, hash);
    }
    XDestroyImage(home);
}
#endif

static void ui_save(const char *label) {
    static int index;
#ifdef PROBE_MEDIA
    if (front == GALLERY_APP || front == MUSIC_APP)
        printf("WM media=%s pid=%lu\n", label, owner_pid(win[front]));
#endif
#ifdef PROBE_FEEDBACK
    /* Mark quiet intervals without changing the replay or forcing an effect. */
    if (!strcmp(label, "unlocked") || !strcmp(label, "note") || !strcmp(label, "text")) {
        char path[64];
        snprintf(path, sizeof path, "/run/ui-vibra-%s", label);
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0)
            printf("UI_TEST failed=vibra-marker\n");
        else
            close(fd);
    }
#endif
#if defined(APPS_CHECK) || defined(DESKTOP_CHECK) || defined(MOTION_CHECK)
#ifdef DESKTOP_CHECK
    const char *last = "again";
#else
    const char *last = "final_home";
#endif
    if (!strcmp(label, "home") || !strcmp(label, last))
        printf("WM clock=%s image=%d utc=%ld\n", label, index, (long)time(NULL));
#endif
#if defined(APPS_CHECK) || defined(DESKTOP_CHECK) || defined(PROBE_KEYBOARD) || defined(PROBE_FEEDBACK)
    observe_key_shadow(label);
#endif
#if defined(WITH_RETINA) && defined(PROBE_RASTER)
    if (qt_render.serial)
        printf("WM render=%s active=%d id=%lx pid=%u seq=%u n=%u dev=%u size=%ux%u flags=%u runs=%u\n",
               label, density_active, qt_window, qt_render.owner, qt_render.serial, qt_render.calls,
               qt_render.type, qt_render.width, qt_render.height, qt_render.flags, qt_render.count);
#endif
    if (!capture(index)) {
        printf("UI_TEST failed=%s\n", label);
        return;
    }
#ifdef UI_TRACE
    trace_event(TRACE_IMAGE, trace_now(), index, updates, last_hash);
#endif
    printf("UI_TEST image=%d label=%s front=%s window=%lx lock=%lx phase=%d hash=%08x\n",
           index++, label, name_of[front], win[front], guard.window, guard.phase, last_hash);
#ifdef PR13_OVERLAY
    if (!strcmp(label, "lock") && guard.window)
        printf("WM jpeg_window=lock pid=%lu\n", owner_pid(guard.window));
#ifdef DESKTOP_CHECK
    if (!strcmp(label, "picture") && front == GALLERY_APP)
        printf("WM jpeg_window=gallery pid=%lu\n", owner_pid(win[front]));
#endif
#endif
#ifdef PROBE_TERMINAL
    if (front == TERMINAL_APP || !strcmp(label, "closed")) {
        unsigned long pid = owner_pid(win[front]);
        printf("WM terminal=%s pid=%lu\n", label, pid);
        int fd = open("/run/terminal-pid", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || dprintf(fd, "%s %lu", label, pid) <= 0 || close(fd) ||
            rename("/run/terminal-pid", "/run/terminal-view"))
            printf("UI_TEST failed=terminal-marker\n");
    }
#endif
#ifdef PROBE_ANGRYBIRDS
    if (front == ANGRY_BIRDS_APP) {
        unsigned long pid = owner_pid(win[front]);
        printf("WM game=%s pid=%lu\n", label, pid);
        if (!strcmp(label, "stage")) {
            int fd = open("/run/game-pid", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", pid) <= 0 || close(fd) ||
                rename("/run/game-pid", "/run/game-view"))
                printf("UI_TEST failed=game-marker\n");
        }
    }
#endif
#ifdef PROBE_OFFICE
    if (front == OFFICE_APP) {
        printf("WM office=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "first_doc") || !strcmp(label, "second_doc")) {
            int fd = open("/run/office-pid", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", owner_pid(win[front])) <= 0 || close(fd) ||
                rename("/run/office-pid", "/run/office-view"))
                printf("UI_TEST failed=office-marker\n");
        }
    }
#endif
#ifdef PROBE_VIDEO
    if (front == VIDEO_APP) {
        printf("WM video=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "playing_b")) {
            int fd = open("/run/video-played", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=video-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_SERVICES
    if (!strcmp(label, "sync_home") || !strcmp(label, "share_home")) {
        const char *path = !strcmp(label, "sync_home") ? "/run/sync-home" : "/run/share-home";
        int fd = front == DESKTOP ? open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600) : -1;
        if (fd < 0 || close(fd))
            printf("UI_TEST failed=service-home\n");
    }
#endif
#ifdef PROBE_TRANSFER
    if (front == TRANSFER_UI_APP) {
        unsigned long tpid = owner_pid(win[front]);
        printf("WM transfer=%s pid=%lu\n", label, tpid);
        if (!strcmp(label, "transfer")) {
            int fd = open("/run/transfer-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", tpid) <= 0 || close(fd))
                printf("UI_TEST failed=transfer-marker\n");
        }
    }
#endif
#if defined(PROBE_MAPS) || defined(PROBE_MAPS_CLEAN)
    if (front == MAPS_APP) {
        unsigned long mpid = owner_pid(win[front]);
        printf("WM maps=%s pid=%lu\n", label, mpid);
#if defined(PROBE_MAPS_CLEAN)
        if (!strcmp(label, "maps_account")) {
#else
        if (!strcmp(label, "maps")) {
#endif
            int fd = open("/run/maps-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", mpid) <= 0 || close(fd))
                printf("UI_TEST failed=maps-marker\n");
        }
    }
#endif
#if defined(PROBE_DRIVE) || defined(PROBE_DRIVE_CLEAN)
#if defined(PROBE_DRIVE_CLEAN)
    static unsigned long last_drive_pid, last_ovi_pid;
#endif
    if (front == DRIVE_APP) {
        unsigned long dpid = owner_pid(win[front]);
        printf("WM drive=%s pid=%lu\n", label, dpid);
#if defined(PROBE_DRIVE_CLEAN)
        unsigned long owid = ovi_window;
        unsigned long opid = owid ? owner_pid(owid) : 0;
        last_drive_pid = dpid;
        last_ovi_pid = opid;
        printf("WM drive_owner=%s window=%lx pid=%lu ovi_window=%lx ovi_pid=%lu\n",
               label, win[front], dpid, owid, opid);
        if (!strcmp(label, "drive_account") || !strcmp(label, "drive_resume") ||
            !strcmp(label, "drive_reopen")) {
            char path[40];
            snprintf(path, sizeof path, "/run/drive_%s",
                     !strcmp(label, "drive_account") ? "account" :
                     !strcmp(label, "drive_resume") ? "resume" : "reopen");
            int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu %lx %lu %lx\n", dpid, win[front], opid, owid) <= 0 ||
                close(fd))
                printf("UI_TEST failed=drive-stage\n");
        }
        if (!strcmp(label, "drive_account")) {
#else
        if (!strcmp(label, "drive")) {
#endif
            int fd = open("/run/drive-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", dpid) <= 0 || close(fd))
                printf("UI_TEST failed=drive-marker\n");
        }
    }
#if defined(PROBE_DRIVE_CLEAN)
    if (front == DESKTOP && label &&
        (!strcmp(label, "drive_exit_home") || !strcmp(label, "drive_exit_home2"))) {
        unsigned long owid = ovi_window;
        unsigned long opid = owid ? owner_pid(owid) : 0;
        printf("WM drive_exit=%s ovi_window=%lx ovi_pid=%lu\n", label, owid, opid);
        char path[48];
        snprintf(path, sizeof path, "/run/%s", label);
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || dprintf(fd, "%lu %lu %lx\n", last_drive_pid, last_ovi_pid, owid) <= 0 ||
            close(fd))
            printf("UI_TEST failed=drive-exit-marker\n");
    }
#endif
#endif
#ifdef PROBE_APPGL
    static int appgl_marked;
    if (front == APPGL_APP) {
        unsigned long apid = owner_pid(win[front]);
        printf("WM appgl=%s pid=%lu\n", label, apid);
        if (!appgl_marked && !strcmp(label, "appgl")) {
            int fd = open("/run/appgl-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0 || dprintf(fd, "%lu", apid) <= 0 || close(fd))
                printf("UI_TEST failed=appgl-marker\n");
            else {
                int done = open("/run/appgl-captured", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
                if (done < 0 || dprintf(done, "%lu", apid) <= 0 || close(done))
                    printf("UI_TEST failed=appgl-captured\n");
                appgl_marked = 1;
            }
        }
    }
    if (!appgl_marked && label &&
        (!strcmp(label, "appgl") || !strcmp(label, "final_home"))) {
        int fd = open("/run/appgl-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd >= 0) {
            if (dprintf(fd, "0") <= 0)
                printf("UI_TEST failed=appgl-marker\n");
            close(fd);
            appgl_marked = 1;
        }
    }
#endif
#ifdef PROBE_SHARE
    if (front == SHARE_UI_APP) {
        printf("WM share=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "share")) {
            int fd = open("/run/share-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=share-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_SYNC
    if (front == SYNC_UI_APP) {
        printf("WM sync=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "sync")) {
            int fd = open("/run/sync-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=sync-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_MAIL
    if (front == MAIL_APP) {
        printf("WM mail=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "mail")) {
            int fd = open("/run/mail-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=mail-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_ACCOUNTS
    if (front == ACCOUNTS_APP || front == EMAIL_SETUP_APP) {
        printf("WM accounts=%s pid=%lu\n", label, owner_pid(win[front]));
        if (front == ACCOUNTS_APP && !strcmp(label, "accounts")) {
            int fd = open("/run/accounts-viewed", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=accounts-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_FEEDS
    if (front == FEEDS_APP) {
        printf("WM feeds=%s pid=%lu\n", label, owner_pid(win[front]));
        if (!strcmp(label, "updated")) {
            int fd = open("/run/feeds-read", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd < 0)
                printf("UI_TEST failed=feeds-marker\n");
            else
                close(fd);
        }
    }
#endif
#ifdef PROBE_SEARCH
    if (front == SEARCH_APP || front == CALC || front == CONTACTS_APP)
        printf("WM search=%s pid=%lu\n", label, owner_pid(win[front]));
#endif
#ifdef PROBE_LOCAL_ACTIONS
    if (front == CONTACTS_APP || front == MESSAGING_APP) {
        printf("WM local=%s pid=%lu\n", label, owner_pid(win[front]));
        char path[64];
        snprintf(path, sizeof path, "/run/local-%s", label);
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || close(fd))
            printf("UI_TEST failed=local-marker\n");
    }
#endif
#ifdef PROBE_HISTORY
    if (front == PHONE_APP || front == MESSAGING_APP) {
        unsigned long pid = owner_pid(win[front]);
        printf("WM history=%s pid=%lu\n", label, pid);
        char path[64];
        /* Bind the read acknowledgement to the foreground process. */
        if (!strcmp(label, "unread"))
            snprintf(path, sizeof path, "/run/history-unread-%lu", pid);
        else
            snprintf(path, sizeof path, "/run/history-%s", label);
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0)
            printf("UI_TEST failed=history-marker\n");
        else
            close(fd);
    }
#endif
}

#ifdef PROBE_DENSITY
#include "density_scan.h"
#endif
static void ui_shot(const char *label) {
#ifdef POWER_CHECK
    /* Keep both long presses on the original clock. A large lock-screen
     * PNG can otherwise block PID 1 in USB delivery past a key edge. */
    if (!strcmp(label, "locked_again")) {
        int fd = open("/run/ui-power-timing", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0 || close(fd))
            printf("UI_TEST failed=power-timing-start\n");
    }
#endif
    long start = msec();
#if defined(MOTION_CHECK) || defined(APPS_CHECK)
    snapshot_label = label;
#endif
    if (need_frame(start, 1) && render_frame(NULL, 1, -1)) {
#ifdef POWER_CHECK
        /* Init and xbridge use CLOCK_MONOTONIC. Serial delivery can
         * reorder their logs, especially during compression of a PNG. */
        printf("WM power_frame=%s start=%ld end=%ld\n", label, start, msec());
#endif
#ifdef PROBE_DENSITY
        if (!strncmp(label, "dense_", 6)) {
            density_shot(label);
            return;
        }
#endif
        ui_save(label);
    } else
        printf("UI_TEST failed=%s\n", label);
#ifdef POWER_CHECK
    if (!strcmp(label, "logo") && unlink("/run/ui-power-timing"))
        printf("UI_TEST failed=power-timing-end\n");
#endif
#if defined(MOTION_CHECK) || defined(APPS_CHECK)
    snapshot_label = NULL;
#endif
}

#ifdef MOTION_CHECK
static void save_motion(void) {
    ui_save(motion_label);
    motion_label = NULL;
    motion_sampled = 0;
}
#endif

/* Fixed actions only. Times are measured from the first valid Home frame. */
enum test_action { IMAGE,
#if defined(DESKTOP_CHECK) || defined(APPS_CHECK)
                   VOLUME_KEY,
#endif
                   TOUCH, TWICE, STROKE, MAPS, KEY, LAUNCH, MINIMIZE, GLIDE, HOLD, PAN,
#ifdef PROBE_CLOCK
                   CONTACT,
#endif
#ifdef MOTION_CHECK
                   PINCH, RETRACT,
#endif
#if defined(PROBE_MEDIA) || defined(PROBE_LOCAL_ACTIONS)
                   DEFAULT_ACTION,
#endif
};
struct test_step {
    int when;
    enum test_action action;
    const char *label;
    int x, y, dx, dy;
};
#ifdef SETTINGS_CHECK
#include "sound_probe.h"
static struct sound_probe slider;
#endif

#define SNAP(at, name) {at, IMAGE, #name, 0, 0, 0, 0}
#define OPEN(at, role, x, y) {at, LAUNCH, NULL, x, y, role, 0}
#include "replay_grid.h"
#define SETTINGS(at) OPEN_TILE(at, DCP_APP)
#define LEAVE(at) {at, MINIMIZE, NULL, 2, 420, 385, 0}
#define LEAVE_UP(at) {at, MINIMIZE, NULL, 220, 853, 0, -650}
#define QUICK(at) {at, HOLD, NULL, 220, 853, 0, -160}
#define BACK(at) PRESS(at, 43, 816)
#define PRESS(at, x, y) {at, TOUCH, NULL, x, y, 0, 0}
#define SWIPE(at, x, y, dx, dy) {at, STROKE, NULL, x, y, dx, dy}
/* Keep the reference frame number in the otherwise unused x delta.
 * Start internal scrolls on Wallpaper, away from all network controls. */
#define DCP_AFTER_SOUND 107900
#define DCP_AFTER_ABOUT 111200
#define DCP_ROW(at, page, x, y) {at, TOUCH, NULL, x, y, page, 0}
#if defined(PR13_OVERLAY) && defined(SETTINGS_CHECK) && !defined(PROBE_NAME)
#define DCP_BRIGHTNESS 407
#define DCP_SCROLL(at, dy) {at, STROKE, "scroll", 223, 430, 0, dy},
#else
#define DCP_BRIGHTNESS 167
#define DCP_SCROLL(at, dy)
#endif
#define SHORT_KEY(at) {at, KEY, NULL, 0, 0, 0, 0}
static const struct test_step steps[] = {
    /* Replay real edges. PR1.3 locks into low power first, then wakes. */
    SNAP(1500, home), SHORT_KEY(2100), SHORT_KEY(3700), SNAP(4600, lock),
#ifdef POWER_CHECK
#include "power_check.h"
#elif defined(MOTION_CHECK)
#include "motion_check.h"
#elif defined(DESKTOP_CHECK)
#include "desktop_check.h"
#elif defined(APPS_CHECK)
#include "apps_check.h"
#elif defined(PROBE_NAME)
#include "probe_steps.h"
#else
    SWIPE(5250, 2, 390, 70, 0), SNAP(6250, cancel),
    {6650, GLIDE, "lock", 2, 390, 395, 0}, SNAP(8100, unlocked),
    SETTINGS(8650), SNAP(11300, settings), {12000, MAPS, NULL, 0, 0, 0, 0},
    SWIPE(12500, 321, DCP_BRIGHTNESS, -145, 0), SNAP(13900, light),
    DCP_ROW(14400, 4, 167, 251), SNAP(15900, phone),
    DCP_ROW(16500, 6, 168, 214), SNAP(18300, display),
    /* MDialog waits 200 ms and runs its content animation for 550 ms
     * after activation. Sample the settled sheet after a 100 ms tap. */
    PRESS(18800, 226, 146), SNAP(20300, timeout), PRESS(20700, 110, 341),
    SNAP(21800, short_timeout), {22200, TOUCH, "leave_display", 43, 816, 0, 0},
    /* Let MCE dim and lock without a key. Sample beyond its covered
     * proximity timeout, then wake through the touchscreen driver. */
    SNAP(49500, standby), {50800, TOUCH, "single_tap", 206, 475, 0, 0}, SNAP(52500, single),
    {53000, TWICE, "wake", 206, 475, 0, 0}, SNAP(54600, woken),
    {55100, STROKE, "resume", 477, 450, -390, 0},
    DCP_ROW(57200, 6, 166, 136), SNAP(59200, battery),
    BACK(59900), BACK(61100), DCP_SCROLL(61500, -500)
    DCP_ROW(62300, 4, 160, 510), SNAP(64000, language),
    DCP_ROW(64700, 14, 155, 136), SNAP(66700, clock),
    PRESS(67300, 217, 305), SNAP(68800, hour_menu), PRESS(69200, 80, 437),
    SNAP(70600, twelve), BACK(71300), DCP_ROW(72500, 14, 178, 215), SNAP(74800, region),
    BACK(75500), DCP_ROW(76800, 14, 172, 296), SNAP(80000, input),
    BACK(80800), BACK(82100), DCP_ROW(83400, 4, 157, 592), SNAP(85500, apps),
    DCP_ROW(86300, 20, 174, 136), SNAP(88400, calendar), BACK(89000), BACK(90300),
    DCP_ROW(91700, 4, 168, 670), SNAP(93100, notification),
    DCP_ROW(93600, 22, 168, 135), SNAP(95200, privacy), BACK(95700),
    DCP_ROW(96700, 22, 168, 216), SNAP(98200, events), BACK(98700), BACK(100000),
    DCP_SCROLL(100400, 500)
#ifdef SETTINGS_CHECK
    {101400, TOUCH, "open_sound", 171, 350, 4, 0},
    {101600, TOUCH, "slider", 198, 216, 0, 0},
#else
    PRESS(101400, 171, 350), PRESS(105400, 198, 216),
#endif
    SNAP(106300, tones),
    PRESS(106800, 110, 216), BACK(107500), DCP_SCROLL(DCP_AFTER_SOUND, -500)
    DCP_ROW(108600, 4, 149, 750), SNAP(110200, about), BACK(110800),
    DCP_SCROLL(DCP_AFTER_ABOUT, 500)
    /* Compare settled Gallery tiles on both visits. PR1.3 shows its
     * 6 px position indicator for 1500 ms after the last layout, then
     * fades it out. Only the first visit loads all the thumbnails. */
    DCP_ROW(112000, 4, 223, 430), SNAP(115800, wallpaper),
    PRESS(116300, 228, 186), SNAP(118000, preview),
    LEAVE(118600), SNAP(120000, editor_home),
    /* The original Settings entry requests the root page over D-Bus.
     * Restore the specific open sheet through Home's task card. */
    SWIPE(120400, 391, 600, -324, 0), OPEN(121500, DCP_APP, 95, 225), SNAP(122400, reopened),
    PRESS(122900, 90, 35), SNAP(125500, discarded),
    PRESS(126100, 228, 186), SNAP(127700, chosen),
    PRESS(128200, 390, 35), SNAP(130300, applied),
    BACK(131000), SNAP(133000, root),
    SHORT_KEY(133700), SHORT_KEY(135000), SNAP(136100, over_dcp),
    SWIPE(136700, 477, 450, -390, 0), SNAP(138400, resumed),
    /* Returning from that card takes us to the switcher. Slide back
     * to Applications before checking its full content and the lock. */
    LEAVE(139000), SWIPE(140300, 60, 600, 324, 0), SNAP(141900, final_home),
    SHORT_KEY(142400), SHORT_KEY(143350), SNAP(144200, last_lock),
    SWIPE(144700, 220, 853, 0, -699), SNAP(146400, last_home),
    {147600, GLIDE, "home", HOME_PAN_X, HOME_PAN_Y, -300, 0},
#endif
};

#ifdef WITH_WORKLOAD
#include "workload.h"
#endif

/* Keep the legacy performance sampling times intact. The N9 path
 * starts later and paces USB captures. Recover idle gaps after snapshots
 * only, leaving gesture spans, app startup and the 15 s standby intact. */
static int replay_time(unsigned step) {
    int at = steps[step].when;
#if !defined(POWER_CHECK) && !defined(DESKTOP_CHECK) && !defined(MOTION_CHECK) && !defined(PROBE_NAME)
    int shorten = 0;
    for (unsigned i = 0; i < step; ++i) {
        if (steps[i].action != IMAGE)
            continue;
        const char *label = steps[i].label;
        int gap = steps[i+1].when - steps[i].when;
        if (!strcmp(label, "unlocked"))
            shorten = 1;
#ifdef APPS_CHECK
        if (shorten && gap > 450)
            at -= gap - 450;
        if (!strcmp(label, "final_home"))
            shorten = 0;
#else
        if (shorten && gap > 400)
            at -= gap - 400;
        if (!strcmp(label, "applied"))
            shorten = 0;
        if (!strcmp(label, "last_home") && gap > 600)
            at -= gap - 600;
#endif
    }
#endif
#ifdef SETTINGS_CHECK
    at += slider.delay;
#if defined(PR13_OVERLAY) && !defined(PROBE_NAME)
    /* These two applets return through another DCP window. Give each
     * exit another 400 ms before the bounded stationary-page check.
     * Preserve the subsequent intervals, including the editor. */
    if (steps[step].when >= DCP_AFTER_SOUND)
        at += 400;
    if (steps[step].when >= DCP_AFTER_ABOUT)
        at += 400;
    /* Spend 400 ms of the idle gap before LEAVE on the stock scrollbar
     * fade. Capture the entire restored body before leaving Settings. */
    if (steps[step].action == IMAGE && !strcmp(steps[step].label, "resumed"))
        at += 400;
#endif
#endif
    return at;
}

#ifdef DESKTOP_CHECK
/* X11 returns the three portrait columns in landscape order. Retain
 * the original centre pixels and the 16 rows on each side. */
enum { KEY_RADIUS = 16, KEY_HEIGHT = KEY_RADIUS*2 + 1 };
static const int key_y[3] = {553, 611, 536};
struct key_band {
    unsigned keys[3][KEY_HEIGHT], book[3][KEY_HEIGHT], display[3][KEY_HEIGHT];
    unsigned index;
    long ms;
};

enum { KEY_SHADOW_ROWS = 13 };

static int read_key_edges(Window target, unsigned long out[3], unsigned band[3][KEY_HEIGHT],
                          char *shadow) {
    const int first = key_y[2] - KEY_RADIUS;
    const int limit = shadow ? HEIGHT : key_y[1]+KEY_RADIUS+1;
    XImage *image = XGetImage(d, target, first, 7, limit-first, 3, AllPlanes, ZPixmap);
    if (!image)
        return 0;
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < KEY_HEIGHT; ++j)
            band[i][j] = XGetPixel(image, key_y[i]-KEY_RADIUS-first+j, i);
        out[i] = band[i][KEY_RADIUS];
    }
    if (shadow) {
        for (int i = 0; i < KEY_SHADOW_ROWS; ++i)
            snprintf(shadow+8*i, 9, "%08lx", XGetPixel(image, HEIGHT-KEY_SHADOW_ROWS-first+i, 2));
    }
    XDestroyImage(image);
    return 1;
}

static void report_key_band(const struct key_band *band) {
    for (int i = 0; i < 3; ++i) {
        char line[20*KEY_HEIGHT+1];
        for (int j = 0; j < KEY_HEIGHT; ++j)
            snprintf(line+20*j, 21, "%08x%06x%06x", band->keys[i][j],
                     band->book[i][j] & 0xffffff, band->display[i][j] & 0xffffff);
        printf("WM KS %u %ld %d %s\n", band->index, band->ms, i, line);
    }
}

/* Observe the two original X clients and the finished scene during
 * Contacts' indicator fade. Fixed samples keep the original 30.8 s
 * schedule; lifecycle frames record Maliit's map, original 350 ms
 * slide animation, Contacts background transition and composited edges. */
#ifdef FAJITA_LINUX_739
static long keyboard_origin;
static unsigned keyboard_scenes, keyboard_waits;

static void inspect_keyboard(long now, long origin) {
    static long last, worst;
    static unsigned observations;
    /* Window inspection can block after the loop clock was read. Timestamp
     * the X11 observation itself, keeping the input schedule on its own clock. */
    long begin_us = frame_us() - origin * 1000;
    long elapsed = begin_us / 1000;
#else
static void inspect_keyboard(long elapsed) {
#endif
    static unsigned sample, frame, book_frame, display_frame;
    static struct key_band last_slide;
    static Window window;
    static int have_keys, have_book, have_display, painted, settled, book_dirty, book_settled;
    static unsigned long last_keys[3], last_book[3], last_display[3];
    static const int times[] = {30800, 31300, 31500, 31700, 31900, 32100, 32400, 35100};
    static const unsigned long settled_keys[3] = {0xfe474747, 0xfd0f0f0f, 0xfa000000};
    static const unsigned long settled_book[3] = {0xe0e1e2, 0xe0e1e2, 0xe0e1e2};
    if (keyboard && keyboard != window) {
        window = keyboard;
#ifdef FAJITA_LINUX_739
        keyboard_origin = origin;
        keyboard_until = now + 1000;
        keyboard_scenes = keyboard_waits = 0;
        last = worst = observations = 0;
#endif
        sample = frame = book_frame = display_frame = 0;
        last_slide = (struct key_band){0};
        have_keys = have_book = have_display = 0;
        painted = settled = book_dirty = book_settled = 0;
        printf("WM key_map window=%lx ms=%ld\n", keyboard, elapsed);
    }
    if (!window || front != CONTACTS_APP || elapsed > 35500) {
#ifdef FAJITA_LINUX_739
        keyboard_until = 0;
#endif
        return;
    }
    unsigned long keys[3] = {0, 0, 0}, book[3] = {0, 0, 0}, display[3] = {0, 0, 0};
#ifdef FAJITA_LINUX_739
    if (!settled) {
        keyboard_observed(begin_us + origin * 1000);
        ++observations;
        if (last && begin_us - last > worst)
            worst = begin_us - last;
        last = begin_us;
    }
#endif
    struct key_band band;
    char *shadow = NULL;
#ifdef KEYBOARD_SLIDE
    /* While the mapped source is black, include the bottom of the
     * existing third column in the same read as its first change. */
    char bottom[8*KEY_SHADOW_ROWS+1];
    if (frame == 1)
        shadow = bottom;
#endif
    int has_keys = read_key_edges(window, keys, band.keys, shadow);
    int has_book = read_key_edges(win[front], book, band.book, NULL);
#ifdef FAJITA_LINUX_739
    long end_us = frame_us() - origin * 1000;
#endif
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < KEY_HEIGHT; ++j) {
            int y = key_y[i]-KEY_RADIUS+j;
            memcpy(&band.display[i][j], previous + 4*(y*WIDTH + 472-i), sizeof(unsigned));
        }
        display[i] = band.display[i][KEY_RADIUS] & 0xffffff;
    }
    if (elapsed <= 35500) {
        if (has_keys && (!have_keys || memcmp(keys, last_keys, sizeof keys))) {
            memcpy(last_keys, keys, sizeof keys);
            have_keys = 1;
#ifdef FAJITA_LINUX_739
            printf("WM key_clock=%u loop=%ld begin_us=%ld end_us=%ld\n",
                   frame, now - origin, begin_us, end_us);
#ifdef KEYBOARD_SLIDE
            if (shadow)
                printf("WM key_onset=%u origin=%ld argb=%s\n", frame, origin, shadow);
#endif
#endif
            printf("WM key_frame=%u ms=%ld keys=%08lx,%08lx,%08lx\n",
                   frame++, elapsed, keys[0], keys[1], keys[2]);
            if (!painted && (keys[0] || keys[1] || keys[2]) &&
                !(keys[0] == 0xff000000 && keys[1] == 0xff000000 && keys[2] == 0xff000000)) {
                painted = 1;
                printf("WM key_paint ms=%ld keys=%08lx,%08lx,%08lx\n",
                       elapsed, keys[0], keys[1], keys[2]);
            }
            if (!settled && !memcmp(keys, settled_keys, sizeof keys)) {
                settled = 1;
                report_key_band(&last_slide);
#ifdef FAJITA_LINUX_739
                keyboard_until = 0;
                printf("WM key_reads=%u longest_us=%ld scenes=%u waits=%u\n",
                       observations, worst, keyboard_scenes, keyboard_waits);
#endif
                printf("WM key_settled ms=%ld keys=%08lx,%08lx,%08lx\n",
                       elapsed, keys[0], keys[1], keys[2]);
            }
        }
        if (has_book && (!have_book || memcmp(book, last_book, sizeof book))) {
            memcpy(last_book, book, sizeof book);
            have_book = 1;
            unsigned long masked[3] = {book[0] & 0xffffff, book[1] & 0xffffff,
                                       book[2] & 0xffffff};
            /* Keep all indices, times and samples in the bounded panel
             * report. desktop_replay.py expands the three record types. */
            printf("WM KB %u %ld %06lx,%06lx,%06lx\n",
                   book_frame++, elapsed, masked[0], masked[1], masked[2]);
            if (memcmp(masked, settled_book, sizeof masked))
                book_dirty = 1;
            else if (book_dirty && !book_settled) {
                book_settled = 1;
                printf("WM book_settled ms=%ld book=%06lx,%06lx,%06lx\n",
                       elapsed, masked[0], masked[1], masked[2]);
            }
        }
        if (!have_display || memcmp(display, last_display, sizeof display)) {
            /* Save the last display change before the existing settled
             * event. A missed window read must leave no usable sample. */
            if (!settled) {
                band.index = display_frame;
                band.ms = elapsed;
                last_slide = has_keys && has_book ? band : (struct key_band){0};
            }
            memcpy(last_display, display, sizeof display);
            have_display = 1;
            printf("WM KD %u %ld %06lx,%06lx,%06lx\n",
                   display_frame++, elapsed, display[0], display[1], display[2]);
        }
    }
    if (sample >= sizeof times / sizeof *times || elapsed < times[sample])
        return;
    if (!has_keys || !has_book)
        return;
    ++sample;
    printf("WM KE %u %ld %08lx,%08lx,%08lx %06lx,%06lx,%06lx %06lx,%06lx,%06lx\n",
           sample, elapsed, keys[0], keys[1], keys[2],
           book[0] & 0xffffff, book[1] & 0xffffff, book[2] & 0xffffff,
           display[0], display[1], display[2]);
}
#ifdef FAJITA_LINUX_739
static void inspect_waiting_keyboard(long now) {
    if (now < keyboard_until && front == CONTACTS_APP) {
        ++keyboard_waits;
        inspect_keyboard(now, keyboard_origin);
    }
}

static void observe_keyboard_scene(void) {
    if (!keyboard_until || front != CONTACTS_APP)
        return;
    long now = msec();
    if (now < keyboard_until) {
        ++keyboard_scenes;
        inspect_keyboard(now, keyboard_origin);
    }
}
#endif
#endif

#if defined(SETTINGS_CHECK) || defined(PROBE_DENSITY) || defined(PROBE_RASTER)
/* Applets can run in a second DCP process. Ask init to inspect the exact
 * window owner while the original applet is on screen. */
static void inspect_applet(const char *label, const char *path) {
    unsigned long pid = owner_pid(win[front]);
    printf("WM applet=%s window=%lx pid=%lu\n", label, win[front], pid);
    int fd = pid > 1 && pid <= INT_MAX ? open(path, O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC, 0600) : -1;
    if (fd < 0 || dprintf(fd, "%lu\n", pid) <= 0)
        printf("UI_TEST failed=applet-owner\n");
    if (fd >= 0)
        close(fd);
}
#endif

#ifdef PROBE_NAME
static long probe_drain;
#endif
/* A real sysuid charging banner can still cover the first icon row.
 * Compare one line of Home with the current scene before starting the
 * script. Leave all drawing, input intervals and capture checks intact. */
static int home_obscured(void) {
    const int row = 80;
    XImage *home = XGetImage(screen_reader(), win[DESKTOP], row, 0, 1, WIDTH, AllPlanes, ZPixmap);
    if (!home)
        return 0;
    int covered = 0;
    for (int x = 0; x < WIDTH; ++x) {
        unsigned shown;
        memcpy(&shown, previous + 4 * (row * WIDTH + x), sizeof shown);
        if ((shown ^ XGetPixel(home, 0, WIDTH - 1 - x)) & 0xffffff) {
            covered = 1;
            break;
        }
    }
    XDestroyImage(home);
    return covered;
}

#ifdef FAJITA_LINUX_739
#include "lock_preview.h"
#endif

#if defined(PR13_UPSTART) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
struct offline_startup { long next; unsigned long owner; long answered_at; };
extern long offline_step(struct offline_startup *, long, const unsigned char *, unsigned long (*)(void));

/* The window belongs to the stock celluid, above Home in landscape X.
 * Check both its owner and the composite before a replay can tap No. */
static unsigned long flight_dialog(void) {
    Window r, parent, *children;
    unsigned count;
    int home = front == DESKTOP && win[DESKTOP];
#ifdef PR13_SETUP
    /* Until start-desktop activates the original Home there may be no
     * ordinary application window below the stock flight dialog. */
    home |= front == EMPTY && !win[DESKTOP];
#endif
    if (!home || guard.window || guard.switching ||
        !XQueryTree(d, root, &r, &parent, &children, &count))
        return 0;
    unsigned long pid = 0;
    for (unsigned i = count; i && children[i-1] != win[DESKTOP]; --i) {
        Window w = children[i-1];
        XWindowAttributes a;
        XClassHint hint = {0};
        if (!XGetWindowAttributes(d, w, &a) || a.map_state != IsViewable || a.class != InputOutput ||
            a.width != HEIGHT || a.height != WIDTH || !XGetClassHint(d, w, &hint))
            continue;
        int cell = hint.res_name && hint.res_class && !strcmp(hint.res_name, "celluid") &&
                   !strcmp(hint.res_class, "Celluid");
        XFree(hint.res_name);
        XFree(hint.res_class);
        if (cell) {
            pid = owner_pid(w);
            break;
        }
    }
    XFree(children);
    return pid;
}
#endif

#if defined(PR13_OVERLAY) && (defined(PR13_OFFLINE_DESKTOP) || defined(POWER_CHECK))
/* The bridge shares the PID namespace with retail init, but not /var.
 * Its init-done job retires first-boot after updating the boot counter. */
static long overlay_init_ms(long now) {
    static unsigned char log[16384];
    extern int64_t scanout_init_ms(const unsigned char *, size_t, int64_t);
    struct stat st;
    if (!lstat("/proc/1/root/var/run/first-boot", &st) || errno != ENOENT)
        return 0;
    int fd = open("/proc/1/root/var/run/boot.log", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return 0;
    int valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && st.st_nlink == 1 &&
                !(st.st_mode & 0022) && st.st_size > 0 && st.st_size < (off_t)sizeof log &&
                read(fd, log, sizeof log) == st.st_size;
    close(fd);
    return valid ? (long)scanout_init_ms(log, st.st_size, now) : 0;
}
#endif

#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
static int64_t ringer_release_us;
extern int64_t scanout_ringer_release(int64_t, int, int);
extern int64_t scanout_ringer_wait(int64_t, int64_t, int64_t);
#endif

#if defined(PR13_OVERLAY) && (defined(MOTION_CHECK) || (defined(SETTINGS_CHECK) && !defined(PROBE_NAME)))
static int row_ready(int y, long late, long *stable) {
    static struct settled_row { int64_t since; int update, y; } wait;
    extern int scanout_row_ready(struct settled_row *, int64_t, int, int);
    int visible = !occupied_slots() && pages.fd >= 0 && front_active();
    int ready = scanout_row_ready(&wait, late, updates, visible ? y : 0);
    if (ready) {
        *stable = late - (long)wait.since;
        wait = (struct settled_row){0};
    }
    return ready;
}
#endif

static void ui_check(long now) {
    static long offset;
#if (defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)) || (defined(PR13_OVERLAY) && defined(POWER_CHECK))
    /* Observe the guest's own event. Leave panel readiness, the session
     * deadline and all intervals within the input script untouched. */
    static long origin;
    if (!origin) {
#ifdef PR13_OVERLAY
        long done = overlay_init_ms(now);
        if (done <= 0)
            return;
#else
        if (access("/run/INIT_DONE", F_OK))
            return;
#endif
#ifdef PR13_REPLAY_STANDBY
        if (access("/run/ui-standby-ready", F_OK))
            return;
#endif
        origin = msec();
#ifdef PR13_OVERLAY
        printf("WM overlay_init_ms=%ld\n", done);
#endif
        printf("WM replay_after=INIT_DONE\n");
    }
#else
    long origin = ready;
#endif
    long elapsed = now - origin - offset;
#ifdef DESKTOP_CHECK
#ifdef FAJITA_LINUX_739
    inspect_keyboard(now, origin + offset);
#else
    inspect_keyboard(elapsed);
#endif
#endif
    static unsigned step;
    static enum role expected = DESKTOP;
    static Window editor;
    static long started;
#ifdef WITH_WORKLOAD
    if (workload_tick && frame_us() >= workload_tick) {
        workload_sample("first");
        workload_tick = 0;
    }
#endif
#if defined(PR13_UPSTART) && !defined(PR13_OFFLINE_DESKTOP) && !defined(POWER_CHECK)
    /* Complete the Cell UI interaction before beginning the Home replay.
     * Keep the original six-second Home budget and the total probe deadline. */
    static struct offline_startup startup;
    static long banner;
    if (!step && !banner) {
        long action = offline_step(&startup, elapsed, previous, flight_dialog);
        if (action > 1) {
            ui_tap(240, 535);
            printf("WM flight_decline=%ld ms=%ld\n", action, elapsed);
        } else if (action == -2) {
            banner = elapsed;
            printf("WM sim_banner_ms=%ld\n", banner);
        } else if (action == -1) {
            printf("UI_TEST failed=offline-startup ms=%ld owner=%lu response=%ld\n",
                   elapsed, startup.owner, startup.answered_at);
            ui_save("offline_failure");
            probe_drain = msec() + 2000;
            step = sizeof steps / sizeof steps[0];
        }
        return;
    }
    elapsed -= banner;
#endif
    if (step >= sizeof steps / sizeof steps[0])
        return;
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
    // Once pressed, finish its matching release even across a lock transition.
    if (ringer_release_us) {
        if (scanout_ringer_wait(ringer_release_us, frame_us(), 1))
            return;
    } else
#endif
    if (elapsed < replay_time(step) || guard.switching || guard.phase == OPENING || guard.phase == CLOSING)
        return;
    if (!step && front == DESKTOP && win[DESKTOP]) {
        /* The original MBanner timeout is 5 s. Cap the first capture at
         * 6 s into the Home replay even if the overlay never leaves. */
        if (offset < 4500 && home_obscured()) {
            offset += 100;
            return;
        }
        if (offset)
            printf("WM startup_overlay_ms=%ld\n", offset);
    }
#ifdef FAJITA_LINUX_739
    if (steps[step].action == IMAGE && !strcmp(steps[step].label, "lock")) {
        /* Share Home's existing budget. Leave the stock preview, keys,
         * subsequent gesture intervals and all image checks untouched. */
        static int waited;
        if (offset < 4500 && lock_preview()) {
            offset += 100;
            waited += 100;
            return;
        }
        if (waited)
            printf("WM lock_overlay_ms=%d\n", waited);
    }
#endif
    const struct test_step *op = &steps[step++];
#if defined(PR13_OVERLAY) && defined(POWER_CHECK)
    if (op->action == LAUNCH && op->dx == POWER_APP) {
        extern _Bool scanout_power_target(const unsigned char *, int, int);
        if (front != DESKTOP || !scanout_power_target(previous, op->x, op->y)) {
            printf("UI_TEST failed=launcher-power\n");
            step = sizeof steps / sizeof steps[0];
            return;
        }
        printf("WM tile=fajita-power y=%d\n", op->y);
    }
#endif
#if defined(PR13_OVERLAY) && (defined(DESKTOP_CHECK) || defined(MOTION_CHECK) || defined(PROBE_ANGRYBIRDS))
    struct test_step located;
#ifdef PROBE_ANGRYBIRDS
    if (op->action == LAUNCH && op->dx == ANGRY_BIRDS_APP) {
        extern int scanout_game_y(const unsigned char *, int, int, int);
        located = *op;
        located.y = scanout_game_y(previous, op->x, op->y, HOME_ROW_PITCH);
#else
    if (op->action == LAUNCH && (op->dx == GUIDE_APP || op->dx == CALC)) {
        extern int scanout_launcher_y(const unsigned char *, int, int, int, _Bool);
        located = *op;
        located.y = scanout_launcher_y(previous, op->x, op->y, HOME_ROW_PITCH, op->dx == GUIDE_APP);
#endif
        if (front != DESKTOP || !located.y) {
            printf("UI_TEST failed=launcher-%s\n", name_of[op->dx]);
            step = sizeof steps / sizeof steps[0];
            return;
        }
        printf("WM tile=%s y=%d\n", name_of[op->dx], located.y);
        op = &located;
    }
#endif
#if defined(PR13_OVERLAY) && defined(MOTION_CHECK)
    if (op->action == LAUNCH && op->dx == CLOCK_APP) {
        extern _Bool scanout_clock_target(const unsigned char *, int, int);
        int active = front == DESKTOP && !locking() && !guard.window && !guard.standby;
        int match = active && scanout_clock_target(previous, op->x, op->y);
        long late = elapsed - replay_time(step - 1), stable;
        int ready = row_ready(match ? op->y : 0, late, &stable);
        if (!ready) {
            --step;
            return;
        }
        if (ready < 0) {
            printf("UI_TEST failed=clock-target\n");
            ui_shot("clock_target");
            step = sizeof steps / sizeof steps[0];
            return;
        }
        printf("WM clock_target=%d y=%d page=%d stable_ms=%ld wait_ms=%ld\n",
               op->x, op->y, updates, stable, late);
        offset += late;
    }
#endif
#if defined(PR13_OVERLAY) && defined(SETTINGS_CHECK) && !defined(PROBE_NAME)
    struct test_step located;
    int scroll = op->action == STROKE && op->label && !strcmp(op->label, "scroll");
    if (scroll || (op->action == TOUCH && op->dx)) {
        extern int scanout_settings_y(const unsigned char *, int, int, int);
        located = *op;
        int active = front == DCP_APP && !locking() && !guard.window && !guard.standby;
        located.y = active ? scanout_settings_y(previous, scroll ? 4 : op->dx, op->y, op->dy) : 0;
        if (scroll && (located.y + op->dy < 96 || located.y + op->dy >= HEIGHT))
            located.y = 0;
        if (active && (scroll || (step > 1 && op[-1].label && !strcmp(op[-1].label, "scroll")))) {
            long late = elapsed - replay_time(step - 1), stable;
            int ready = row_ready(located.y, late, &stable);
            if (!ready) {
                --step;
                return;
            }
            if (ready > 0) {
                printf("WM settings_target=%d y=%d stable_ms=%ld wait_ms=%ld\n",
                       op->when, located.y, stable, late);
                /* Keep the next action's interval from this actual drag
                 * or tap, even if Back needed time to finish first. */
                offset += late;
            } else
                located.y = 0;
        }
        if (!located.y) {
            printf("UI_TEST failed=settings-target-%d\n", op->when);
            ui_shot("settings_target");
            step = sizeof steps / sizeof steps[0];
            return;
        }
        op = &located;
    }
#endif
#ifdef UI_TRACE
    if (!started)
        trace_event(TRACE_STEP, trace_now(), step, op->action, win[front]);
#endif
#ifdef SETTINGS_CHECK
    /* A missing idle transition must stop the test before an intended
     * unlock swipe can minimize Settings or a tap can change a setting. */
    static long inactive;
    static Window idle_lock;
    if (inactive) {
        int full = op->label && (!strcmp(op->label, "woken") || !strcmp(op->label, "resume"));
        if (!op->label || !lock_is_ready() || guard.delay != 15 || guard.standby != !full ||
            (idle_lock && idle_lock != guard.window)) {
            printf("UI_TEST failed=idle-%s\n", op->label ? op->label : "unknown");
            step = sizeof steps / sizeof steps[0];
            return;
        }
        if (!idle_lock) {
            idle_lock = guard.window;
            printf("WM idle_ms=%ld sample_ms=%ld\n", guard.changed - inactive, now - inactive);
        }
        if (!strcmp(op->label, "resume"))
            inactive = 0;
    }
#endif
#ifdef APPS_CHECK
    /* The fixed Music test must remain muted, even if its menu tap missed. */
    if (((op->action == TOUCH && (front == MUSIC_APP || op->label)) || op->action == VOLUME_KEY)
        && observed_volume != 0) {
        printf("UI_TEST failed=mute\n");
        step = sizeof steps / sizeof steps[0];
        return;
    }
#endif
#ifdef PROBE_SEARCH
    /* With no local contact the first row offers a web search. */
    if (front == SEARCH_APP && op->action == LAUNCH && op->dx == CONTACTS_APP &&
        access("/run/search-indexed", F_OK)) {
        printf("UI_TEST failed=search-index\n");
        step = sizeof steps / sizeof steps[0];
        return;
    }
#endif
#ifdef PROBE_ACCOUNTS
    if (front == EMAIL_SETUP_APP && expected == ACCOUNTS_APP && op->label &&
        !strcmp(op->label, "email_setup"))
        expected = EMAIL_SETUP_APP;
    else if (front == ACCOUNTS_APP && expected == EMAIL_SETUP_APP && op->label &&
             !strcmp(op->label, "email_return"))
        expected = ACCOUNTS_APP;
#endif
#ifdef PROBE_MAIL
    if (front == ACCOUNTS_APP && expected == MAIL_APP && op->label &&
        !strcmp(op->label, "mail_accounts"))
        expected = ACCOUNTS_APP;
#endif
#ifdef PROBE_SYNC
    if (front == SYNC_UI_APP && expected == DESKTOP && op->label && !strcmp(op->label, "sync"))
        expected = SYNC_UI_APP;
#endif
#ifdef PROBE_SHARE
    if (front == SHARE_UI_APP && expected == DESKTOP && op->label && !strcmp(op->label, "share"))
        expected = SHARE_UI_APP;
#endif
#ifdef PROBE_TRANSFER
    if (front == TRANSFER_UI_APP && expected == DESKTOP && op->label && !strcmp(op->label, "transfer"))
        expected = TRANSFER_UI_APP;
#endif
#ifdef PROBE_APPGL
    if (front == APPGL_APP && expected == DESKTOP && op->label && !strcmp(op->label, "appgl"))
        expected = APPGL_APP;
    else if (front == DESKTOP && expected == APPGL_APP && op->label && !strcmp(op->label, "final_home"))
        expected = DESKTOP;
#endif
#ifdef PROBE_MAPS
    if (front == MAPS_APP && expected == DESKTOP)
        expected = MAPS_APP;
    else if (front == DESKTOP && expected == MAPS_APP && op->label && !strcmp(op->label, "final_home"))
        expected = DESKTOP;
#endif
#ifdef PROBE_DRIVE
    if (front == DRIVE_APP && expected == DESKTOP)
        expected = DRIVE_APP;
    else if (front == DESKTOP && expected == DRIVE_APP && op->label && !strcmp(op->label, "final_home"))
        expected = DESKTOP;
#endif
#ifdef PROBE_MAPS_CLEAN
    if (front == MAPS_APP || front == ACCOUNTS_APP || front == DESKTOP)
        expected = front;
#endif
#ifdef PROBE_DRIVE_CLEAN
    if (front == DRIVE_APP || front == ACCOUNTS_APP || front == DESKTOP)
        expected = front;
#endif
    if (front != expected) {
        printf("UI_TEST failed=foreground\n");
        step = sizeof steps / sizeof steps[0];
        return;
    }
#ifdef WITH_WORKLOAD
    if (!started)
        workload_action(op);
#endif
#ifdef MOTION_CHECK
    /* Keep the real bridge moving during a menu dismiss. A sleeping
     * tap here can skip almost the entire original slide. */
    if (op->action == TOUCH && started) {
        if (now - started < 100)
            --step;
        else {
            ui_point(0, 0, 0);
            started = 0;
        }
        return;
    }
    /* Clock and Contacts run uninterrupted. No mid-transition PNG. */
    stream_app = op->action == LAUNCH && !op->label ? name_of[op->dx] : NULL;
    entry_end = (struct entry_end){0};
    motion_path = stream_app;
    motion_points = 0;
    if (motion_label) {
        printf("UI_TEST failed=%s\n", motion_label);
        motion_label = NULL;
    }
    if ((op->action == LAUNCH || op->action == TOUCH) && op->label) {
        motion_label = op->label;
        motion_role = op->action == LAUNCH ? (enum role)op->dx : DESKTOP;
        motion_edge = op->dy;
        if (motion_role == DESKTOP) {
            started = now;
            ui_point(panel_x(op->x), panel_y(op->y), 1);
            --step;
            return;
        }
        if (motion_role == CALC)
            remember_button(op->y);
        motion_path = op->label;
    }
#endif
    switch (op->action) {
#ifdef MOTION_CHECK
    case PINCH: {
        if (!retire_frames(0))
            ++errors;
        pinch_name = op->label;
        int paired = 0;
        long start = msec(), capture = 0;
        for (int i = 0; i <= 20; ++i) {
            pinch_pair = i + 1;
            int x = op->x + op->dx * i / 20, y = op->y + op->dy * i / 20;
            ui_slot(8, panel_x(x), panel_y(y), 1);
            ui_slot(3, panel_x(WIDTH - x), panel_y(HEIGHT - y), 1);
            ui_report();
            if (front == DESKTOP && finger.state == FORWARD && simulated.live == 2 &&
                simulated.active[0].slot == 3 && simulated.active[0].id == 0 &&
                simulated.active[1].slot == 8 && simulated.active[1].id == 1)
                ++paired;
            usleep(25000);
            if (i == 9) {
                /* Hold this pair for the comparison. Keep servicing the
                 * display while Home consumes the preceding positions. */
                long before = msec();
                for (int j = 0; j < 9; ++j) {
                    if (!need_frame(msec(), 1) || !render_frame(NULL, 0, -1))
                        ++errors;
                    usleep(16667);
                }
                ui_shot(op->label);
                capture = msec() - before;
            } else if (!need_frame(msec(), 1) || !render_frame(NULL, 0, -1))
                ++errors;
        }
        if (!retire_frames(0))
            ++errors;
        pinch_name = NULL;
        ui_slot(3, 0, 0, 0);
        ui_slot(8, 0, 0, 0);
        ui_report();
        printf("WM pinch=%s pairs=%d released=%d ms=%ld capture_ms=%ld\n", op->label, paired,
               finger.state == IDLE && !simulated.live, msec() - start - capture, capture);
        break;
    }
#endif
    case PAN:
        /* Sample both neighbours outside the timed glide. Backtrack before
         * lifting to check the entire restored launcher as well. */
        for (int i = 0; i <= 36; ++i) {
            int phase = i < 16 ? i : i < 32 ? 32 - i : 0;
            ui_point(panel_x(op->x + op->dx * phase / 16), panel_y(op->y + op->dy * phase / 16), 1);
            usleep(21000);
            if (i == 16)
                ui_shot(op->label);
            else if (!need_frame(msec(), 1) || !render_frame(NULL, 0, -1))
                ++errors;
        }
        ui_point(0, 0, 0);
        break;
    case HOLD: {
        if (!started)
            started = now;
        long elapsed = now - started;
        if (elapsed >= (op->dy ? 800 : 1250)) {
            ui_point(0, 0, 0);
            started = 0;
        } else {
            int phase = elapsed < 220 ? (int)elapsed : 220;
            ui_point(panel_x(op->x), panel_y(op->y + op->dy * phase / 220), 1);
            --step;
        }
        break;
    }
    case GLIDE: {
        /* Wall-clock motion through the normal frame loop. Keep holding
         * while reversing the Home pan. Never count a screenshot pause. */
        int pan = !strcmp(op->label, "home");
#ifdef PROBE_RASTER
        pan |= !strcmp(op->label, "settings");
#endif
        int duration = pan ? 3200 : 900;
        if (!started) {
            started = now;
            if (!retire_frames(0))
                ++errors;
#ifdef MOTION_CHECK
            if (pan)
                memcpy(pan_watch.home, previous, SURFACE_BYTES);
#endif
            begin_motion(op->label);
#ifdef MOTION_CHECK
            if (!pan)
                unlock_origin = (unsigned)motion.when;
#endif
        }
        long elapsed = now - started;
        if (elapsed >= duration) {
            if (!retire_frames(0))
                ++errors;
            end_motion();
#ifdef MOTION_CHECK
            unlock_origin = 0;
            if (pan)
                printf("WM pan frames=%u positions=%u left=%d right=%d jump=%d splits=%u pages=%u\n",
                       pan_watch.frames, pan_watch.positions, pan_watch.left, pan_watch.right,
                       pan_watch.jump, pan_watch.splits, pan_pages);
#endif
#ifdef WITH_WORKLOAD
            workload_end();
#endif
            ui_point(0, 0, 0);
            started = 0;
        } else {
            int phase = pan ? (int)(elapsed % 1600) : (int)elapsed;
            if (pan && phase > 800)
                phase = 1600 - phase;
            int x = op->x + op->dx * phase / (pan ? 800 : duration);
            int y = op->y + op->dy * phase / (pan ? 800 : duration);
            ui_point(panel_x(x), panel_y(y), 1);
            --step;
        }
        break;
    }
    case IMAGE:
#if defined(PROBE_DENSITY) || defined(PROBE_RASTER)
#ifdef PROBE_RASTER
        if (!strcmp(op->label, "settings"))
#else
        if (!strcmp(op->label, "dense_settings"))
#endif
            inspect_applet(op->label, "/run/ui-density");
#endif
#ifdef SETTINGS_CHECK
#ifdef PROBE_WALLPAPER
        if (!strcmp(op->label, "wallpaper"))
            inspect_applet(op->label, "/run/ui-wallpaper");
#else
        if (!strcmp(op->label, "settings"))
            inspect_applet(op->label, "/run/ui-settings");
#if defined(PR13_OVERLAY) && !defined(PROBE_NAME)
        if (!strcmp(op->label, "preview"))
            inspect_applet(op->label, "/run/ui-wallpaper");
#endif
#endif
        if (!strcmp(op->label, "battery"))
            inspect_applet(op->label, "/run/ui-battery");
        if (!strcmp(op->label, "clock"))
            inspect_applet(op->label, "/run/ui-clock");
        if (!strcmp(op->label, "twelve"))
            inspect_applet(op->label, "/run/ui-twelve");
        if (!strcmp(op->label, "about"))
            inspect_applet(op->label, "/run/ui-about");
#endif
#ifdef WITH_WORKLOAD
        workload_end();
#endif
        ui_shot(op->label);
#if defined(PR13_OVERLAY) && defined(SETTINGS_CHECK) && !defined(PROBE_NAME)
        if (!strcmp(op->label, "settings")) {
            extern _Bool scanout_settings_root(const unsigned char *);
            if (front != DCP_APP || locking() || guard.window || guard.standby || guard.switching ||
                !scanout_settings_root(previous)) {
                printf("UI_TEST failed=settings-layout\n");
                step = sizeof steps / sizeof steps[0];
                return;
            }
        }
#endif
#if defined(FAJITA_LINUX_739) && defined(DESKTOP_CHECK)
        /* Pay back only actual overlay waits. IDLE_SNAP keeps at least
         * x ms after the readback. The last wake needs its full standby
         * interval before the fixed 150 s deadline. */
        if (offset && op->x && step < sizeof steps / sizeof steps[0]) {
            long spare = origin + offset + steps[step].when - msec() - op->x;
            if (spare > 0) {
                long saved = spare < offset ? spare : offset;
                offset -= saved;
                printf("WM desktop_idle=%s saved_ms=%ld remaining_ms=%ld\n", op->label, saved, offset);
            }
        }
#endif
#ifdef SETTINGS_CHECK
        /* The checked readback has retired every submitted page. Bracket
         * both original sheet dismissals independently of the button tap. */
        if (!strcmp(op->label, "reopened") || !strcmp(op->label, "chosen")) {
            sheet = !strcmp(op->label, "reopened") ? "cancel" : "done";
            printf("WM sheet=%s begin=%d swap=%u\n", sheet, updates, sheet_serial);
        } else if (sheet) {
            printf("WM sheet=%s end=%d swap=%u\n", sheet, updates, sheet_serial);
            sheet = NULL;
        }
#endif
        /* Home stays mapped behind sysuid. Keep the failed readback, but
         * never send the remaining application taps to the lock surface. */
        if (!strcmp(op->label, "unlocked") &&
            (locking() || guard.window || guard.standby || guard.switching)) {
            printf("UI_TEST failed=unlock\n");
            step = sizeof steps / sizeof steps[0];
            return;
        }
#if defined(WITH_WORKLOAD) && defined(APPS_CHECK)
        /* Audio is already running. Start after completing the PNG. */
        if (!strcmp(op->label, "playing"))
            workload_begin("advanced", 0);
#endif
#ifdef PROBE_NAME
        /* Only the final scheduled readback arms the short return. Do
         * not mistake the stop-on-failure step sentinel for completion. */
        if (step == sizeof steps / sizeof steps[0])
            probe_drain = msec() + 2000;
#endif
        if (!strcmp(op->label, "preview"))
            editor = win[DCP_APP];
        if ((!strcmp(op->label, "preview") || !strcmp(op->label, "reopened") ||
             !strcmp(op->label, "chosen")) && (!dcp_parent ||
              (!strcmp(op->label, "reopened") && editor != win[DCP_APP]))) {
            printf("UI_TEST failed=editor\n");
            step = sizeof steps / sizeof steps[0];
        }
        break;
    case LAUNCH:
        expected = (enum role)op->dx;
        ui_tap(op->x, op->y);
        break;
#ifdef MOTION_CHECK
    case RETRACT:
    case MINIMIZE: {
        /* A sleeping ui_drag can skip a one-refresh exposure at gesture
         * recognition. Exercise the normal poll, read and flip loop. */
        if (!started) {
            if (!retire_frames(0))
                ++errors;
            started = now;
            edge_begin(&edge_probe, previous, op->dx, op->dy, frame_us());
            printf("WM edge=%s id=%lx dx=%d dy=%d start=%d probes=%d tag=%u\n",
                   name_of[front], win[front], op->dx, op->dy, updates, edge_probe.count,
                   motion_tag(previous, WIDTH*4, TAG_UPRIGHT));
        }
        int elapsed = now - started;
        if (elapsed >= 700) {
            if (!retire_frames(0))
                ++errors;
            printf("WM edge_end=%d pages=%u checked=%u redirect=%u release=%u\n",
                   updates, edge_probe.pages, edge_probe.checked, edge_probe.redirects, edge_probe.releases);
            edge_probe.start = 0;
            ui_point(0, 0, 0);
            started = 0;
            if (op->action == MINIMIZE)
                expected = DESKTOP;
        } else {
            int phase = elapsed;
            if (op->action == RETRACT)
                phase = 2*(elapsed < 350 ? elapsed : 700-elapsed);
            ui_point(panel_x(op->x + op->dx*phase/700), panel_y(op->y + op->dy*phase/700), 1);
            --step;
        }
        break;
    }
#else
    case MINIMIZE:
        expected = DESKTOP;
        ui_drag(op->x, op->y, op->dx, op->dy);
        break;
#endif
#ifdef PROBE_CLOCK
    case CONTACT:
        /* Keep dispatching frames between down, readback and release. */
        if (op->dx)
            ui_point(panel_x(op->x), panel_y(op->y), 1);
        else
            ui_point(0, 0, 0);
        break;
#endif
    case TOUCH:
#ifdef SETTINGS_CHECK
        if (op->label && !strcmp(op->label, "open_sound"))
            slider.opened = now;
        if (op->label && !strcmp(op->label, "slider")) {
            /* Only inspect an active page while the writer is quiescent. */
            const unsigned char *pixels = NULL;
            if (observed_volume == 1 && !occupied_slots() &&
                pages.fd >= 0 && front_active())
                pixels = pages.data[pages.front];
            long elapsed = now - slider.opened;
            int result = sound_target(&slider, elapsed, pixels, stride);
            if (result < 0) {
                printf("UI_TEST failed=sound-target\n");
                step = sizeof steps / sizeof steps[0];
                return;
            }
            if (!result) {
                --step;
                return;
            }
            printf("WM sound_slider=%d stable_ms=%ld tap_ms=%ld\n", slider.inset, slider.stable, elapsed);
            /* Keep the full 900 ms before readback and all later intervals. */
            slider.delay = now - origin - offset + 900 - replay_time(step);
        }
#endif
        ui_tap(op->x, op->y);
#ifdef SETTINGS_CHECK
        if (op->label && !strcmp(op->label, "leave_display"))
            inactive = msec();
#endif
        break;
    case TWICE:
        ui_tap(op->x, op->y);
        usleep(90000);
        ui_tap(op->x, op->y);
        break;
    case STROKE: ui_drag(op->x, op->y, op->dx, op->dy); break;
#if defined(DESKTOP_CHECK) || defined(APPS_CHECK)
    case VOLUME_KEY:
        if (!replay_volume_key(now / 1000, (now % 1000) * 1000, op->x, op->y))
            printf("UI_TEST failed=volume-key\n");
#if defined(PR13_OVERLAY) && defined(DESKTOP_CHECK)
        ringer_release_us = op->y && step < sizeof steps / sizeof steps[0] &&
                            steps[step].action == VOLUME_KEY && !steps[step].y && steps[step].x == op->x
                            ? scanout_ringer_release(frame_us(), op->when, steps[step].when) : 0;
#endif
        break;
#endif
#if defined(PROBE_MEDIA) || defined(PROBE_LOCAL_ACTIONS)
    case DEFAULT_ACTION: {
        expected = (enum role)op->dx;
        int fd = open(op->label, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0)
            printf("UI_TEST failed=action-marker\n");
        else
            close(fd);
        break;
    }
#endif
    case MAPS:
    case KEY: {
        const char *path = op->action == MAPS ? "/run/ui-inspect" : "/run/ui-key";
#ifdef POWER_CHECK
        if (op->action == KEY && op->x)
            path = "/run/ui-hold";
#endif
#ifdef DESKTOP_CHECK
        if (op->action == MAPS && op->x)
            path = "/run/ui-first-book";
#endif
#ifdef PROBE_FOLLOW
        if (op->action == MAPS && op->x)
            path = "/run/ui-next";
#ifdef PROBE_NAVIGATION_COMMS
        if (op->action == MAPS && op->x == 2)
            path = "/run/ui-phone";
        if (op->action == MAPS && op->x == 3)
            path = "/run/ui-mail";
#endif
#endif
        int f = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (f < 0)
            printf("UI_TEST failed=signal\n");
        else
            close(f);
        break;
    }
    }
}
