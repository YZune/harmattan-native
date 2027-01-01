"""Offline evidence from the isolated RAM menu exercise."""
import re
import desktop_replay as shell
import device_mode
import sysuid
import terminal_app
import launcher_grid
import retail_ui as ui
from image import require, sha

SHOTS = ('home lock unlocked power_scrolled power off cancelled off_done restart restart_done fastboot fastboot_done '
         'waiting expired power_home raised final_home locked_again locked_pressed locked_held standby '
         'after_key back_home holding shutdown logo blank end').split()
SHUTDOWN = ('shutdown', 'logo', 'blank', 'end')
LOCKED = ('lock', 'locked_again', 'locked_pressed', 'locked_held', 'standby', 'after_key')
HOME = ('home', 'unlocked', 'power_home', 'final_home', 'back_home', 'holding') + LOCKED + SHUTDOWN
SCROLLED = 'power_scrolled'
ROLES = {label: ('home' if label in HOME or label == SCROLLED else 'fajita-power') for label in SHOTS}


POWER_TILE = '05ad857938670759e24ab783be016b088afb45f39295af4db5bff523fb71d053'
POWER_TOP = '9f5b86a0f820173e4ef16e3afede0c1a4e6c7570463c7e5c805f4d4cbabc5ff0'
POWER_CELL = launcher_grid.cell_box('POWER_APP')
POWER_TOP_ROWS = min(POWER_CELL[3], 854 - POWER_CELL[1])
SCROLL_OFFSET = 64
SCROLLED_STRIP = '513502973629220b9118028f9b0e4c6693b672908b40bef897906e2f56950085'
LEGACY_SCROLLED_STRIP = 'ed1d2b2b471c78eca671d0baff5c0f4dc0f2abe44d5ff2222ec6412b7d3c3d13'
# Fixed status-bar shade blending content rows 36..45 after a launcher scroll.
TOP_SHADE = ui.TOP_SHADE


def power_cell(game, terminal):
    # Power always followed the last application, including in old captures.
    if terminal:
        return POWER_CELL
    return launcher_grid.cell_box('TERMINAL_APP' if game else 'ANGRY_BIRDS_APP')


def mask_power(rgb, top, rows, cell):
    x, _, width, _ = cell
    masked = bytearray(rgb)
    for row in range(top, top + rows):
        offset = (480*row+x)*3
        masked[offset:offset+width*3] = bytes(width*3)
    return masked


def check_launcher(rgb, text, *, first, game=True, terminal=False):
    # The visible top of the resident Power cell is part of the overflowed
    # sixth row. Check its icon pixels independently, then mask only that
    # cell and match the rest of the original desktop.
    ui.check_calendar(rgb, text, first=first)
    cell = power_cell(game, terminal)
    x, y, width, _ = cell
    require(sha(shell.crop(rgb, x, y, x+width, y+POWER_TOP_ROWS)) == POWER_TOP,
            'missing resident Power icon or changed label')
    home = mask_power(rgb, y, POWER_TOP_ROWS, cell)
    shell.check_render('home', home, game=game, terminal=terminal)


def clean_scroll(rgb):
    blank = bytearray(rgb)
    for row in range(36, 854):
        start = (row*480+470)*3
        blank[start:start+30] = bytes(30)
    return bytes(blank)


def blank_calendar(rgb, offset):
    blank = bytearray(rgb)
    for row in range(208-offset, 288-offset):
        start = (row*480+257)*3
        blank[start:start+240] = bytes(240)
    return bytes(blank)


def check_scrolled(rgb, text, home, *, game=True, terminal=False):
    # The launcher is scrolled to its bottom clamp so the full resident Power
    # cell is visible. Check the cell independently and verify the rest is the
    # original Home grid shifted by the pinned offset.
    cell = power_cell(game, terminal)
    x, y, width, height = cell
    top = y - SCROLL_OFFSET
    visible = 854 - top
    require(36 <= top < y and visible == min(height, 854 - top), 'unexpected launcher scroll offset')
    require(sha(shell.crop(rgb, x, top, x+width, top+POWER_TOP_ROWS)) == POWER_TOP,
            'missing resident Power icon or changed label')
    require(sha(shell.crop(rgb, x, top, x+width, 854)) == POWER_TILE,
            'missing resident Power icon or changed label')
    if terminal:
        rgb = terminal_app.check_tile(rgb, scroll=SCROLL_OFFSET)
        home = terminal_app.check_tile(home)
    actual = blank_calendar(clean_scroll(mask_power(rgb, top, visible, cell)), SCROLL_OFFSET)
    reference = blank_calendar(clean_scroll(
        mask_power(home, y, min(height, 854 - y), cell)), 0)
    ui.check_scroll_overlap(actual, reference, SCROLL_OFFSET)
    # The revealed strip below the old viewport must be the pinned original
    # content outside the Power tile.
    require(sha(actual[(854-SCROLL_OFFSET)*1440:]) == (SCROLLED_STRIP if game else LEGACY_SCROLLED_STRIP),
            'wrong newly exposed launcher strip')


