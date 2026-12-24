"""Verify the isolated PR1.3 organiser, keyboard, Events and Music replay."""
import re
from itertools import pairwise

import desktop_replay as shell
import launcher_grid
import retail_pixels as pixels
import retail_ui as ui
from image import require, sha

SHOTS = ('home lock unlocked early zero five calc_home clock clock_home notes note text stored notes_home '
         'notes_again layout_en layout_zh candidates committed saved_zh calendar_intro calendar again '
         'fast_resume fast_home switcher events quick web camera final_home '
         'muted music songs playing advanced paused resumed repaused locked_again').split()
ROLES = dict.fromkeys(SHOTS, 'home')
ROLES.update(dict.fromkeys(('zero', 'five', 'again', 'fast_resume'), 'calc'))
ROLES.update(dict.fromkeys(('notes', 'note', 'text', 'stored', 'notes_again', 'layout_en', 'layout_zh',
                            'candidates', 'committed', 'saved_zh'), 'notes'))
ROLES.update(clock='clock', quick='clock', calendar_intro='organiser', calendar='organiser', web='grob', camera='camera-ui')
ROLES.update(dict.fromkeys(('music', 'songs', 'playing', 'advanced', 'paused', 'resumed', 'repaused'), 'music-suite'))
CLIENTS = ui.SYSTEM_CLIENTS | ui.KEYBOARD_CLIENTS | {
    'Calculator': ('usr/bin/calc', 'libmeegotouchcore'),
    'DailyNotes': ('usr/bin/notes', 'libminputcontext'),
    'Clock': ('usr/bin/clock', 'libclockwidgets'),
    'Calendar': ('usr/bin/organiser', 'liborganiser'),
    'Browser': ('usr/bin/grob', 'libQtWebKit2experimental.so'),
    'Camera': ('usr/bin/camera-ui', 'libqcamera.so'),
    'Music': ('usr/bin/music-suite', 'libqmafw'),
    'Player': ('usr/bin/qmafw-dbus-wrapper', 'libqmafw-gst-renderer-plugin.so'),
    'PlayerPolicy': ('usr/bin/qmafw-dbus-wrapper', 'libqmafw-maemo-renderer-policy-plugin.so'),
}

# Exact invariant areas in the PR1.3 Chinese rendering. The remaining
# areas include a clock face, dates, saved times and a blinking caret.
# EGL images retain premultiplied antialiased edges. The earlier Qt
# round trip differed by one level on each checked keyboard and up to
# four in the translucent candidate strip. Keep exact pins throughout.
ENGLISH_KEYS = ((0, 548, 480, 854), 'd349853263a5657325801d26e96fa20b5af4cb909d504fe8c9e91940e4f0e580')
REGIONS = {
    'zero': ((0, 0, 480, 854), '28f94ac7872a5cc27087314ac00430c0a8c1197d8b3ce1d838127e0594590c8d'),
    'five': ((0, 0, 480, 854), 'adf5c1219160a025944ff9a09def6084b50f3634284a4e9092cf7aeb8804ba45'),
    # PR1.3 Clock keeps its status bar. The same original title begins
    # at y=36 with the unmodified application arguments.
    'clock': ((0, 36, 480, 101), 'f98608b431635e1197b55da2b7309e21ad64b5a4458b06c9f24e9d2965dc66db'),
    'quick': ((0, 694, 480, 854), '3816666e0be0fe32c52a6af610c1400df40ced35c806f91f8c413d78954ed3a3'),
    # grob overlays its own history and PR1.3 bookmarks below the status bar.
    'web': ((0, 36, 480, 854), 'af636c55b37dae6f916ad80b4ae93e85170a02f7f9494fee8726c9caca97f6da'),
    # No camera device or location service. Stock camera-ui shows
    # its location consent dialog and the hardware failure banner.
    # The pinned page was recaptured after 9bde79a restored the original
    # locationfw catalog, which localized the consent dialog correctly.
    'camera': ((0, 0, 480, 854), '10f0a2189a8d7312e524cd31ab0f0156af0b5519726cab22740276504db22eee'),
    # The status bar leaves 818 rows. The original empty label stays
    # centred and the toolbar stays bottom-aligned.
    'notes': ((0, 36, 480, 854), 'f6630a36657a1a1318c340384f6ab2521585eca5fec0124994aab7837b0adf36'),
    'note': ENGLISH_KEYS,
    'layout_en': ENGLISH_KEYS,
    'layout_zh': ((0, 548, 480, 854), '876668f2022d7c5859e572366965e257544e5313151f1dfb461eadcdbc4d0655'),
    'text': ((0, 170, 66, 216), '71728b08d79751439a0f3c8f67f3a170d8fd96aa432a384438f9f9b9fac38e47'),
    'stored': ((0, 36, 480, 180), 'b37854b91b262fb69d2b8a3ec0960482edc693e7a1c2a3082166d25286e0aec4'),
    'calendar_intro': ((0, 36, 480, 854), 'ad6c89dc0bf45e2f4e174bc421345d2aab377112b2f5b0cd1135b790a565bf09'),
    'calendar': ((0, 557, 480, 854), '42ba528dab58ea2e4a7601a511c183704d731c759a8308250b243c03602edd5f'),
    # The stock Music app chooses a different album art colour on each run.
    'music': ((0, 180, 480, 854), '42f1b5da68fb820bfeeda9c2549d6f7556b23548ed50827f77168cdd2215e57f'),
    'songs': ((0, 0, 480, 659), 'f8557094a5526f94ba81e8241930586b7f586fcd3f8677acce91bfd56fd29fc6'),
}


