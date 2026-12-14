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


# Fixed regions reviewed in the original N9 270-degree orientation.
# The same row in the clock is dimmed when the quick launch bar is up.
COMPOSITED = {
    'zero': '28f94ac7872a5cc27087314ac00430c0a8c1197d8b3ce1d838127e0594590c8d',
    'five': 'adf5c1219160a025944ff9a09def6084b50f3634284a4e9092cf7aeb8804ba45',
    'clock': 'f98608b431635e1197b55da2b7309e21ad64b5a4458b06c9f24e9d2965dc66db',
    'alarmsclock': 'cf3e825558c882c46f62c9bc8026b5bff9f28fb25efae3b29b233d161028a1e3',
    'alarmsquick': 'b28dcbef037ea9b6f66c03b0dedc7afc07a15f7f8f7c3e94e306d1245c7c7ac3',
    'quick': '4f7b93c47219c0d27f6c74752b21217475bf6a02bf41133a79603c94b71b654d',
    'notes': '83b15918702893c22dd37e2ea1dc22054007bc4e3313f4c8846e2ea5c67f3538',
    'note': '338ef77b8d731ed09834566c322a6daad830d8c83c9971834d5534f5efcad8fd',
    'layout_zh': '4a290b700124614d1fde56e97e87c215e2e4d804dde2963b746ab6541f260ac1',
    'text': 'aa5a2582c54d87eb41993fd7b158d969ef1e1f43c70c3809e48e2e3a13980864',
    'stored': 'b37854b91b262fb69d2b8a3ec0960482edc693e7a1c2a3082166d25286e0aec4',
    'candidates': 'f58b8ed3dacecf6401421dfc762f4f47df894f52fef74e98a8d849e42a1e8d4a',
    'committed': '94b5793abdc0736faa6c2590e2622f1bf8b62798d5608c40398cbbd98fc3f1dc',
    'saved_zh': '99a0498f505515375d9208d3bc41d4fb4568652b0dc4a82a1b56ffbfdec132b3',
    'calendar': 'cc8dc75ee4a04cc330eb71c10b76bf23b95914b2adf4c7aa8dcbb051a82ee00c',
    'month': '7b58c37f74f3233f1cc2c1a409b0bb2f443dfcfe79f049908957f9526d500251',
    'app_switcher': '1cae4a5f22bf80ec0a991b5dc29e4fff7c86d730e00fae0b24e60470751bb47a',
    'music': '42f1b5da68fb820bfeeda9c2549d6f7556b23548ed50827f77168cdd2215e57f',
    'songs': 'f8557094a5526f94ba81e8241930586b7f586fcd3f8677acce91bfd56fd29fc6',
    'menu_paused': 'a6b65836251bc0d4d1dc1cd35a547e259ae78fbf1133c5d4b81835f66375624a',
    'menu_playing': 'db733b969ae667d1d3c56d7cc335568e40ddf0d37f8e9639ce66e4d96363f1ec',
    'playing_name': 'ddfa81f2654f5cf9aa80c72dbdedc356e3e8c1bd7862e37811cb10fffa8019b8',
    'duration': 'e908036f312f0f639cd356f8eebdcc5140d487a69871c657324e0b27d1efdc37',
    'playing': '624ada9e5aa3e4a128b325e88a41b5d33320649f9d39dd215f69d5f05ca4ace4',
    'paused': '07db62bbae03705913d2cfdf0f5e2b83d6c98a989fe1c9c8ce5cdacb6dcb4de4',
}
COMPOSITED['layout_en'] = COMPOSITED['note']


def check_ime(label, rgb):
    # No part of the old input view may cover the editor or remain
    # behind a dismissed candidate list. Check every column, including
    # those outside the candidate glyphs.
    require(min(rgb[183*1440:467*1440]) == 255, 'stale keyboard pixels over Notes')
    strip = rgb[477*1440:533*1440]
    if label == 'candidates':
        # The last key popup can still cover candidates to the right of
        # the selected phrase. Include the complete width, even for 你好.
        require(sha(strip) == 'f551f31f08a6b8b062a29e64d368ef942bdc8ad54de91ee2fd66a7b0bfa34885',
                'stale key preview or incomplete Pinyin list')
    if label in ('layout_zh', 'committed'):
        require(20 < min(strip) < max(strip) < 48 and
                all(strip[y:y+1440] == strip[y:y+3]*480 for y in range(0, len(strip), 1440)),
                'stale Pinyin candidate or missing background')
        return strip


def check_quick(clock, raised):
    # The original gesture raises the app by 160 px and darkens it.
    # Check the full alarm list against the same app before the swipe.
    require(len(raised) == len(clock) == 346*1440 and
            all(abs(2*p - 5*q) <= 4 for p, q in zip(clock, raised, strict=True)),
            'lost, scaled or undimmed Clock behind quick launch')