# Previously verified nine-row retail Home at the bottom clamp, without
# the Power cell. The visible cell itself must match the resident replay.
RETAIL_STRIP = 'ab646f9e50c23b04426700b614c6ef971974ce61991ca8853e0dbec6f714339c'


def check_retail_scroll(rgb, home):
    scroll = launcher_grid.BOTTOM_SCROLL
    x, y, width, _ = POWER_CELL
    top = y - SCROLL_OFFSET
    require(sha(shell.crop(rgb, x, top, x+width, 854)) == POWER_TILE,
            'wrong resident Power cell at retail bottom clamp')
    actual = ui.home_clean(mask_power(rgb, top, 854-top, POWER_CELL), scroll=scroll)
    ui.check_scroll_overlap(actual, ui.home_clean(home), scroll)
    require(sha(actual[(854-scroll)*1440:]) == RETAIL_STRIP, 'wrong retail launcher rows')


def check_power_timing(text):
    elapsed = device_mode.check_keys(text, ('short',)*4 + ('locked', 'short', 'shutdown'))
    # Serial delivery of a completed PNG can trail DSME's announcement.
    # Compare readback intervals with the edges on the same device clock.
    edges = list(map(int, re.findall(r'^POWER_EDGE down=[01] ms=(\d+)$', text, re.M)))
    samples = re.findall(r'^WM power_frame=(.*)$', text, re.M)
    require(len(samples) == len(SHOTS), 'missing or extra power sample')
    frames, last = {}, 0
    for label, row in zip(SHOTS, samples, strict=True):
        sample = re.fullmatch(label+r' start=(\d+) end=(\d+)', row)
        require(sample and last < int(sample[1]) <= int(sample[2]), 'wrong power readback '+label)
        frames[label] = (int(sample[1]), int(sample[2]))
        last = int(sample[2])
    down, up, wake, awake, start, release = edges[-6:]
    require(frames['locked_again'][1] < down < frames['locked_pressed'][0] and
            frames['locked_pressed'][1] < down+1500 < frames['locked_held'][0] and
            frames['locked_held'][1] < up < frames['standby'][0] and
            frames['standby'][1] < wake < awake < frames['after_key'][0],
            'wrong order of locked hold and wake')
    require(frames['back_home'][1] < start < frames['holding'][0] and
            frames['holding'][1] < start+elapsed < frames['shutdown'][0] and
            frames['shutdown'][1] < release < frames['logo'][0],
            'wrong order of original shutdown and key hold')
    return elapsed


def check_session(session, text, *, game=True, terminal=False, bilinear=False, overlay=False):
    locks = shell.check_desktop(text, power=True)
    elapsed = check_power_timing(text)
    clients = ui.client_owners(text, ui.SYSTEM_CLIENTS | {'PowerMenu': ('usr/bin/fajita-power', 'libQtGui.so')})
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=LOCKED, swipes=2, cancelled=0)
    require(len({lock for label, _, lock, _ in images if label in LOCKED[1:]}) == 1,
            'locked hold replaced the original sysuid window')
    require(re.findall(r'^POWER_MENU (.*)$', text, re.M) ==
            ['preview=1', 'preview=2', 'preview=3'], 'missing, extra or real power action')
    if overlay:
        require(re.findall(r'^WM tile=(.*)$', text, re.M) == ['fajita-power y=776'] * 2,
                'missing retail Power launch targets')
    windows, bodies, homes = {}, {}, {}
    for label, window, lock, rgb in ui.verified_frames(session, images, bilinear=bilinear):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'window changed '+label)
        if label in SHUTDOWN:
            require(sha(rgb) == sysuid.SHUTDOWN_FRAME if label in ('shutdown', 'logo') else not any(rgb),
                    'incorrect original shutdown frame '+label)
        elif label == 'standby':
            ui.check_render(label, rgb)
        elif label in LOCKED:
            shell.check_render('lock', rgb, overlay=overlay)
        elif overlay and label in (SCROLLED, 'power_home'):
            check_retail_scroll(rgb, homes['home'])
        elif label == SCROLLED:
            check_scrolled(rgb, text, homes['home'], game=game, terminal=terminal)
        elif label in HOME and not int(lock, 16):
            if label == 'home':
                homes['home'] = rgb
            if overlay:
                ui.check_calendar(rgb, text, first=label == 'home')
                shell.check_render('home', rgb, overlay=True)
            else:
                check_launcher(rgb, text, first=label == 'home', game=game, terminal=terminal)
        elif label not in HOME:
            require(ui.bright_pixels(rgb, 20, 35, 330, 127) > 250, 'missing power title '+label)
            bodies[label] = sha(shell.crop(rgb, 0, 220, 480, 618))
    require(len(set(windows.values())) == 2 and
            bodies['power'] == bodies['cancelled'] == bodies['expired'] == bodies['raised']
            and bodies['waiting'] == bodies['off'] and len(set(bodies.values())) == 7,
            'wrong cancellation, expiry, confirmation, or return to menu')
    return dict(locks=locks, clients=clients, frames=len(images), previews=['off', 'restart', 'fastboot'],
                locked_hold=True, shutdown_ms=elapsed, original_logo=True)
