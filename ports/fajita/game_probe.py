"""Evidence for the original PR1.3 Free with Magic application on the offline 6T."""
import re

import angrybirds
import compositor
from desktop_replay import crop
from image import require, sha

ROLE = 'angrybirdsfreemagic'
CLIENTS = dict(GameGL=(angrybirds.BINARY, '/'+compositor.APP_ADAPTER),
               GameQt=(angrybirds.BINARY, 'libqmeegographicssystem.so'),
               GameConnectivity=(angrybirds.BINARY, 'libQtConnectivity.so.1'),
               GameAudio=(angrybirds.BINARY, 'libpulse.so.0'),
               GamePolicy=(angrybirds.BINARY, 'libresourceqt.so.1'))
PLAY = '748d0cc41bd86a9fed0c2221fdf91ecf7e89775905646e87a29459346a8cc3fa'
LEVELS = 'ea0ce34ad0669813c09e7d6acff46e574eda397d6b94209996e6ed202cbc4411'
TUTORIAL = 'c1b46eb93308357f7e00a93c4ac7741298c1a767c92a626c7eda93e1c7223385'

PAUSE = '0f06838a32d11b9d491eb5bbbcca20c5cada9dd54a96de79f7f48d5fb6e922ca'
ZERO = 'c321ccd171957b365e4d6822ad3c52dd1fbf72dd4c968ef5080bfa27c289e6bf'


def gameplay(key, rgb):
    # Readbacks are portrait. Match the fixed pause glyph and the opaque
    # white score pixels independently of the scrolling trees behind them.
    if sha(crop(rgb, 421, 22, 460, 55)) != PAUSE:
        return False

    def pixels(x, y, right, bottom):
        area = crop(rgb, x, y, right, bottom)
        return zip(area[::3], area[1::3], area[2::3])

    mask = bytes(r == g == b == 255 for r, g, b in pixels(438, 685, 478, 854))
    if key != 'landed' and sha(mask) != ZERO:
        return False

    # Physics, blinking and the fractional camera position vary between
    # frames. Check both wooden supports, their occupant and the score.
    if key in ('view', 'landed'):
        def wood(y, end):
            return sum(r >= 140 and 71 <= g < 190 and b < 85
                       for r, g, b in pixels(116, y, 249, end))
        left, right = wood(356, 385), wood(438, 465)
        green = sum(r > 80 and g > 181 and b < 75 for r, g, b in pixels(286, 387, 333, 438))
        if key == 'view':
            return min(left, right) > 2400 and green > 450
        return max(left, right) < 1600 and green == 0 and sum(mask) > 700

    def red(*box):
        return sum(r >= 165 and g < 60 and b < 70 for r, g, b in pixels(*box))

    # A pan alone must not count as a launch. Look for the two waiting
    # birds and the loaded sling, then the moving bird and its dotted trail.
    loaded = red(165, 225, 206, 282)
    if key == 'stage':
        return loaded >= 150 and red(35, 63, 110, 154) > 700
    trail = sum(r == g == b == 255 for r, g, b in pixels(160, 40, 227, 165))
    return key == 'flight' and loaded == 0 and red(208, 130, 315, 323) >= 300 and trail > 100


def check_frame(key, rgb, text):
    require(len(rgb) == 854*1440, 'wrong game frame size')
    if key in ('startup', 'menu'):
        # The forest scrolls behind the Start button.
        valid = sha(crop(rgb, 171, 258, 260, 596)) == PLAY
    elif key == 'levels':
        valid = sha(rgb) == LEVELS
    elif key == 'tutorial':
        valid = sha(rgb) == TUTORIAL
    else:
        valid = gameplay(key, rgb)
    require(valid, 'wrong Free with Magic frame '+key)


