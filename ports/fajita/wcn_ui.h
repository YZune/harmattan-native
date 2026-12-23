/* Replay through the same type-B contacts as the other device checks.
 * No host commands, passwords or alternative UI are involved. */
#include "ui_owner.h"
#include "wcn_shots.h"

/* The scan is live. Never assume the saved network has a fixed row.
 * Remember only the rendered title of the connected IAP in RAM. Require
 * the full title on black, then the same white glyphs on the selected
 * blue row before touching Connect. Reject clipped or ambiguous names. */
enum { NAME_WIDTH = 320, NAME_HEIGHT = 30 };
static unsigned char title[NAME_HEIGHT][NAME_WIDTH];
static int selected_row;

static const unsigned char *settings_pixel(int x, int y) {
    return previous + 4 * (WIDTH*y + x);
}

static int remember_title(void) {
    int ink = 0;
    for (int y = 0; y < NAME_HEIGHT; ++y)
        for (int x = 0; x < NAME_WIDTH; ++x) {
            const unsigned char *p = settings_pixel(96+x, 117+y);
            if (p[0] != p[1] || p[1] != p[2] || (x >= NAME_WIDTH-24 && p[0]))
                return 0;
            title[y][x] = p[0];
            ink += p[0] == 255;
        }
    return ink > 0;
}

static int matches_title(int row, int selected) {
    const unsigned char *edge = settings_pixel(5, row);
    if (selected && (edge[0] < 160 || edge[2] > 80))
        return 0;
    for (int y = 0; y < NAME_HEIGHT; ++y)
        for (int x = 0; x < NAME_WIDTH; ++x) {
            const unsigned char *p = settings_pixel(96+x, row-16+y);
            unsigned char v = title[y][x];
            if (selected ? ((p[0] == 255 && p[1] == 255 && p[2] == 255) != (v == 255)) :
                           (p[0] != v || p[1] != v || p[2] != v))
                return 0;
        }
    return 1;
}

static int pick_saved(void) {
    for (int row = 206; row <= 766; row += 80)
        if (matches_title(row, 0)) {
            if (selected_row)
                return 0;
            selected_row = row;
        }
    if (!selected_row)
        return 0;
    ui_tap(205, selected_row);
    return !errors;
}

static int settings_snapshot(int index) {
    char path[64];
    snprintf(path, sizeof path, FRAME_DIR "/owner%d", index);
    int fd = open(path, O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0)
        return 0;
    unsigned long pid = win[DCP_APP] ? owner_pid(win[DCP_APP]) : 0;
    int written = dprintf(fd, "%lu", pid);
    if (close(fd) || written <= 0 || !retire_frames(0))
        return 0;
    scale_reference();
    return readback(frame) && capture(index);
}

static int settings_frame(long now) {
    static int step, screen;
    static long start;
    enum action { SNAP, TAP, DRAG, DISCONNECT, SELECT, JOIN };
    static const struct { int at, action, x, y; } steps[] = {
        {3000, SNAP, WLAN_MAIN, 0},
        {5200, TAP, 380, 17},
        {7400, SNAP, WLAN_MENU, 0},
        {9500, TAP, 240, 725},
        {11900, TAP, 195, 130},
        {17500, SNAP, WLAN_INTERNET, 0},
        {19900, TAP, 200, 615},
        {23100, SNAP, WLAN_SAVED, 0},
        {25300, TAP, 210, 310},
        {28100, SNAP, WLAN_EDITOR, 0},
        {30500, TAP, 440, 425},
        {32600, SNAP, WLAN_SECURITY, 0},
        {34600, TAP, 430, 310},
        {37000, TAP, 210, 605},
        {39600, SNAP, WLAN_ADVANCED, 0},
        {42000, TAP, 425, 440},
        {44200, SNAP, WLAN_DNS, 0},
        {46500, TAP, 90, 75},
        {48900, TAP, 435, 290},
        {51800, SNAP, WLAN_AUTO, 0},
        {54900, TAP, 380, 70},
        {58600, SNAP, WLAN_STORED, 0},
        {61200, TAP, 45, 820},
        {64500, TAP, 175, 695},
        {68200, SNAP, WLAN_NEW, 0},
        {70400, TAP, 90, 75},
        {74400, TAP, 200, 530},
        {85600, SNAP, WLAN_SCAN, 0},
        {88200, DRAG, -395, 665},
        {91400, SNAP, WLAN_MORE, 0},
        {94200, TAP, 90, 75},
        {98400, DRAG, -395, 665},
        {101600, TAP, 180, 735},
        {105100, SNAP, WLAN_COUNTERS, 0},
        {108200, TAP, 45, 820},
        {111400, DRAG, 410, 190},
        {115200, SNAP, WLAN_RETURN, 0},
        {120300, TAP, 205, 205},
        {123800, SNAP, WLAN_READY, 0},
        {127500, DISCONNECT, 235, 485},
        {134000, SNAP, WLAN_DOWN, 0},
        {138000, TAP, 430, 290},
        {142000, SNAP, WLAN_OFF, 0},
        {146000, TAP, 430, 290},
        {151000, SNAP, WLAN_ON, 0},
        {154000, TAP, 205, 205},
        {165000, SNAP, WLAN_LIST, 0},
        {166000, SELECT, 0, 0},
        {168500, SNAP, WLAN_CHOSEN, 0},
        {169500, JOIN, 385, 70},
        {185000, SNAP, WLAN_BACK, 0},
        {188000, TAP, 380, 17},
        {191000, SNAP, WLAN_STATUS, 0},
        {193000, TAP, 195, 260},
        {203500, SNAP, WLAN_REFRESH, 0},
        {206000, TAP, 90, 75},
        {210000, SNAP, WLAN_FINAL, 0},
    };

    if (step == (int)(sizeof steps / sizeof steps[0]))
        return screen == WLAN_SHOTS;
    if (!start) {
        if (access(FRAME_DIR, F_OK))
            return 1;
        start = now;
    }
    if (locking() || guard.standby || pages.fd < 0)
        return 0;
    long delay = now - start - steps[step].at;
    if (delay < 0)
        return 1;
    if (delay > 1500)
        return 0;
    int action = steps[step].action, x = steps[step].x, y = steps[step].y;
    ++step;
    if (action == SNAP) {
        if (x != screen || !settings_snapshot(screen))
            return 0;
        if (x == WLAN_SCAN && !remember_title())
            return 0;
        ++screen;
    } else if (action == SELECT) {
        return pick_saved();
    } else if (action == DRAG) {
        ui_drag(220, y, 0, x);
    } else {
        if (action == DISCONNECT && access("/run/wcn-user", F_OK))
            return 0;
        if (action == JOIN && (!selected_row || !matches_title(selected_row, 1)))
            return 0;
        ui_tap(x, y);
    }
    return !errors;
}
