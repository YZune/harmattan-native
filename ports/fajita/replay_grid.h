/* Generated from launcher_grid.py. Do not edit by hand. */
/* Touch targets only. Home places the installed entries in PR1.3
 * launcherbuttons.data order, then Terminal and optional Power.
 * Task cards and the quick launch bar have their own coordinates. */
#ifndef FAJITA_REPLAY_GRID_H
#define FAJITA_REPLAY_GRID_H
enum {
    TILE_PHONE_APP, TILE_CONTACTS_APP, TILE_SEARCH_APP, TILE_BROWSER_APP,
    TILE_MESSAGING_APP, TILE_MAIL_APP, TILE_CALENDAR_APP, TILE_CLOCK_APP,
    TILE_CAMERA_APP, TILE_GALLERY_APP, TILE_MUSIC_APP, TILE_VIDEO_APP,
    TILE_MAPS_APP, TILE_DRIVE_APP, TILE_ACCOUNTS_APP, TILE_DCP_APP,
    TILE_CALC, TILE_OFFICE_APP, TILE_FEEDS_APP, TILE_NOTES,
    TILE_GUIDE_APP, TILE_ANGRY_BIRDS_APP, TILE_TERMINAL_APP, TILE_POWER_APP
};
#define TILE_X(role) (69 + 114 * (TILE_##role % 4))
#define TILE_Y(role) (100 + 148 * (TILE_##role / 4))
#define OPEN_TILE(at, role) OPEN(at, role, TILE_X(role), TILE_Y(role))
#define BUTTON_X(role) (TILE_X(role) + (-56))
#define BUTTON_Y(role) (TILE_Y(role) + (-44))
#define BUTTON_W 112
#define BUTTON_H 118
#define BUTTON_CAPTION_Y 92
#define HOME_PAN_X 390
#define HOME_PAN_Y 780
#endif
