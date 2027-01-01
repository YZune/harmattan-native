"""Verify the isolated PR1.3 organiser, keyboard, Events and Music replay."""
import re
from itertools import pairwise

import desktop_replay as shell
import launcher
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


# The full retail fontconfig loads Nokia's light hinting rules. Use the
# same complete regions, selecting one set of exact pins per layout.
RETAIL_ENGLISH = '07e99bf767b2996315051c9ddd10452749de61e7f5ca8d8e714a2e9ff2ec60f2'
RETAIL_REGIONS = {
    'zero': 'ab9308324656c3b41f628538ffabd9ea62cf8fe003f1ac1c32263668e10b6cc2',
    'five': '96e5486403af3057dcf1febcb20e43689fff1798c87f3a3bf2f87d19bea40f0e',
    'clock': '419b0ed5128f1b179e9bf77b1e65f6a2e01cf538f5adc437b2aa7c7a013768e8',
    'note': RETAIL_ENGLISH,
    'layout_en': RETAIL_ENGLISH,
    # The entire Camera screen includes the overlapping retail error
    # banners, localized GPS prompt and both buttons. See mcompositor.md.
    'camera': 'fa4e095f54055f1daf10f6af8f27d1ff52d9cb18ba7fc9bbe786cd94ac0b1022',
    # Full Music Suite also shows the original Morpheus store row.
    'music': 'a1c7518b039a5aaab668d89bc325a86a344f41158c2b557dfde386b0a0171176',
    'songs': 'b242dbd4054dcb5001c1b32f581dc8a64b25677b2b4bc28203e7101c2ec51fc1',
    'layout_zh': 'd81421cff8e4037d07d9270bdd4edfb864d491b15296a9c4c338590c3ec34f73',
    'text': 'e4eb4a510559021df88300ae191613fbe22a995ec1919f8566b8bbd39e243e61',
    'stored': '3dc507c98e5f30c0a2d7afebb26b32ebffc8826e0f50921a4466ad025af95203',
}


# The same result glyph is visible in the Calculator preview.
RETAIL_SWITCHER = '0f786b91aa79e034ace19e63313d79cae077d8552e22d4a25e7aa79d2fcd8316'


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


RETAIL_PLAYER = {
    'playing_name': '082f92a6b6eae1d2e83d360237621643f3ee53a1f932d50d47e2475bfa6f9b95',
    'duration': '9206f607ca27b90f80266e9a038697dcb8179c9de7c554e4a859521686bce41a',
}


def player_position(rgb, paused, *, overlay=False):
    pins = RETAIL_PLAYER if overlay else COMPOSITED
    name, duration = pins['playing_name'], pins['duration']
    control = pixels.PLAYER[pixels.PLAY if paused else pixels.PAUSE]
    require(sha(shell.crop(rgb, 0, 480, 480, 625)) == name and
            sha(shell.crop(rgb, 395, 740, 473, 779)) == duration and
            sha(shell.crop(rgb, 198, 627, 282, 689)) == control, 'wrong track, duration or play button')
    return progress(rgb, overlay=overlay)


def media_key(playing, advanced):
    # PR1.3 VolumeBarStyle at step zero. The 24 px track has no elapsed
    # fill and no profile labels. Compare the redirected player against
    # the independently pinned track, duration and control after fade.
    require(sha(playing[:36*1440]) == pixels.MUTED and sha(advanced[:36*1440]) != pixels.MUTED,
            'wrong media volume overlay or timeout')
    for box in ((0, 480, 480, 625), (395, 740, 473, 779), (198, 627, 282, 689)):
        require(all(abs(a-b) <= 2 for a, b in zip(shell.crop(playing, *box),
                    shell.crop(advanced, *box), strict=True)), 'media key changed the player')