# Fixed regions reviewed in the original N9 270-degree orientation.
# The same row in the clock is dimmed when the quick launch bar is up.
COMPOSITED = {
    # Preserve the full 346-row check. Use rows [472,806) of the
    # original view followed by its bottom corners [842,854).
    'alarmsclock': '46788d7c9179da6b91e76f55e75d29bae2ff20619a7824e8d25c6910fa725cb7',
    'alarmsquick': '140c7d9519e0cdcdfffb554b34e4dda71a83a4b09797706f1ef637981d9b3dd1',
    'candidates': '064cf2e8944ec143ab35893928a4394304a40180482b7504df88d2588836e73c',
    'committed': '080b6a93cf2c94451a3a93bf194b3cfc70dc0f5616d410e92741c329a619f65e',
    'saved_zh': '99a0498f505515375d9208d3bc41d4fb4568652b0dc4a82a1b56ffbfdec132b3',
    'month': '7b58c37f74f3233f1cc2c1a409b0bb2f443dfcfe79f049908957f9526d500251',
    'app_switcher': '1cae4a5f22bf80ec0a991b5dc29e4fff7c86d730e00fae0b24e60470751bb47a',
    'playing_name': 'ddfa81f2654f5cf9aa80c72dbdedc356e3e8c1bd7862e37811cb10fffa8019b8',
    'duration': 'e908036f312f0f639cd356f8eebdcc5140d487a69871c657324e0b27d1efdc37',
}


def check_ime(label, rgb):
    # No part of the old input view may cover the editor or remain
    # behind a dismissed candidate list. Check every column, including
    # those outside the candidate glyphs.
    # Only the first 121 columns can contain the placeholder, typed text
    # or caret through row 205. Check the entire width below that line.
    require(min(rgb[206*1440:458*1440]) == min(shell.crop(rgb, 121, 183, 480, 206)) == 255,
            'stale keyboard pixels over Notes')
    require(rgb[458*1440:471*1440] == pixels.pinyin_shadow(), 'stale or clipped Pinyin shadow')
    # WordRibbonStyle.Portrait spans all 65 rows, including its padding.
    strip = rgb[471*1440:536*1440]
    if label == 'candidates':
        # The last key popup can still cover candidates to the right of
        # the selected phrase. Include the complete width, even for 你好.
        require(sha(strip) == 'd9aecc464082ed695dafb82aeaa11a51df8e082f6ba24b44e0d4f08291e6b168',
                'stale key preview or incomplete Pinyin list')
    if label in ('layout_zh', 'committed'):
        require(sha(strip) == '7cccc561960455f69af027c56a51c9289610a9e92753dcd41bce6f174d246841',
                'stale Pinyin candidate or missing background')
        return strip


def check_shortcuts(home, bar):
    # Qt and the composited bar round premultiplied edges differently.
    # Keep the exact full bar pin as well as comparing all four icons.
    for index, role in enumerate(launcher_grid.SHORTCUT_ROLES):
        x, y, width, height = launcher_grid.icon_box(role)
        left = 20+120*index
        tile = shell.crop(home, x, y, x+width, y+height)
        icon = shell.crop(bar, left, 734, left+width, 734+height)
        require(len(icon) == len(tile) == width*height*3 and
                all(abs(a-b) <= 1 for a, b in zip(tile, icon, strict=True)), 'wrong shortcut icon or order')