def player_position(rgb, paused, *, composited=False):
    control = ('07db62bbae03705913d2cfdf0f5e2b83d6c98a989fe1c9c8ce5cdacb6dcb4de4' if paused else
               '98d1bcf68f195931e0eedde84ffa534dc13fe7e041c3031f92bd679b85f8b686')
    name = '4b2b09f0ff413ec8df2e5eda94d21d09c80b6baf9e1638138eaca622d81a4bad'
    duration = '13118903b86092945f3cfdb20cd6e307ed9b94142cf75c2447dfe7ca9d478040'
    if composited:
        name, duration = COMPOSITED['playing_name'], COMPOSITED['duration']
        control = COMPOSITED['paused' if paused else 'playing']
    require(sha(shell.crop(rgb, 0, 480, 480, 625)) == name and
            sha(shell.crop(rgb, 395, 740, 473, 779)) == duration and
            sha(shell.crop(rgb, 198, 627, 282, 689)) == control, 'wrong track, duration or play button')
    red = bytes.fromhex('ff4040')
    if composited:
        # The moving white handle occludes four or five red pixels in
        # the middle. Measure both unobstructed edges of the same bar.
        top = shell.crop(rgb, 27, 724, 453, 725)
        bottom = shell.crop(rgb, 27, 731, 453, 732)
        n = top.count(red)
        require(top.startswith(red*n) and bottom.startswith(red*n) and bottom.count(red) == n,
                'split playback progress')
        return n
    return shell.crop(rgb, 26, 728, 453, 729).count(red)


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


def check_render(label, rgb, *, composited=False):
    from verify import GLYPHS

    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        box, expected = REGIONS[label]
        if composited:
            expected = COMPOSITED[label]
        require(sha(shell.crop(rgb, *box)) == expected, 'wrong application content '+label)
    if label in GLYPHS:
        x, y, w, h, expected = GLYPHS[label]
        if composited:
            expected = COMPOSITED[label]
        require(sha(shell.crop(rgb, x, y, x+w, y+h)) == expected, 'wrong Pinyin content '+label)
    elif label in ('home', 'lock', 'locked_again', 'events', 'controls'):
        shell.check_render(label, rgb, composited=composited)
    elif label == 'from_event':
        shell.check_region('grid', rgb, composited=composited)
    elif label in ('muted', 'menu_paused', 'menu_playing'):
        shell.check_menu('muted', rgb, composited=composited)
        if label == 'muted':
            require(max(shell.crop(rgb, 0, 388, 480, 482)) < 32, 'player shown before playback')
    elif label in ('playing', 'advanced', 'paused'):
        return player_position(rgb, label == 'paused', composited=composited)
    elif label in ('clock', 'quick'):
        end = 854 if label == 'clock' else 694
        expected = (COMPOSITED['alarms'+label] if composited else
                    'abf0479130e5293e6e055e2ebc51a0838981e25fd48c4ced0999c0e49641673b')
        require(sha(rgb[(end-346)*1440:end*1440]) == expected,
                'missing alarm section')
    elif label == 'calendar':
        expected = (COMPOSITED['month'] if composited else
                    'cbc5b3733ff329854f7fcf6cc60480d463c504c0e984b18a3ae7f6c650531d17')
        require(sha(rgb[59*1440:98*1440]) == expected,
                'missing month view')
    elif label == 'switcher':
        cards = [(30, 90), (268, 90), (30, 495), (268, 495)]
        light = [ui.bright_pixels(rgb, x, y, 180, 250) > 25000 for x, y in cards]
        expected = (COMPOSITED['app_switcher'] if composited else
                    '01fe8519704faf7bf79a5f43f2e9d7b4743b5f1da1621a457a999a0767c95806')
        require(light == [False, True, True, True] and sha(shell.crop(rgb, 35, 77, 179, 152)) == expected,
                'missing app cards or lost calculator result')


def check_session(session, text):
    locks = shell.check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=9, cancelled=0)
    launcher = ('home', 'unlocked', 'early', 'calc_home', 'notes_home', 'fast_home', 'final_home')
    windows, bodies, positions = {}, {}, {}
    composited = 'WM observer=1' in text
    strip = alarms = None
    for label, window, _, rgb in ui.verified_frames(session, images):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        position = check_render(label, rgb, composited=composited)
        if composited:
            if label == 'clock':
                alarms = rgb[508*1440:]
            elif label == 'quick':
                check_quick(alarms, rgb[348*1440:694*1440])
            elif label == 'layout_zh':
                strip = check_ime(label, rgb)
            elif label == 'candidates':
                check_ime(label, rgb)
            elif label == 'committed':
                require(strip == check_ime(label, rgb), 'candidate list did not clear')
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