ONE_SECOND = '4970be3f1fd42e894edb0200f395559127eb41fce6d5e03bdfd0ac296362cd94'
TWO_SECONDS = '9d893376682391c14f5bc248a7ff2462b7406a2c2a31266f2fa793407e53f707'
THREE_SECONDS = '9b6ed814056a9c89c9c00509bd631be96fbf530d89eab65eb1e4bd2680f7c5c9'
FOUR_SECONDS = 'c1490d3f48cd37cb992fa8bce8f478c08e47d462501229ac97452d13657038b6'
SIX_SECONDS = '2a405fffb366a5aeaf8f2ea85dea46885f6a248c9d7b72474a83f34da5892b7d'

# The retail 22 px Light readouts change both the player window and the
# composited strip. Keep separate complete pins for verified times only.
RETAIL_ONE_SECOND = 'daea9b956403857d93280ac0fc03a1edec8ac5412d76683c737e0d53835640eb'
RETAIL_TWO_SECONDS = '4ed6cdbe0bd134ac55fd136ed4ac5e3765d3b44f8f214f9d3c37e49d887f521a'
RETAIL_SIX_SECONDS = '9603160b3fd06d4a61ecbc866edcd45ca431dd9e671cf4b3f60517b3233614ec'


def check_redirected_track(text, window, position=56, *, overlay=False):
    # The entire uncomposited strip and both source edges are sampled
    # independently of the active page while the volume overlay is up.
    expected = {33: '67e25d9b top=f78e2050 bottom=b4072e90',
                56: '862af57e top=3289aa23 bottom=6a70211b',
                79: '0f818455 top=3289aa23 bottom=c1b4cc40'}
    if overlay:
        expected = {33: 'c7ad04f8 top=f78e2050 bottom=b4072e90',
                    56: '379ed819 top=3289aa23 bottom=6a70211b'}
    require(position in expected and re.findall(r'^WM player=playing (.*)$', text, re.M) ==
            [f'id={window} strip={expected[position]}'],
            'wrong original player strip behind the media overlay')


def progress(rgb, *, redirected=False, overlay=False):
    # Skip the rounded corners of the original color12 texture. The white
    # handle covers the middle rows, leaving both opaque edges visible.
    top = shell.crop(rgb, 30, 724, 450, 725)
    bottom = shell.crop(rgb, 30, 731, 450, 732)
    n = top.count(pixels.TRACK_TOP)
    # The idle player at 0:00 still draws a valid four-pixel gradient.
    require(not overlay or n != 4, 'Music playback still at zero')
    # At 0:02 and 0:03 redirection rounds three and seven top pixels
    # down by one in R and B. Pin every pixel and require the matching
    # raw X window, including the same time labels.
    if redirected:
        strip = sha(shell.crop(rgb, 0, 694, 480, 784))
        if strip == (RETAIL_ONE_SECOND if overlay else ONE_SECOND):
            require(n == 27 and sha(top[:81]+bottom[:81]) == pixels.TRACK_EDGES[27],
                    'wrong one-second playback progress')
            return 33
        widths = {RETAIL_TWO_SECONDS: 50} if overlay else {TWO_SECONDS: 50, THREE_SECONDS: 73}
        width = widths.get(strip)
        require(width and n == {50: 47, 73: 66}[width] and
                sha(pixels.TRACK_TOP*width+bottom[:3*width]) == pixels.TRACK_EDGES[width],
                'wrong redirected playback progress')
        return width+6
    # At 0:04 and 0:06 the stretched top blends with the groove.
    # Require the full readout and both independently derived edges.
    if n == 2:
        strip = sha(shell.crop(rgb, 0, 694, 480, 784))
        widths = {RETAIL_SIX_SECONDS: 143} if overlay else {FOUR_SECONDS: 96, SIX_SECONDS: 143}
        n = widths.get(strip)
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