def check_worker(text, pid):
    rows = re.findall(r'^GAMEGL (.*)$', text, re.M)
    require(bool(rows) and rows[0] == 'APPGLES hub=1', 'missing application GPU worker')
    matches = [i for i, r in enumerate(rows[1:], 1)
               if re.fullmatch(rf'APPGLES worker=([1-9]\d*) app={pid}', r)]
    require(len(matches) == 1, 'missing application GPU worker')
    bind = re.fullmatch(rf'APPGLES worker=([1-9]\d*) app={pid}', rows[matches[0]])
    require(bind and bind[1] != pid and int(bind[1]) > 1, 'missing application GPU worker')
    worker = bind[1]
    gl = f'GLES worker={worker} '
    # OverlayFS may prestart another client (e.g. StandbyCall) before the game.
    # Require every other entry in the hub log to be a valid unrelated worker line.
    mine = []
    for row in rows[1:]:
        if re.fullmatch(rf'APPGLES (?:start )?worker={worker} app={pid}', row) or row.startswith(gl):
            mine.append(row)
        else:
            other = re.fullmatch(
                r'(?:APPGLES (?:start )?worker=([1-9]\d*) app=([1-9]\d*)'
                r'|GLES worker=([1-9]\d*) (?:texture_image=1|linear=1 bgra=1'
                r'|renderer=FD630 size=854x480 pixel=ok'
                r'|swaps=\d+ draws=\d+ uploads=\d+ programs=\d+ errors=0))', row)
            require(other and (other[1] or other[3]) != worker and other[2] != pid,
                    'unknown or failed game rendering event')
    require(len(mine) >= 10 and mine[:5] == [f'APPGLES worker={worker} app={pid}',
                         f'APPGLES start worker={worker} app={pid}', gl+'texture_image=1',
                         gl+'linear=1 bgra=1', gl+'renderer=FD630 size=854x480 pixel=ok'],
            'wrong Free with Magic graphics startup')
    # The app stays mapped on return to Home. Check all samples up to the
    # in-game snapshot, without requiring the hub to reap a live client.
    counters = (0, 0, 0, 0)
    for index, row in enumerate(mine[5:]):
        hit = re.fullmatch(gl+r'swaps=(\d+) draws=(\d+) uploads=(\d+) programs=(\d+) errors=0', row)
        require(hit, 'unknown or failed game rendering event')
        previous = counters
        counters = tuple(map(int, hit.groups()))
        expected = (1, 2, 3, 10)[index] if index < 4 else 100*(index-3)
        require(counters[0] == expected and counters[1] >= counters[0] and min(counters) > 0 and
                all(a <= b for a, b in zip(previous, counters)), 'missing or reversed game GL counters')
    swaps, draws, uploads, programs = counters
    require(draws > swaps and uploads >= 37 and programs >= 5, 'game assets were not rendered')
    return dict(swaps=swaps, draws=draws, uploads=uploads, programs=programs)


def check_flow(text, frames, labels):
    # client_owners() already verifies the executable, modules and credentials.
    processes = re.findall(r'^PROCESS GameGL \S+ pid=(\d+) ', text, re.M)
    require(len(processes) == 1, 'missing game PID')
    pid = processes[0]
    require(re.findall(r'^WM game=(.*)$', text, re.M) == [f'{key} pid={pid}' for key in labels] and
            re.findall(r'^\[(\w+)\] PR1\.3 game owner (.*)\n(.*)$', text, re.M) == [('OK', 'rc=0', pid)] and
            re.findall(r'^WM leave=(.*)$', text, re.M) == [f'{ROLE} id={frames["menu"]["window"]} mapped=1'],
            'game window, D-Bus owner or swipe return mismatch')
    audio = re.findall(r'^GAME (.*)$', text, re.M)
    require(re.findall(r'^\[(\w+)\] PR1\.3 game playback (.*)$', text, re.M) == [('OK', 'rc=0')] and
            len(audio) == 2 and re.fullmatch(r'stream=\d+ client=\d+ sink=0 rate=16000 channels=1 mute=0', audio[0])
            and audio[1] == 'playback_pid='+pid, 'missing original game playback stream')
    playing = text.partition('label=game_scrolled ')[2].partition('label=final_home ')[0]
    require(re.search(r'^AUDIO flow written=\d+ hw=\d+ app=\d+ state=3 peak=[1-9]\d*$', playing, re.M)
            and set(re.findall(r'^AUDIO gaps=(.*)$', playing, re.M)) == {'0 interrupted=0'},
            'missing or interrupted game speaker output')
    require(frames['startup']['body'] != frames['menu']['body'], 'frozen game menu')
    return check_worker(text, pid)
