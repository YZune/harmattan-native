/* Generated from launcher_grid.py. Do not edit by hand. */
/* Touch targets only. Task cards and the quick launch bar have
 * their own coordinates. Home reads the retail desktop files. */
#ifndef FAJITA_REPLAY_GRID_H
#define FAJITA_REPLAY_GRID_H
enum {
#ifdef PR13_OVERLAY
    TILE_PHONE_APP, TILE_CONTACTS_APP, TILE_SEARCH_APP, TILE_BROWSER_APP,
    TILE_MESSAGING_APP, TILE_MAIL_APP, TILE_CALENDAR_APP, TILE_CLOCK_APP,
    TILE_CAMERA_APP, TILE_GALLERY_APP, TILE_MUSIC_APP, TILE_VIDEO_APP,
    TILE_MAPS_APP, TILE_DRIVE_APP, TILE_MORPHEUS, TILE_OVI_STORE,
    TILE_ACCOUNTS_APP, TILE_FACEBOOK, TILE_TWITTER, TILE_DCP_APP,
    TILE_CALC, TILE_OFFICE_APP, TILE_FEEDS_APP, TILE_NOTES,
    TILE_WEATHER, TILE_GUIDE_APP, TILE_HOTSPOT, TILE_AP_NEWS,
    TILE_YOUTUBE, TILE_SKYPE, TILE_TRACK_PROTECT, TILE_ANGRY_BIRDS_APP,
    TILE_POWER_APP,
    HOME_SCROLL = 508
#else
    TILE_PHONE_APP, TILE_CONTACTS_APP, TILE_SEARCH_APP, TILE_BROWSER_APP,
    TILE_MESSAGING_APP, TILE_MAIL_APP, TILE_CALENDAR_APP, TILE_CLOCK_APP,
    TILE_CAMERA_APP, TILE_GALLERY_APP, TILE_MUSIC_APP, TILE_VIDEO_APP,
    TILE_MAPS_APP, TILE_DRIVE_APP, TILE_ACCOUNTS_APP, TILE_DCP_APP,
    TILE_CALC, TILE_OFFICE_APP, TILE_FEEDS_APP, TILE_NOTES,
    TILE_GUIDE_APP, TILE_ANGRY_BIRDS_APP, TILE_TERMINAL_APP,
    HOME_SCROLL = 0
#endif
};
#define TILE_X(role) (69 + 114 * (TILE_##role % 4))
#define TILE_Y(role) (100 + 148 * (TILE_##role / 4))
#define HOME_ROW_PITCH 148
#define SCROLLED_Y(role) (TILE_Y(role) - HOME_SCROLL)
#ifdef PR13_OVERLAY
/* Tap inside the visible artwork of row six, above the bottom edge. */
#define TAP_Y(role) (TILE_Y(role) == 840 ? 816 : TILE_Y(role))
#define SHOW_LOWER_ROWS(at) SWIPE(at, 240, 720, 0, -600),
#define SHOW_UPPER_ROWS(at) SWIPE(at, 240, 120, 0, 600),
#else
#define TAP_Y(role) TILE_Y(role)
#define SHOW_LOWER_ROWS(at)
#define SHOW_UPPER_ROWS(at)
#endif
#define OPEN_TILE(at, role) OPEN(at, role, TILE_X(role), TAP_Y(role))
#define BUTTON_X(role) (TILE_X(role) + (-56))
#define BUTTON_Y(role) (SCROLLED_Y(role) + (-44))
#define BUTTON_W 112
#define BUTTON_H 118
#define BUTTON_CAPTION_Y 92
#define HOME_PAN_X 390
#define HOME_PAN_Y 780
#endif
