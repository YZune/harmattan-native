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
    'ANGRY_BIRDS_APP', 'TERMINAL_APP', 'POWER_APP',
)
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


def index(role):
    return TILES.index(role)


def tile(role):
    i = index(role)
    return X + STEP_X * (i % COLUMNS), Y + STEP_Y * (i // COLUMNS)


def button_box(role):
    x, y = tile(role)
    return x + BUTTON_X, y + BUTTON_Y, BUTTON_W, BUTTON_H


def caption_top(role):
    return button_box(role)[1] + BUTTON_CAPTION_Y


def cell_box(role):
    x, y = tile(role)
    return x + CELL_X, y + CELL_Y, CELL_W, CELL_H


def icon_box(role):
    # The stock 80 x 80 Blanco launcher artwork is centred on TILE_X/Y.
    x, y = tile(role)
    return x - 40, y - 40, 80, 80


SHORTCUT_ROLES = ('PHONE_APP', 'MESSAGING_APP', 'CAMERA_APP', 'BROWSER_APP')


def header():
    roles = [TILES[i:i+4] for i in range(0, len(TILES), 4)]
    lines = [
        '/* Generated from launcher_grid.py. Do not edit by hand. */',
        '/* Touch targets only. Home places the installed entries in PR1.3',
        ' * launcherbuttons.data order, then Terminal and optional Power.',
        ' * Task cards and the quick launch bar have their own coordinates. */',
        '#ifndef FAJITA_REPLAY_GRID_H',
        '#define FAJITA_REPLAY_GRID_H',
        'enum {',
    ]
    for i, group in enumerate(roles):
        body = ', '.join('TILE_'+r for r in group)
        if i < len(roles)-1:
            body += ','
        lines.append('    '+body)
    lines += [
        '};',
        f'#define TILE_X(role) ({X} + {STEP_X} * (TILE_##role % {COLUMNS}))',
        f'#define TILE_Y(role) ({Y} + {STEP_Y} * (TILE_##role / {COLUMNS}))',
        '#define OPEN_TILE(at, role) OPEN(at, role, TILE_X(role), TILE_Y(role))',
        f'#define BUTTON_X(role) (TILE_X(role) + ({BUTTON_X}))',
        f'#define BUTTON_Y(role) (TILE_Y(role) + ({BUTTON_Y}))',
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
