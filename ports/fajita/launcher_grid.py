"""Single source for Home application tile geometry.

The C replay code includes the generated replay_grid.h; test_motion.py
requires that file to match header() byte for byte. Add applications in
PR1.3 launcherbuttons.data order and regenerate the header before use.
"""

COLUMNS = 4
X = 69
Y = 100
STEP_X = 114
STEP_Y = 148
TILES = (
    'PHONE_APP', 'CONTACTS_APP', 'SEARCH_APP', 'BROWSER_APP',
    'MESSAGING_APP', 'MAIL_APP', 'CALENDAR_APP', 'CLOCK_APP', 'CAMERA_APP',
    'GALLERY_APP', 'MUSIC_APP', 'VIDEO_APP', 'MAPS_APP', 'DRIVE_APP', 'ACCOUNTS_APP', 'DCP_APP', 'CALC',
    'OFFICE_APP', 'FEEDS_APP', 'NOTES', 'GUIDE_APP',
    'ANGRY_BIRDS_APP', 'TERMINAL_APP',
)
# Home consumes unique desktop files in launcherbuttons.data order. The
# /opt game data is optional, but their desktop entries are in /usr/share.
# Nothing here edits the launcher or determines which apps it displays.
RETAIL_TILES = (
    *TILES[:14], 'MORPHEUS', 'OVI_STORE',
    'ACCOUNTS_APP', 'FACEBOOK', 'TWITTER', 'DCP_APP',
    'CALC', 'OFFICE_APP', 'FEEDS_APP', 'NOTES',
    'WEATHER', 'GUIDE_APP', 'HOTSPOT', 'AP_NEWS',
    'YOUTUBE', 'SKYPE', 'TRACK_PROTECT', 'ANGRY_BIRDS_APP',
    'GOF2', 'NFS_SHIFT', 'REAL_GOLF',
)
RETAIL_POWER_TILES = (*RETAIL_TILES[:-3], 'POWER_APP')
# Six rows extend 64 px past the viewport. Each further row adds one
# pitch. Use a native scroll to expose Guide and the full Motion button.
BOTTOM_SCROLL = 64 + ((len(RETAIL_TILES)-1)//COLUMNS - 5)*STEP_Y
# Home can hide desktop files whose optional /opt executable is absent.
# The last three entries are exactly one row. Require the original icon
# at one unique clamped position before dispatching a touch.
SCROLLS = (BOTTOM_SCROLL, BOTTOM_SCROLL-STEP_Y)
PARTIAL_Y = Y + 5*STEP_Y
VISIBLE_TAP_Y = PARTIAL_Y - 24
BUTTON_X = -56
BUTTON_Y = -44
BUTTON_W = 112
BUTTON_H = 118
BUTTON_CAPTION_Y = 92
CELL_X = -57
CELL_Y = -64
CELL_W = 114
CELL_H = 144
# Horizontal Home pan starts between tile rows, clear of every button.
PAN_X = 390
PAN_Y = 780


def index(role, *, overlay=False):
    return (RETAIL_POWER_TILES if overlay else TILES).index(role)


def tile(role, *, overlay=False):
    i = index(role, overlay=overlay)
    return X + STEP_X * (i % COLUMNS), Y + STEP_Y * (i // COLUMNS)


def button_box(role, *, overlay=False, scroll=BOTTOM_SCROLL):
    """Motion observes the complete button on the active launcher page."""
    x, y = tile(role, overlay=overlay)
    if overlay:
        y -= scroll
    return x + BUTTON_X, y + BUTTON_Y, BUTTON_W, BUTTON_H


def caption_top(role, *, overlay=False):
    return button_box(role, overlay=overlay)[1] + BUTTON_CAPTION_Y


def cell_box(role, *, overlay=False):
    x, y = tile(role, overlay=overlay)
    return x + CELL_X, y + CELL_Y, CELL_W, CELL_H


def icon_box(role, *, overlay=False):
    # The stock 80 x 80 Blanco launcher artwork is centred on TILE_X/Y.
    x, y = tile(role, overlay=overlay)
    return x - 40, y - 40, 80, 80


SHORTCUT_ROLES = ('PHONE_APP', 'MESSAGING_APP', 'CAMERA_APP', 'BROWSER_APP')


def _enum(tiles):
    for i in range(0, len(tiles), COLUMNS):
        yield '    '+', '.join('TILE_'+r for r in tiles[i:i+COLUMNS])+','


def header():
    lines = [
        '/* Generated from launcher_grid.py. Do not edit by hand. */',
        '/* Touch targets only. Task cards and the quick launch bar have',
        ' * their own coordinates. Home reads the retail desktop files. */',
        '#ifndef FAJITA_REPLAY_GRID_H',
        '#define FAJITA_REPLAY_GRID_H',
        'enum {',
        '#ifdef PR13_OVERLAY',
        *_enum(RETAIL_POWER_TILES),
        f'    HOME_SCROLL = {BOTTOM_SCROLL}',
        '#else',
        *_enum(TILES),
        '    HOME_SCROLL = 0',
        '#endif',
        '};',
        f'#define TILE_X(role) ({X} + {STEP_X} * (TILE_##role % {COLUMNS}))',
        f'#define TILE_Y(role) ({Y} + {STEP_Y} * (TILE_##role / {COLUMNS}))',
        f'#define HOME_ROW_PITCH {STEP_Y}',
        '#define SCROLLED_Y(role) (TILE_Y(role) - HOME_SCROLL)',
        '#ifdef PR13_OVERLAY',
        '/* Tap inside the visible artwork of row six, above the bottom edge. */',
        f'#define TAP_Y(role) (TILE_Y(role) == {PARTIAL_Y} ? {VISIBLE_TAP_Y} : TILE_Y(role))',
        '#define SHOW_LOWER_ROWS(at) SWIPE(at, 240, 720, 0, -600),',
        '#define SHOW_UPPER_ROWS(at) SWIPE(at, 240, 120, 0, 600),',
        '#else',
        '#define TAP_Y(role) TILE_Y(role)',
        '#define SHOW_LOWER_ROWS(at)',
        '#define SHOW_UPPER_ROWS(at)',
        '#endif',
        '#define OPEN_TILE(at, role) OPEN(at, role, TILE_X(role), TAP_Y(role))',
        f'#define BUTTON_X(role) (TILE_X(role) + ({BUTTON_X}))',
        f'#define BUTTON_Y(role) (SCROLLED_Y(role) + ({BUTTON_Y}))',
        f'#define BUTTON_W {BUTTON_W}',
        f'#define BUTTON_H {BUTTON_H}',
        f'#define BUTTON_CAPTION_Y {BUTTON_CAPTION_Y}',
        f'#define HOME_PAN_X {PAN_X}',
        f'#define HOME_PAN_Y {PAN_Y}',
        '#endif',
    ]
    return '\n'.join(lines)+'\n'


if __name__ == '__main__':
    from pathlib import Path
    Path(__file__).with_name('replay_grid.h').write_text(header())
