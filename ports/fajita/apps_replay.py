"""Verify the isolated PR1.3 organiser, keyboard, Events and Music replay."""
import re
from itertools import pairwise

import desktop_replay as shell
import retail_ui as ui
from image import require, sha

SHOTS = ('home lock unlocked early zero five calc_home clock quick notes note text stored notes_home '
         'notes_again layout_en layout_zh candidates committed saved_zh calendar again '
         'fast_resume fast_home switcher events from_event event_return controls controls_return final_home '
         'muted music songs playing advanced paused menu_paused menu_playing locked_again').split()
ROLES = dict.fromkeys(SHOTS, 'home')
ROLES.update(dict.fromkeys(('zero', 'five', 'again', 'fast_resume'), 'calc'))
ROLES.update(dict.fromkeys(('notes', 'note', 'text', 'stored', 'notes_again', 'layout_en', 'layout_zh',
                            'candidates', 'committed', 'saved_zh'), 'notes'))
ROLES.update(clock='clock', quick='clock', calendar='organiser', from_event='gallery', controls='fajita-settings')
ROLES.update(dict.fromkeys(('music', 'songs', 'playing', 'advanced', 'paused'), 'music-suite'))
CLIENTS = ui.SYSTEM_CLIENTS | {
    'Calculator': ('usr/bin/calc', 'libmeegotouchcore'),
    'DailyNotes': ('usr/bin/notes', 'libminputcontext'),
    'Clock': ('usr/bin/clock', 'libclockwidgets'),
    'Calendar': ('usr/bin/organiser', 'liborganiser'),
    'Keyboard': ('usr/bin/meego-im-uiserver', 'libmeego-keyboard'),
    'Music': ('usr/bin/music-suite', 'libqmafw'),
    'Player': ('usr/bin/qmafw-dbus-wrapper', 'libqmafw-gst-renderer-plugin.so'),
}

# Exact invariant areas in the PR1.3 Chinese rendering. The remaining
# areas include a clock face, dates, saved times and a blinking caret.
ENGLISH_KEYS = ((0, 548, 480, 854), '1384782b50bf9908af7d3d6df042dca4e380d18f618ae1fa514595206c2199d7')
REGIONS = {
    'zero': ((0, 0, 480, 854), 'bfaac64f54e8cc20f8f8ace8a8eef6ce923268e0fb690b2314f389a50a79f6f1'),
    'five': ((0, 0, 480, 854), 'fcaf7c4b3bc22522a7acaf87a2624e3eb451aa3ebfcb3c2f526842771f11e889'),
    'clock': ((0, 0, 480, 65), '21b0e99fb7ba245d66631815f9862c436e1cbf55a1c9e16a6cffc0e896fcd40c'),
    'quick': ((0, 694, 480, 854), '52a24168e04b2ec054f69f85b983a9ba89755fa887a4f4bdfe5e2629c30d37e2'),
    'notes': ((0, 0, 480, 854), 'a1cecc399598f32e60baa86da830d982c238448c94e9d06fe2ed997a125c2ea7'),
    'note': ENGLISH_KEYS,
    'layout_en': ENGLISH_KEYS,
    'layout_zh': ((0, 548, 480, 854), 'fbea3386cc6fdc6fa7a2b905a6dd7bfe136061f1451894efefbd1d53c2899738'),
    'text': ((0, 134, 66, 180), '0238a8c985a043b2caf09737cbf4dd3bef1737df3d7aee0cf1cfcf566e833b54'),
    'stored': ((0, 0, 480, 144), '288137e9889c22b0df337cb2bbb9de34d940b676cd27ee3064a4b2eecbc15c44'),
    'calendar': ((0, 557, 480, 854), '22d262b8a1474ed543783d8446bbcbaed1c6bc06647fce5b15310520ce088164'),
    # The stock Music app chooses a different album art colour on each run.
    'music': ((0, 180, 480, 854), 'ca9225be6870ad3748ec2bede84f7099e021f54fc95f78a00387a122726c5af3'),
    'songs': ((0, 0, 480, 659), '191cce59e44182f1bed5059ffa0137fab628ac1937fe1a94d2d88be34df8e33d'),
    'menu_paused': ((0, 388, 480, 482), '6fe46d70a5f541f4549b433553516d23a9f056a85f86bbacdd9aed50adbebcc0'),
    'menu_playing': ((0, 388, 480, 482), 'd9a08de29bb6a3ebba20b666991378e06a13d90d80342dcd52e0d5964edc2388'),
}