def check_pcm_counts(rows, *, monitor=False):
    limit = ui.CHECK_SECONDS if monitor else 10
    require(3 <= len(rows) <= limit and all(re.fullmatch(r'[1-9]\d{4,6}', n) for n in rows),
            'missing decoded audio')
    counts = list(map(int, rows))
    require(all(48000 <= current-previous <= 96000 and current % 1024 == 0
                for previous, current in pairwise([0, *counts])), 'invalid muted PCM counters')
    return counts[-1]


def renderer_pcm(text):
    """Bind accepted non-silent source frames to the muted server input and the 6T monitor."""
    pid = re.findall(r'^PROCESS Player /usr/bin/qmafw-dbus-wrapper pid=(\d+) ', text, re.M)
    stream = re.findall(r'^MUSIC stream=(\d+) client=\d+ sink=\d+ rate=(\d+) channels=([12]) '
                        r'mute=([01]) volume=(\d+)$', text, re.M)
    require(len(pid) == len(stream) == 1 and
            re.findall(r'^MUSIC playback_pid=(.*)$', text, re.M) == pid and
            re.findall(r'^\[.*?\] PR1.3 Music playback rc=.*$', text, re.M) == ['[OK] PR1.3 Music playback rc=0'] and
            (stream[0][3] == '1' or stream[0][4] == '0'), 'wrong or unmuted renderer stream')
    index, rate, channels = stream[0][:3]
    records = re.findall(rf'^MUSIC stream={index} rate={rate} channels={channels} frames=(.*)$', text, re.M)
    require(len(re.findall('^MUSIC ', text, re.M)) == len(records)+2 and
            8000 <= int(rate) <= 48000 and
            0 <= text.find('MAIN_VOLUME set=0\n') < text.find('MUSIC stream=') and
            not re.search(r'^AUDIO muted=', text, re.M), 'wrong Music stream or non-silent mix')
    silent = re.findall(r'^AUDIO silence=(.*)$', text, re.M)
    start = text.find(f'UI_TEST image={SHOTS.index("songs")} label=songs ')
    stop = text.find(f'UI_TEST image={SHOTS.index("repaused")} label=repaused ')
    require(0 <= text.find('MAIN_VOLUME set=0\n') < text.find('AUDIO silence=') and
            0 <= start < text.find('MUSIC stream=') < text.rfind('MUSIC stream=') < stop and
            text[start:stop].count('\nAUDIO silence=') >= 3, 'missing muted monitor samples')
    check_pcm_counts(silent, monitor=True)
    return check_pcm_counts(records)


def check_playback(text, positions, *, configured=False):
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=0'],
            'Music replay was not muted')
    require(6 < positions['playing'] < positions['advanced'] <= positions['paused'] <
            positions['resumed'] <= positions['repaused'] < 418,
            'stalled playback position')
    if configured:
        return renderer_pcm(text)
    return check_pcm_counts(re.findall(r'^AUDIO muted=(.*)$', text, re.M))


def check_render(label, rgb, *, game=True, terminal=False, configured=False, overlay=False):
    from verify import GLYPHS

    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        box, expected = REGIONS[label]
        if overlay:
            expected = RETAIL_REGIONS.get(label, expected)
        require(sha(shell.crop(rgb, *box)) == expected, 'wrong application content '+label)
    if label in GLYPHS:
        x, y, w, h, _ = GLYPHS[label]
        if label in ('committed', 'saved_zh'):
            y += 36
        expected = COMPOSITED[label]
        require(sha(shell.crop(rgb, x, y, x+w, y+h)) == expected, 'wrong Pinyin content '+label)
    elif label in ('home', 'lock', 'locked_again', 'events'):
        shell.check_render(label, rgb, game=game, terminal=terminal, overlay=overlay)
    elif label == 'muted':
        shell.check_menu('muted', rgb, game=game, terminal=terminal, configured=configured, overlay=overlay)
    elif label == 'playing':
        require(sha(rgb[:36*1440]) == pixels.MUTED, 'missing muted media volume bar')
        return progress(rgb, redirected=True, overlay=overlay)
    elif label in ('advanced', 'paused', 'resumed', 'repaused'):
        return player_position(rgb, label in ('paused', 'repaused'), overlay=overlay)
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
        expected = RETAIL_SWITCHER if overlay else COMPOSITED['app_switcher']
        require(light == [False, True, True, True] and sha(shell.crop(rgb, 35, 77, 179, 152)) == expected,
                'missing app cards or lost calculator result')