def check_quick(clock, raised):
    # The original gesture raises the app by 160 px and darkens it.
    # Check the full alarm list against the same app before the swipe.
    require(len(raised) == len(clock) == 346*1440 and
            all(abs(2*p - 5*q) <= 4 for p, q in zip(clock, raised, strict=True)),
            'lost, scaled or undimmed Clock behind quick launch')


def player_position(rgb, paused):
    name, duration = COMPOSITED['playing_name'], COMPOSITED['duration']
    control = pixels.PLAYER[pixels.PLAY if paused else pixels.PAUSE]
    require(sha(shell.crop(rgb, 0, 480, 480, 625)) == name and
            sha(shell.crop(rgb, 395, 740, 473, 779)) == duration and
            sha(shell.crop(rgb, 198, 627, 282, 689)) == control, 'wrong track, duration or play button')
    return progress(rgb)


def media_key(playing, advanced):
    # PR1.3 VolumeBarStyle at step zero. The 24 px track has no elapsed
    # fill and no profile labels. Compare the redirected player against
    # the independently pinned track, duration and control after fade.
    require(sha(playing[:36*1440]) == pixels.MUTED and sha(advanced[:36*1440]) != pixels.MUTED,
            'wrong media volume overlay or timeout')
    for box in ((0, 480, 480, 625), (395, 740, 473, 779), (198, 627, 282, 689)):
        require(all(abs(a-b) <= 2 for a, b in zip(shell.crop(playing, *box),
                    shell.crop(advanced, *box), strict=True)), 'media key changed the player')


TWO_SECONDS = '9d893376682391c14f5bc248a7ff2462b7406a2c2a31266f2fa793407e53f707'
FOUR_SECONDS = 'c1490d3f48cd37cb992fa8bce8f478c08e47d462501229ac97452d13657038b6'
SIX_SECONDS = '2a405fffb366a5aeaf8f2ea85dea46885f6a248c9d7b72474a83f34da5892b7d'


def check_redirected_track(text, window):
    # The entire uncomposited strip and both source edges are sampled
    # independently of the active page while the volume overlay is up.
    require(re.findall(r'^WM player=playing (.*)$', text, re.M) ==
            [f'id={window} strip=862af57e top=3289aa23 bottom=6a70211b'],
            'wrong original player strip behind the media overlay')