def player_position(rgb, paused):
    control = ('07db62bbae03705913d2cfdf0f5e2b83d6c98a989fe1c9c8ce5cdacb6dcb4de4' if paused else
               '98d1bcf68f195931e0eedde84ffa534dc13fe7e041c3031f92bd679b85f8b686')
    require(sha(shell.crop(rgb, 0, 480, 480, 625)) == '4b2b09f0ff413ec8df2e5eda94d21d09c80b6baf9e1638138eaca622d81a4bad'
            and sha(shell.crop(rgb, 395, 740, 473, 779)) == '13118903b86092945f3cfdb20cd6e307ed9b94142cf75c2447dfe7ca9d478040'
            and sha(shell.crop(rgb, 198, 627, 282, 689)) == control, 'wrong track, duration or play button')
    return shell.crop(rgb, 26, 728, 453, 729).count(bytes.fromhex('ff4040'))


def check_playback(text, positions):
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=0'],
            'Music replay was not muted')
    muted = re.findall(r'^AUDIO muted=(.*)$', text, re.M)
    require(3 <= len(muted) <= 10 and all(re.fullmatch(r'[1-9]\d{4,5}', n) for n in muted),
            'missing decoded audio')
    counts = list(map(int, muted))
    require(all(48000 <= current-previous <= 96000 and current % 1024 == 0
                for previous, current in pairwise([0, *counts])), 'invalid muted PCM counters')
    require(6 < positions['playing'] < positions['advanced'] <= positions['paused'] < 418,
            'stalled playback position')
    return counts[-1]


def check_render(label, rgb):
    from verify import GLYPHS

    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        box, expected = REGIONS[label]
        require(sha(shell.crop(rgb, *box)) == expected, 'wrong application content '+label)
    if label in GLYPHS:
        x, y, w, h, expected = GLYPHS[label]
        require(sha(shell.crop(rgb, x, y, x+w, y+h)) == expected, 'wrong Pinyin content '+label)
    elif label in ('home', 'lock', 'locked_again', 'events', 'controls'):
        shell.check_render(label, rgb)
    elif label == 'from_event':
        shell.check_region('grid', rgb)
    elif label in ('muted', 'menu_paused', 'menu_playing'):
        shell.check_menu('muted', rgb)
        if label == 'muted':
            require(max(shell.crop(rgb, 0, 388, 480, 482)) < 32, 'player shown before playback')
    elif label in ('playing', 'advanced', 'paused'):
        return player_position(rgb, label == 'paused')
    elif label in ('clock', 'quick'):
        end = 854 if label == 'clock' else 694
        require(sha(rgb[(end-346)*1440:end*1440]) == 'abf0479130e5293e6e055e2ebc51a0838981e25fd48c4ced0999c0e49641673b',
                'missing alarm section')
    elif label == 'calendar':
        require(sha(rgb[59*1440:98*1440]) == 'cbc5b3733ff329854f7fcf6cc60480d463c504c0e984b18a3ae7f6c650531d17',
                'missing month view')
    elif label == 'switcher':
        cards = [(30, 90), (268, 90), (30, 495), (268, 495)]
        light = [ui.bright_pixels(rgb, x, y, 180, 250) > 25000 for x, y in cards]
        require(light == [False, True, True, True] and
                sha(shell.crop(rgb, 35, 77, 179, 152)) == '01fe8519704faf7bf79a5f43f2e9d7b4743b5f1da1621a457a999a0767c95806',
                'missing app cards or lost calculator result')


def check_session(session, text):
    locks = shell.check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=9, cancelled=0)
    launcher = ('home', 'unlocked', 'early', 'calc_home', 'notes_home', 'fast_home', 'final_home')
    windows, bodies, positions = {}, {}, {}
    for label, window, _, rgb in ui.verified_frames(session, images):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        position = check_render(label, rgb)
        if position is not None:
            positions[label] = position
        bodies[label] = ui.body_digest(label, rgb, text, launcher)
    require(len(set(windows.values())) == 8 and all(bodies[k] == bodies['home'] for k in launcher),
        'failed to return to Home')
    require(bodies['five'] == bodies['again'] == bodies['fast_resume'] and
            bodies['stored'] == bodies['notes_again'], 'lost result or note')
    require(bodies['events'] == bodies['event_return'] == bodies['controls_return'],
            'failed to resume Events')
    decoded = check_playback(text, positions)
    return dict(**locks, clients=clients, frames=len(images), calculator=5, notes=2, pinyin=True,
                muted_pcm_frames=decoded, songs=5, paused=True, menu_resumed=True,
                calendar=True, quick_launch='notes', switcher_cards=4, events=['gallery', 'fajita-settings'])