def check_camera_pipeline(text):
    """Check the complete retail plugin chain without the optional sensor."""
    ui.client_owners(text, {'Camera': CLIENTS['Camera']})
    pid = re.search(r'^OWNER Camera pid=(\d+) ', text, re.M)[1]
    modules = {'CameraBin': 'camerabin2', 'CameraSink': 'multifile', 'CameraAudio': 'nokiaaacenc',
               'CameraSource': 'camsrcbin', 'CameraDevice': 'subdevcam2'}
    ui.client_owners(text, {role: (launcher.DAEMON, '/usr/lib/gstreamer-0.10/libgst'+name+'.so')
                            for role, name in modules.items()})
    # The Apps script samples live processes between the first progress
    # readout and the first pause. All five modules share one booster.
    require(re.findall(r'^OWNER CameraBin pid=(\d+) ', text, re.M) == [pid] and
            re.findall(r'^CAMERA (.*)$', text, re.M) == [f'pid={pid} media_absent=1'] and
            0 <= text.find('UI_TEST image=35 label=advanced ') < text.find('BOOSTED Camera ') <
            text.find('PROCESS CameraBin ') < text.find('PROCESS CameraDevice ') <
            text.find('CAMERA pid=') < text.find('UI_TEST image=36 label=paused '),
            'wrong retail Camera owner, device or sample time')


def check_session(session, text, *, game=True, terminal=False, bilinear=False, configured=False,
                  transfer_ms=0, overlay=False):
    pixels.check_shadow_sources(text, (('note', 523), ('text', 523), ('layout_en', 523),
                                      ('layout_zh', 458), ('candidates', 458), ('committed', 458)))
    locks = shell.check_desktop(text)
    observers = {key: (CLIENTS['Player'][0], module) for key, module in
                 [('PlayerPulse', 'libgstpulse.so'), ('PlayerMeter', 'libfajita-media.so')]}
    clients = ui.client_owners(text, CLIENTS | observers if configured else CLIENTS)
    if overlay:
        check_camera_pipeline(text)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=10, cancelled=0)
    launcher = ('home', 'unlocked', 'early', 'calc_home', 'clock_home', 'notes_home', 'fast_home', 'final_home')
    windows, bodies, positions = {}, {}, {}
    strip = alarms = playing = home = None
    clocks = ui.clock_checks(text, images, 'final_home', configured_case='apps' if configured else None,
                             transfer_ms=transfer_ms)
    for label, window, _, rgb in ui.verified_frames(session, images, clocks=clocks, bilinear=bilinear,
                                                    overlay=overlay):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        if label in ('note', 'text', 'layout_en'):
            require(rgb[523*1440:536*1440] == pixels.keyboard_shadow((255, 255, 255)),
                    'wrong English keyboard shadow '+label)
        if label in ('note', 'text', 'layout_en', 'layout_zh', 'committed'):
            require(sha(rgb[536*1440:537*1440]) == pixels.NOTES_EDGE, 'wrong Notes keyboard edge '+label)
        position = check_render(label, rgb, game=game, terminal=terminal, configured=configured, overlay=overlay)
        if label == 'home':
            home = rgb
        elif label == 'playing':
            check_redirected_track(text, window, position, overlay=overlay)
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
    decoded = check_playback(text, positions, configured=configured)
    return dict(**locks, clients=clients, frames=len(images), calculator=5, notes=2, pinyin=True,
                muted_pcm_frames=decoded, media_key=True, songs=5, paused=True, resumed=True,
                calendar=True, quick_launch='grob', camera_error=True, switcher_cards=4, events=[])