def progress(rgb, *, redirected=False):
    # Skip the rounded corners of the original color12 texture. The white
    # handle covers the middle rows, leaving both opaque edges visible.
    top = shell.crop(rgb, 30, 724, 450, 725)
    bottom = shell.crop(rgb, 30, 731, 450, 732)
    n = top.count(pixels.TRACK_TOP)
    # At 0:02 redirection rounds three top pixels down by one in R
    # and B. Pin the entire composited strip and require the original
    # X window too. No tolerance on any pixel, including the time labels.
    if redirected and n == 47 and sha(shell.crop(rgb, 0, 694, 480, 784)) == TWO_SECONDS:
        require(sha(pixels.TRACK_TOP*50+bottom[:150]) == pixels.TRACK_EDGES[50],
                'wrong two-second playback progress')
        return 56
    # At 0:04 and 0:06 the stretched top blends with the groove.
    # Require the full readout and both independently derived edges.
    if n == 2:
        strip = sha(shell.crop(rgb, 0, 694, 480, 784))
        n = {FOUR_SECONDS: 96, SIX_SECONDS: 143}.get(strip)
        require(n and sha(top[:3*n]+bottom[:3*n]) == pixels.TRACK_EDGES[n], 'wrong playback progress strip')
        return n+6
    gradient = bottom[:3*n]
    require(n > 0 and top.startswith(pixels.TRACK_TOP*n) and
            gradient.startswith(pixels.TRACK_END) and gradient.endswith(pixels.TRACK_END) and
            gradient[3*(n//2):3*(n//2+1)] == pixels.TRACK_CENTRE and
            all(172 <= r <= 195 and 10 <= g <= 13 and 157 <= b <= 178
                for r, g, b in zip(gradient[::3], gradient[1::3], gradient[2::3], strict=True)),
            'wrong or split playback progress')
    if n in pixels.TRACK_EDGES:
        require(sha(top[:3*n]+gradient) == pixels.TRACK_EDGES[n], 'wrong Music playback progress gradient')
    return n+6


def check_playback(text, positions):
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=0'],
            'Music replay was not muted')
    muted = re.findall(r'^AUDIO muted=(.*)$', text, re.M)
    require(3 <= len(muted) <= 10 and all(re.fullmatch(r'[1-9]\d{4,5}', n) for n in muted),
            'missing decoded audio')
    counts = list(map(int, muted))
    require(all(48000 <= current-previous <= 96000 and current % 1024 == 0
                for previous, current in pairwise([0, *counts])), 'invalid muted PCM counters')
    require(6 < positions['playing'] < positions['advanced'] <= positions['paused'] <
            positions['resumed'] <= positions['repaused'] < 418,
            'stalled playback position')
    return counts[-1]


def check_render(label, rgb, *, game=True, terminal=False):
    from verify import GLYPHS

    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        box, expected = REGIONS[label]
        require(sha(shell.crop(rgb, *box)) == expected, 'wrong application content '+label)
    if label in GLYPHS:
        x, y, w, h, _ = GLYPHS[label]
        if label in ('committed', 'saved_zh'):
            y += 36
        expected = COMPOSITED[label]
        require(sha(shell.crop(rgb, x, y, x+w, y+h)) == expected, 'wrong Pinyin content '+label)
    elif label in ('home', 'lock', 'locked_again', 'events'):
        shell.check_render(label, rgb, game=game, terminal=terminal)
    elif label == 'muted':
        shell.check_menu('muted', rgb, game=game, terminal=terminal)
    elif label == 'playing':
        require(sha(rgb[:36*1440]) == pixels.MUTED, 'missing muted media volume bar')
        return progress(rgb, redirected=True)
    elif label in ('advanced', 'paused', 'resumed', 'repaused'):
        return player_position(rgb, label in ('paused', 'repaused'))
    elif label in ('clock', 'quick'):
        end = 854 if label == 'clock' else 694
        expected = COMPOSITED['alarms'+label]
        require(sha(rgb[(end-346)*1440:end*1440]) == expected,
                'missing alarm section')
    elif label == 'calendar':
        expected = COMPOSITED['month']
        require(sha(rgb[95*1440:134*1440]) == expected,
                'missing month view')
    elif label == 'switcher':
        cards = [(30, 90), (268, 90), (30, 495), (268, 495)]
        light = [ui.bright_pixels(rgb, x, y, 180, 250) > 25000 for x, y in cards]
        expected = COMPOSITED['app_switcher']
        require(light == [False, True, True, True] and sha(shell.crop(rgb, 35, 77, 179, 152)) == expected,
                'missing app cards or lost calculator result')


def check_session(session, text, *, game=True, terminal=False, bilinear=False):
    pixels.check_shadow_sources(text, (('note', 523), ('text', 523), ('layout_en', 523),
                                      ('layout_zh', 458), ('candidates', 458), ('committed', 458)))
    locks = shell.check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=10, cancelled=0)
    launcher = ('home', 'unlocked', 'early', 'calc_home', 'clock_home', 'notes_home', 'fast_home', 'final_home')
    windows, bodies, positions = {}, {}, {}
    strip = alarms = playing = home = None
    clocks = ui.clock_checks(text, images, 'final_home')
    for label, window, _, rgb in ui.verified_frames(session, images, clocks=clocks, bilinear=bilinear):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        if label in ('note', 'text', 'layout_en'):
            require(rgb[523*1440:536*1440] == pixels.keyboard_shadow((255, 255, 255)),
                    'wrong English keyboard shadow '+label)
        if label in ('note', 'text', 'layout_en', 'layout_zh', 'committed'):
            require(sha(rgb[536*1440:537*1440]) == pixels.NOTES_EDGE, 'wrong Notes keyboard edge '+label)
        position = check_render(label, rgb, game=game, terminal=terminal)
        if label == 'home':
            home = rgb
        elif label == 'playing':
            if position == 56:
                check_redirected_track(text, window)
            playing = rgb
        elif label == 'advanced':
            media_key(playing, rgb)
        elif label == 'clock':
            alarms = rgb[508*1440:]
        elif label == 'quick':
            check_shortcuts(home, rgb)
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
    decoded = check_playback(text, positions)
    return dict(**locks, clients=clients, frames=len(images), calculator=5, notes=2, pinyin=True,
                muted_pcm_frames=decoded, media_key=True, songs=5, paused=True, resumed=True,
                calendar=True, quick_launch='grob', camera_error=True, switcher_cards=4, events=[])
