"""Offline checks for the dedicated PR1.3 desktop replay, never a boot prerequisite."""
import re

import desktop
from image import require, sha
import launcher
import replay_trace
import terminal_app
import retail_pixels as pixels
import retail_ui as ui

SHOTS = ('home lock unlocked menu louder silent ring quiet key_down key_up closed '
         'book_intro contacts form name saved contact_home contact_resume contact_reopened faces grid picture next tools favorite gallery_home '
         'guide chapter article scrolled guide_home after_pan switcher switch_to_contacts after_switch '
         'events again phone messages locked_again').split()
ROLES = dict.fromkeys(SHOTS, 'home')
ROLES.update(dict.fromkeys(('book_intro', 'contacts', 'form', 'name', 'saved', 'contact_resume',
                            'contact_reopened', 'switch_to_contacts'), 'contacts'))
ROLES.update(dict.fromkeys(('faces', 'grid', 'picture', 'next', 'tools', 'favorite'), 'gallery'))
ROLES.update(dict.fromkeys(('guide', 'chapter', 'article', 'scrolled'), 'userguide'))
ROLES.update(phone='call-history', messages='messaging-ui')
HISTORY_CLIENTS = {
    'Phone': ('usr/bin/call-history', 'libdialerui0.so'),
    'CallHistory': ('usr/bin/call-history', 'libcommhistory.so.0'),
    'Messages': ('usr/bin/messaging-ui', 'libmessagingwidgets0.so'),
    'MessageHistory': ('usr/bin/messaging-ui', 'libcommhistory.so.0'),
}
CLIENTS = ui.SYSTEM_CLIENTS | ui.KEYBOARD_CLIENTS | ui.sysuid.MENU_CLIENTS | {
    'Store': (desktop.STORE, 'libtracker-data.so'),
    'BookInput': (desktop.CONTACTS, 'libminputcontext.so'),
    'AddressBook': (desktop.CONTACTS, 'libqtcontacts_tracker.so'),
    'Gallery': (desktop.GALLERY, 'libgallerycore.so'),
    'Guide': (desktop.GUIDE, 'libQtWebKit.so'),
    **HISTORY_CLIENTS,
}

# Stable PR1.3 regions in logical coordinates. Keep time, blinking caret,
# status indicators and scroll position outside the exact comparisons.
LEGACY_HOME = '94c55c2c138bab58eb7c7e10c7d84eb2d6a578235dfe9590762569cffd4490f1'
REGIONS = {
    'home': ((0, 36, 480, 854), '8fa6c88c1f849415d599791b4417632cd6dfcfa4a6693d6fe529aa88970d9262'),
    'book_intro': ((0, 36, 480, 854), '4103987c172c9922b6df9ef1451c401f56a2573ec3f9b2b2a56c7bc9e4ed86a7'),
    'phone': ((0, 36, 480, 854), '6e0b2ea7943cf41b12025619eb4d33c264bc3154e4fd5af5a9c82b4d82c764e7'),
    'messages': ((0, 36, 480, 854), 'ae67a68e9a65be99365119ccc9ce9cfbf29ddcf7be081b6cc7a83ce4cfad209a'),
    'faces': ((0, 36, 480, 854), '4d224d0ad57c527991ccc85f1e8ed10abdb790443629af6f75a9f095c240d07d'),
    'contacts': ((0, 36, 459, 165), 'c5774f86dea110d08d6b0a51deb851763e278c97075a4c77e67f209931c7be15'),
    'form': ((0, 36, 460, 204), 'f1c823f3f96e39d6328639a7a3e7da49107427274944330c9c59687e6d0b96f2'),
    'name': ((12, 216, 112, 257), '2280c29a13a36df68c94482cac8908829a2525a3a462fa717aa0fe71a04b37d5'),
    'saved': ((10, 189, 355, 317), '027089fad01346f7fce53074560247318983cffeefc1e2e0a9dcc0181018e25f'),
    'grid': ((0, 12, 320, 307), '588b061e7e09a7f9eee9663d0a6d9eff75e8e243febeb045c6285f0ad309e62e'),
    'picture': ((0, 100, 480, 750), '69eb7b459523134fba081b7790abd571bf5b3273339a4a41fba84672cab76c0c'),
    'next': ((0, 80, 480, 773), 'be49fe8fb707521fd532f1128c1b5d927dc81495c8bf0e5c0e0aecf0c5d4a3ab'),
    'tools': ((0, 773, 480, 854), 'bd250e50dd86c2bc01a90cb0aa60c192b02c24ac16500e94ff7ba2dcf8ad43b2'),
    'favorite': ((0, 773, 480, 854), 'd03d0a15c2c7d1f25f7c23bdd5a615bbe378a3475260646dc2183d5c68a187ad'),
    # Include every column of all three stock thumbnails before the first tap.
    'guide': ((0, 38, 472, 451), '70ea3f2f3bfa4e3c35426ae93ba251f636513bb61ad8a1decd8d7c5ac95dfad4'),
    'chapter': ((0, 38, 450, 392), '5738021ec2647b38888afffa29a5647fbe5665cd407a64dc979237ca500f5c85'),
    'article': ((0, 38, 450, 492), 'f7ff460e847df6dc86edfe44c4ff0555ce6f9188ba0babd373da74615f666e5d'),
}
MENU = ('menu', 'louder', 'silent', 'ring', 'quiet')


def crop(rgb, x, y, end_x, end_y):
    return b''.join(rgb[r*1440+x*3:r*1440+end_x*3] for r in range(y, end_y))


# The upper 166 rows also match the earlier PR1.3 controls verbatim.
SLIDERS = {
    'menu': '2931f57b7f8bb524d412aec0e1b86dfa68b0fd49801135a441f77194efd6538f',
    'louder': '8efbce3aa9c66e5eb7113233055f85c2a901571e754b21a8d8e00538017548c4',
    'silent': '749f50866908b7b30d9df3118d3f565c1b1c4582ad34fa39a65b270f98aac082',
    'ring': 'cb1550d4a65c1d5658faf491d3df812dc189000e57aa62c85da8c15ad6e75972',
    'quiet': '0b51c6433644507edce7b2cb317048b83f5e6abe6a9025672f29a7ac65598a57',
    'muted': '5c2fb5279e25584ed6bd1110c3eaba60c61355b0ce08576f168109b308001fc2',
}
# Original sysuid shows "No Internet connection" with master only (MCE 1).
# Isolated flight-mode sessions have a second line and a different icon.
DISCONNECTED = 'ce5d914edd5de0a0cd3d7c1d555f5f4aed1d2364ee3539baaa82cf289dc5cdc6'
CONNECTIONS = 'e8c1e66f4ef92c6f283f8e3f90245ea661fff7e60186daa6338f74bb0753239d'
SCROLLED = 'a10f8106ed55a9b1f17716d6f1782a938de5fdc563d836410870b5608972a0dd'
SHADED_HOME = 'a80095bc26b538ac56504facbad3b0c3829611eb5d090cf50c3bce72de73994c'
LEGACY_SHADED_HOME = '4fa9d57c734880bde5e4ab25391eec0fb4a28c1ad64db07c244beca2f6b19e67'
# Same full launcher as ui.RETAIL_HOME under the stock Blanco dimmer and
# 12-row menu shadow. The menu content above it is checked independently.
RETAIL_SHADED_HOME = '9ab64397d5cabca6b640f282387fa7d605b21c7f1bf547b7586d59d0379e7cbc'
RINGER = {
    'key_down': '1406fdeec9681b192343f16c60cbd1c5a824a7b5f579804760880ff75ed55e7d',
    'key_up': '9252f3a8cb3087140850bdf92f33080388ad4801f7b847c599df84a3d114c7e5',
}


def check_scrolled(rgb, text, *, terminal):
    ui.check_calendar(rgb, text, first=False, scroll=64)
    if terminal:
        rgb = terminal_app.check_tile(rgb, scroll=64)
    require(sha(ui.home_clean(rgb, scroll=64)[36*1440:]) == SCROLLED, 'wrong scrolled Home')


def check_menu(label, rgb, *, game=True, terminal=False, configured=False, overlay=False):
    require(sha(rgb[36*1440:202*1440]) == SLIDERS[label], 'wrong profile or media slider '+label)
    rows = DISCONNECTED if configured else CONNECTIONS
    require(sha(rgb[202*1440:382*1440]) == rows, 'wrong offline connection or Bluetooth row')
    if terminal and not overlay:
        rgb = terminal_app.check_tile(rgb, shaded=True)
    expected = RETAIL_SHADED_HOME if overlay else SHADED_HOME if game else LEGACY_SHADED_HOME
    require(sha(rgb[382*1440:]) == expected, 'wrong shade or extra controls below the status menu')


def check_ringer(label, rgb, home):
    require(sha(rgb[:36*1440]) == RINGER[label], 'wrong original ringer overlay '+label)
    # The overlay temporarily redirects Home through mcompositor. Compare
    # all underlying RGB channels against direct scanout.
    require(all(abs(a-b) <= 2 for a, b in zip(ui.home_clean(rgb)[36*1440:],
                                                 ui.home_clean(home)[36*1440:], strict=True)),
            'ringer changed the launcher')


# The original compositor uses the PR1.3 854 x 480 canvas. Pin rotated
# Qt layout, text coverage and composited Maliit separately. Home and
# full-size photos must still match the portrait references exactly.
COMPOSITED = {
    'desktop_switcher': '3d824edf05c3d923fe5c18285d2c1d6ca85fe1ab102d1e5a19431660721ab01a',
}


# These 317 rows are unchanged from the previous verified captures.
# The translucent top row is reconstructed separately from Blanco.
COMPOSITED_KEYS = {
    'form': 'da620dd1bbcd4a55bc20571ba451609e0df8697046fac7b1f0222eb47fe02365',
    'name': 'cece70cfa9d5850d6bd5e023bee5626cb222220fd7d55f29a81749a2365e5007',
}


# Same original regions. The full image uses factory fontconfig and the
# ARM JPEG plugin, verified below in the process owning Gallery.
RETAIL_REGIONS = {
    'faces': '46fcc69228a99f16aa196062aa015ea1a590648c845a294c95afbf40ebf1dd33',
    'grid': 'e2e23ccd039e1d988b4a3926bd5ddb0c4bc73a36e3839f31eabb553c2d672a50',
    'picture': 'e7058cf624aad5780b0be8528df58f16a9e5ba96f783e87a9299900f7a772637',
    'next': '580d27fc150f9fe7893f51f0c24d02c4139207c8bcb0c77fff9f8ea10616dbd4',
    'tools': '320329f8af18e43c7ce2998a68e321f9828a59dda938b13e350fc0ec6dfe29aa',
    'favorite': '0eaafb053e29731f7c65f0bcf574e9a7c8b47d45d15dbbd7ed377299610bcf2c',
    'phone': '65a2a22bad53586551fed36460eb85aa725cc4cd280161d46afc47d2a655ba2d',
    'book_intro': 'c437f548471ac1d2050014f179a62749917c4a06debeeb9386a4dc3488c870af',
    'name': 'e4d909b34b5c94058a0889892a865925645985ccc37bc698751167e046982de4',
    'saved': 'b6b8442e787eb630d715624a5911858179ab8d08bf8dfe1611d54a4015d631ed',
    'chapter': 'e910953698fc177feed73fba2d015ed7611435b0d5d836868253b4edc5e785bf',
}
RETAIL_KEYS = {
    'form': '753aed008035b9d94f1d715b6d8bb3c181228d114a8299652e3288bb7c341278',
    'name': 'bc707f32c30127da6e5dfe58cc10042df24de203de63ef7dc2db8dd0c3005b75',
}


def check_gallery_decoder(text):
    """Bind the decoder sample to the first photo and the live Gallery booster."""
    ui.client_owners(text, {'Gallery': CLIENTS['Gallery'], 'GalleryDecoder': CLIENTS['Gallery']})
    pid = re.search(r'^OWNER GalleryDecoder pid=(\d+) ', text, re.M)[1]
    prefix = '/usr/lib/qt4/plugins/imageformats/'
    for role, mapping in (('GalleryAmJpeg', 'libamjpegplugin.so=1'), ('GalleryQtJpeg', 'libqjpeg.so=0')):
        require(re.findall(rf'^OWNER {role} (.*)$', text, re.M) == [f'pid={pid} uid=1000 gid=1000'] and
                re.findall(rf'^PROCESS {role} (.*)$', text, re.M) ==
                [f'/{launcher.DAEMON} pid={pid} QtGui=1 {prefix}{mapping} emulation=0'],
                'wrong retail Gallery decoder '+role)
    require(re.findall(r'^WM jpeg_window=gallery (.*)$', text, re.M) == ['pid='+pid] and
            0 <= text.find('UI_TEST image=21 label=picture ') < text.find('PROCESS GalleryDecoder ') <
            text.find('PROCESS GalleryAmJpeg ') < text.find('PROCESS GalleryQtJpeg ') <
            text.find('WM jpeg_window=gallery ') < text.find('UI_TEST image=22 label=next '),
            'wrong Gallery owner or decoder sample outside the first photo')


def check_region(label, rgb, *, overlay=False):
    box, digest = REGIONS[label]
    if overlay:
        digest = RETAIL_REGIONS.get(label, digest)
    require(sha(crop(rgb, *box)) == digest, 'wrong PR1.3 desktop content '+label)


def check_render(label, rgb, *, game=True, terminal=False, configured=False, overlay=False):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label == 'home' and overlay:
        return ui.check_render(label, rgb, overlay=True)
    if label == 'home' and terminal:
        rgb = terminal_app.check_tile(rgb)
    if label == 'home' and not game:
        require(sha(ui.home_clean(rgb)[36*1440:]) == LEGACY_HOME, 'wrong PR1.3 desktop content home')
    elif label in REGIONS:
        check_region(label, ui.home_clean(rgb) if label == 'home' else rgb, overlay=overlay)
    if label == 'guide':
        for name, (x, y, _, expected) in pixels.GUIDE.items():
            require(sha(crop(rgb, x, y, x+216, y+121)) == expected, 'wrong guide tile '+name)
    elif label == 'home':
        ui.check_render(label, rgb)
    elif label in COMPOSITED_KEYS:
        keys = RETAIL_KEYS if overlay else COMPOSITED_KEYS
        require(rgb[523*1440:536*1440] == pixels.keyboard_shadow((224, 225, 226)) and
                sha(rgb[536*1440:537*1440]) == pixels.CONTACT_EDGE and
                sha(rgb[537*1440:]) == keys[label], 'wrong keyboard or stale keycap '+label)
    elif label in ('lock', 'locked_again'):
        ui.check_render('lock', rgb, overlay=overlay)
    elif label in MENU:
        check_menu(label, rgb, game=game, terminal=terminal, configured=configured, overlay=overlay)
    elif label in ('tools', 'favorite'):
        check_region('next', rgb, overlay=overlay)
    elif label in ('switcher', 'after_switch'):
        # Opening Contacts from its card moves it ahead of Guide and Gallery.
        cards = [(30, 100), (268, 100), (30, 500)]
        light = [ui.bright_pixels(rgb, x, y, 180, 240) > 30000 for x, y in cards]
        require(light == [True, label == 'after_switch', label == 'switcher'] and
                all(any(crop(rgb, x, y, x+180, y+240)) for x, y in cards) and
                not any(crop(rgb, 268, 500, 448, 740)), 'wrong switcher cards')
        if label == 'switcher':
            # The original Contacts heading in the second row includes
            # a sampling tie that differs when rendered at the origin.
            preview = COMPOSITED['desktop_switcher']
            require(sha(crop(rgb, 22, 454, 210, 476)) == preview,
                    'wrong lower-row Contacts preview')
    elif label == 'events':
        # The factory-empty feed contains Home's day, date, and the weather
        # extension empty-state widget without MExtensionHandle's red error icon.
        require(ui.bright_pixels(rgb, 0, 47, 250, 65) >= 400 and
                not any(rgb[175*1440:]), 'missing date or unexpected Events content')
        if overlay:
            wx = crop(rgb, 330, 45, 475, 150)
            red = sum(r > 140 and g < 60 and b < 60
                      for r, g, b in zip(wx[::3], wx[1::3], wx[2::3]))
            grey = sum(min(r, g, b) >= 40
                       for r, g, b in zip(wx[::3], wx[1::3], wx[2::3]))
            require(red == 0 and grey >= 1500,
                    'broken or missing Events weather widget')
    elif label == 'scrolled':
        require(ui.bright_pixels(rgb, 15, 80, 431, 660) > 160000 and
                rgb.count(bytes.fromhex('0047ba')) > 250, 'missing user guide illustration')


def check_desktop(text, *, power=False):
    locks = ui.check_locks(text)
    delays = re.findall(r'^LOCK mode=locked delay=(.*)$', text, re.M)
    standby = re.findall(r'^STANDBY visible=(.*)$', text, re.M)
    require(locks == dict(opened=2, unlocked=2 if power else 1) and delays == ['30', '30'] and
            standby == ['1', '0', '1', '0'] + (['1', '0'] if power else ['1']), 'wrong desktop lock sequence')
    if not power:
        ui.device_mode.check_keys(text, ('short',)*4)
    return locks


def check_relaunch(text, old):
    # PR1.3 Contacts sets LazyShutdownMultiWindow in main. Distinguish
    # closing a window from sending a still-mapped window to the background.
    ui.client_owners(text, {'FirstBook': CLIENTS['AddressBook']})
    first, second = (re.findall(rf'^OWNER {role} pid=(\d+) ', text, re.M)
                     for role in ('FirstBook', 'AddressBook'))
    # A side swipe keeps the window mapped and produces no unmap event.
    home = text.partition(' label=saved ')[2].partition(' label=contact_home ')[0]
    require(f'WM leave=contacts id={old} mapped=1' in home.splitlines() and
            'WM book_unmap=' not in home and 'WM down=' not in home,
            'minimized Contacts window was unmapped')
    between = text.partition(' label=contact_resume ')[2].partition(' label=contact_reopened ')[0]
    actions = re.findall(r'^WM (down=.+|destroyed=.+|book_(?:unmap|map)=.+)$', between, re.M)
    # The compositor can raise Home just before it unmaps the closing
    # window, so the snapshot in WM leave may still report mapped=1.
    # The definitive close is the unmap event before the next map.
    leaves = re.findall(r'^WM leave=contacts id=([0-9a-f]+) mapped=([01])$', between, re.M)
    unmap_at = between.find(f'WM book_unmap={old}')
    require(first == second and len(first) == 1 and
            actions == [f'down={old} dy=690', f'book_unmap={old}', f'book_map={old}'] and
            len(leaves) == 1 and leaves[0][0] == old and unmap_at > 0 and
            (leaves[0][1] == '0' or between.find(f'WM leave=contacts id={old} mapped=1') < unmap_at) and
            re.findall(r'^FRONT (.*)$', between, re.M)[-1:] == [f'contacts id={old}'] and
            re.search(r'^FRONT home id=[0-9a-f]+$', between, re.M),
            'missing Contacts close and prestarted window return')


def check_phone(text, window, home, *, trace=None, desktop=False):
    """A new booster after a crash must not count as a successful return."""
    program = CLIENTS['Phone'][0]
    code = launcher.APPS.index(program) + 1
    before, _, after = text.partition(' label=phone ')
    after, messaging, later = after.partition('\nFRONT messaging-ui ')
    starts = re.findall(rf'^BOOST app={code} pid=([1-9]\d*)$', text, re.M)
    require(len(starts) == 1 and f'BOOST app={code} pid={starts[0]}\n' in before and
            re.findall(r'^BOOSTED Phone (.*)$', text, re.M) == [f'/{program} pid={starts[0]}'] and
            f'\nBOOSTED Phone /{program} pid={starts[0]}\n' in later,
            'Phone process missing or replaced')
    samples = re.findall(r'^CPU phone=(.*)$', text, re.M)
    require(len(samples) == 1 and f'\nCPU phone={samples[0]}\n' in later and
            re.fullmatch(rf'{starts[0]} core=[0-7] threads=[1-9]\d*', samples[0]),
            'unconfirmed Phone thread affinity')
    events = re.findall(r'^(FRONT .*|WM down=.*|WM leave=call-history .*)$', after, re.M)
    back, phone = f'FRONT home id={home}', f'FRONT call-history id={window}'
    leave = f'WM leave=call-history id={window} mapped='
    closed = leave+'0'
    if trace is not None:
        xid = int(window, 16)
        close, hidden = replay_trace.phone_handoff(trace, xid, desktop=desktop, home=int(home, 16))
        # The tree scan can see Home before Xorg reports the unmap. Only
        # a later event on this window, before the next request, proves it.
        if events[5:6] == [leave+'1']:
            fronts = [e for e in trace if e['kind'] == 'front' and close['seq'] < e['seq'] < hidden['seq']]
            require(len(fronts) == 1 and fronts[0]['previous'] == xid and fronts[0]['window'] == int(home, 16)
                    and close['us'] < fronts[0]['us'] < hidden['us'], 'missing delayed Phone unmap')
            closed = leave+'1'
    require(messaging and re.findall(r'^FRONT call-history .*$', before, re.M) == [phone] and
            events == [back, leave+'1', phone, f'WM down={window} dy=690',
                       back, closed, phone, back, leave+'1'],
            'wrong Phone minimize, close or reopen sequence')


KEY_SETTLED = 'fe474747,fd0f0f0f,fa000000'
KEY_TRANSPARENT = '00000000,00000000,00000000'
KEY_BLACK = 'ff000000,ff000000,ff000000'
BOOK_OLD = ((0xb0, 0xb1, 0xb1), (0xb0, 0xb1, 0xb1), (0xf3, 0xf3, 0xf3))
BOOK_SETTLED = 'e0e1e2,e0e1e2,e0e1e2'
DISPLAY_EARLY = {'030303,1c1c1c,f3f3f3', '030303,1c1c1c,f0f0f0'}
DISPLAY_MID = '474747,101010,050505'
DISPLAY_FINAL = '484848,111111,040404'
KEYBOARD_TIMES = (30800, 31300, 31500, 31700, 31900, 32100, 32400, 35100)
KEYBOARD_MAX_LAG = 200
KEY_PAINT_MAX_LATENCY = 600
KEY_SETTLE_MIN_LATENCY = 300
KEY_SETTLE_MAX_LATENCY = 1000
KEY_ALPHA_BACKSTEP = 8
KEY_MAX_COLOUR = 0x60
KEY_DISPLAY_LEAD = 25
KEY_SOURCE_TRANSITION_MAX = 50
KEY_SLIDE_MIN = 150
KEY_SLIDE_MAX = 700
KEY_FRAME_MIN_GAP = 12
KEY_SKIP_MAX_DURATION = 25
KEY_SOURCE_SUPERSEDE_MAX = 25
KEY_BOOK_SUPERSEDE_MAX = 25
KEY_COMPOSITE_MAX_LAG = 50
KEY_SKIP_DISPLAY_LAG = 50
KEY_DISPLAY_CATCHUP = 50
KEY_DISPLAY_SAMPLE_TICK = 17
KEY_BAND_RADIUS = 16
BOOK_SETTLE_MIN = 1500
BOOK_SETTLE_MAX = 2300
DISPLAY_FINAL_MIN = 1200
DISPLAY_FINAL_MAX = 2300
DISPLAY_FINAL_SKEW = 250


def _rgb3(text):
    parts = text.split(',')
    require(len(parts) == 3 and all(re.fullmatch(r'[0-9a-f]{6}', p) for p in parts),
            'wrong keyboard colour triple')
    return tuple(tuple(int(p[i:i+2], 16) for i in (0, 2, 4)) for p in parts)


def _display_rank(value):
    if value in DISPLAY_EARLY:
        return 0
    if value == DISPLAY_MID:
        return 1
    if value == DISPLAY_FINAL:
        return 2
    return None


def _display_rgb(value):
    parts = value.split(',')
    require(len(parts) == 3 and all(re.fullmatch(r'[0-9a-f]{6}', p) for p in parts),
            'wrong composited keyboard colour')
    return tuple(tuple(int(p[i:i+2], 16) for i in (0, 2, 4)) for p in parts)


def _key_pixels(value):
    parts = value.split(',')
    require(len(parts) == 3 and all(re.fullmatch(r'[0-9a-f]{8}', p) for p in parts),
            'wrong Maliit keyboard ARGB sample')
    pixels = []
    for part in parts:
        pixel = int(part, 16)
        pixels.append(((pixel >> 24) & 0xff, (pixel >> 16) & 0xff,
                       (pixel >> 8) & 0xff, pixel & 0xff))
    return tuple(pixels)


def _check_key_pixels(keys):
    for alpha, red, green, blue in keys:
        require(max(red, green, blue) <= KEY_MAX_COLOUR and
                max(red, green, blue) - min(red, green, blue) <= 1,
                'wrong Maliit keyboard animation colour')
        require(alpha or (red, green, blue) == (0, 0, 0),
                'transparent Maliit keyboard pixel has colour')


def _composite_key(keys, book):
    result = []
    for (alpha, red, green, blue), background in zip(keys, book):
        result.append(tuple(min(255, (channel * alpha + base * (255 - alpha) + 127) // 255)
                            for channel, base in zip((red, green, blue), background)))
    return tuple(result)


def _display_between(rgb, low, high):
    return all(min(low[i][j], high[i][j]) <= rgb[i][j] <= max(low[i][j], high[i][j])
               for i in range(3) for j in range(3))


def _keyboard_report(text):
    """Expand compact background, composited and fixed edge samples in place.

    Older captures keep the field names on every line. A single capture
    must use one encoding, with no skipped or inferred values.
    """
    # KDIAG rows from older probes are unrelated to these samples.
    records = re.compile(r'^WM K[BDE]\b.*$', re.M)
    if not records.search(text):
        return text
    require(not re.search(r'^WM (?:book_frame|display_frame|key_edge)=', text, re.M),
            'mixed keyboard sample formats')
    rgb = r'([0-9a-f]{6},[0-9a-f]{6},[0-9a-f]{6})'
    keys = r'([0-9a-f]{8},[0-9a-f]{8},[0-9a-f]{8})'

    def expand(match):
        line = match[0]
        if line.startswith('WM KE'):
            row = re.fullmatch(rf'WM KE ([0-9]+) ([0-9]+) {keys} {rgb} {rgb}', line)
            require(row, 'invalid keyboard edge sample')
            return f'WM key_edge={row[1]} ms={row[2]} keys={row[3]} book={row[4]} display={row[5]}'
        row = re.fullmatch(rf'WM K([BD]) ([0-9]+) ([0-9]+) {rgb}', line)
        require(row, 'invalid keyboard colour sample')
        field = 'book' if row[1] == 'B' else 'display'
        return f'WM {field}_frame={row[2]} ms={row[3]} {field}={row[4]}'

    return records.sub(expand, text)


def _keyboard_bands(text, keys, books, displays, settle_ms):
    """Bind each strip to the last display change before the settled source."""
    lines = re.findall(r'^WM KS\b.*$', text, re.M)
    if not lines:
        return None
    earlier = [i for i, (ms, _) in enumerate(displays) if ms < settle_ms]
    require(earlier and len(lines) == 3, 'missing keyboard band')
    index = earlier[-1]
    stamp, rgb = displays[index]
    require(keys[0][0] <= stamp and books[0][0] <= stamp, 'keyboard band precedes its sources')
    key_ms, source = max(row for row in keys if row[0] <= stamp)
    book_ms, background = max(row for row in books if row[0] <= stamp)
    bands = []
    digits = (2*KEY_BAND_RADIUS+1)*20  # ARGB, RGB, RGB
    for column, line in enumerate(lines):
        match = re.fullmatch(rf'WM KS {index} {stamp} {column} ([0-9a-f]{{{digits}}})', line)
        require(match, 'invalid keyboard band index, time or size')
        raw = bytes.fromhex(match[1])
        values = [(tuple(raw[i:i+4]), tuple(raw[i+4:i+7]), tuple(raw[i+7:i+10]))
                  for i in range(0, len(raw), 10)]
        require(values[KEY_BAND_RADIUS] == (source[column], background[column], rgb[column]),
                'keyboard band disagrees with fixed pixel')
        bands.append(values)
    return index, stamp-max(key_ms, book_ms), key_ms == keys[-2][0], bands


def _early_band(observation, *, composited):
    """Locate the original early edge from the moving shadow, without looking at RGB."""
    index, lag, last_paint, bands = observation
    require(last_paint and composited and lag <= KEY_COMPOSITE_MAX_LAG, 'late keyboard band')
    fixed, book, page = zip(*(band[KEY_BAND_RADIUS] for band in bands))
    require(book == BOOK_OLD and _composite_key(fixed, book) == page,
            'keyboard band lacks a simultaneous fixed composite')
    # At rest the 13 px shadow begins at 523, with three clear rows.
    # At a 12 px displacement its first nonzero row is 538. Use the
    # third column (y=520..552) to locate it, two rows below that probe.
    first = next((i for i, (key, _, _) in enumerate(bands[2]) if key[0]), None)
    require(first is not None and first >= 6, 'missing keyboard shadow origin')
    offset = first-2
    require(offset != KEY_BAND_RADIUS, 'no keyboard displacement')
    # The shadow is uniform across x. Reconstruct the eight black
    # rows and the transition into the opaque border with one common
    # Qt raster weight. The first strip starts 553-536 = 17 rows later.
    # Check both X columns wherever they overlap.
    ramp = [(a, 0, 0, 0) for a in pixels.EDIT_ALPHA[3:]] + [(255, 64, 64, 65)]
    def matches(weight):
        for i, (a, b) in enumerate(zip(ramp, ramp[1:])):
            key = tuple((lo*(16-weight)+hi*weight)//16 for lo, hi in zip(a, b))
            y = first+i
            if y < len(bands[2]) and bands[2][y][0] != key:
                return False
            if y >= 17 and bands[0][y-17][0] != key:
                return False
        return True

    require(any(matches(w) for w in range(16)), 'wrong sliding keyboard shadow')
    # Require four adjacent pixels of the dark edge and the key face.
    # No search over rows, earlier backgrounds or later display samples.
    for j in range(offset-3, offset+1):
        source, background, display = zip(*(band[j] for band in bands))
        require(source == ((250, 0, 0, 0), (255, 28, 28, 28), (0, 0, 0, 0)),
                'wrong translated Maliit edge')
        require(background[:2] == BOOK_OLD[:2] and display[:2] == ((3, 3, 3), (28, 28, 28)) and
                _composite_key(source, background) == display,
                'wrong translated keyboard composite')
    require(bands[2][offset][1] == BOOK_OLD[2], 'wrong translated Contacts background')
    return index


def _keyboard_slide(text, frames, paint_ms, settle_ms):
    """Correlate the original forward finished() with the same two X reads.

    The leading shadow is already painted when the three higher samples
    still read transparent. Those samples can also stop changing while the
    animation is moving through the last fraction of a pixel.
    """
    import linux739
    clocks = linux739.check_keyboard_clock(text)
    shadow = re.findall(r'^WM key_onset=1 origin=([1-9]\d*) argb=([0-9a-f]{104})$', text, re.M)
    require(len(shadow) == text.count('WM key_onset') == 1 and
            re.search(r'^WM key_clock=1 .*\nWM key_onset=1 .*\nWM key_frame=1 ', text, re.M) and
            frames[1][1] == KEY_TRANSPARENT and frames[2][0] == paint_ms,
            'missing simultaneous Maliit shadow and transparent probes')
    origin, argb = shadow[0]
    expected = ''.join(f'{a:02x}000000' for a in pixels.EDIT_ALPHA) + 'ff404041'
    require(argb == expected, 'wrong bottom edge at first Maliit paint')
    signal = re.findall(r'^IME_SLIDE ([1-9]\d*) ([1-9]\d*) 350 350 1 0$', text, re.M)
    require(len(signal) == text.count('IME_SLIDE') == 1, 'missing original Maliit animation completion')
    start, finish = (int(v) - int(origin)*1000 for v in signal[0])
    mapped, first, fixed, stable = (clocks[i][0] for i in (0, 1, 2, -1))
    require(stable//1000 == settle_ms and abs(mapped-start) <= KEY_SOURCE_TRANSITION_MAX*1000 and
            start <= first < fixed < finish and
            (350-KEY_DISPLAY_SAMPLE_TICK)*1000 <= finish-start <= KEY_SLIDE_MAX*1000,
            'invalid Maliit animation clock')
    # Apply both original budgets to the independent events. Keep the
    # fixed probes and their pixel/composite checks at their original times.
    for end in (stable, finish):
        require(KEY_SETTLE_MIN_LATENCY*1000 <= end-mapped <= KEY_SETTLE_MAX_LATENCY*1000 and
                KEY_SLIDE_MIN*1000 <= end-first <= KEY_SLIDE_MAX*1000,
                'unexpected Maliit keyboard slide duration')
    return dict(animation_us=finish-start, first_paint_us=first-mapped,
                probes_us=fixed-mapped, settled_us=stable-mapped, finished_us=finish-mapped)


def check_keyboard_sources(text, *, slide=False):
    """Check the original Maliit and Contacts source windows independently,
    with fixed early samples plus the original slide-animation lifecycle."""
    text = _keyboard_report(text)
    maps = re.findall(r'^WM key_map window=([0-9a-f]+) ms=(\d+)$', text, re.M)
    require(len(maps) == 1 and int(maps[0][0], 16) > 0, 'missing Maliit keyboard lifecycle event')
    map_ms = int(maps[0][1])
    require(29500 <= map_ms <= 30500, 'delayed Maliit keyboard presentation')

    frames = re.findall(r'^WM key_frame=(\d+) ms=(\d+) keys=([0-9a-f,]{26})$', text, re.M)
    require(len(frames) >= 3 and [int(f[0]) for f in frames] == list(range(len(frames))),
            'missing or disordered Maliit animation frames')
    key_frames = [(int(ms), keys) for _, ms, keys in frames]
    require(all(ms >= map_ms for ms, _ in key_frames) and
            all(key_frames[i][0] < key_frames[i + 1][0] for i in range(len(key_frames) - 1)),
            'invalid Maliit animation frame timing')
    require(key_frames[0][0] == map_ms and key_frames[0][1] == KEY_BLACK,
            'missing original Maliit initial window state')
    require(all(key_frames[i][1] != key_frames[i + 1][1] for i in range(len(key_frames) - 1)),
            'duplicated Maliit animation frame')
    for _, keys in key_frames:
        _check_key_pixels(_key_pixels(keys))
    paints = re.findall(r'^WM key_paint ms=(\d+) keys=([0-9a-f,]{26})$', text, re.M)
    require(len(paints) == 1, 'missing Maliit first paint event')
    paint_ms, paint_keys = int(paints[0][0]), paints[0][1]
    require((paint_ms, paint_keys) in key_frames and paint_keys not in (KEY_TRANSPARENT, KEY_BLACK),
            'unmatched Maliit first paint')
    settled = re.findall(r'^WM key_settled ms=(\d+) keys=([0-9a-f,]{26})$', text, re.M)
    require(len(settled) == 1 and settled[0][1] == KEY_SETTLED,
            'missing Maliit settled presentation')
    settle_ms = int(settled[0][0])
    require((settle_ms, KEY_SETTLED) in key_frames and paint_ms <= settle_ms and
            paint_ms - map_ms <= KEY_PAINT_MAX_LATENCY and
            KEY_SETTLE_MIN_LATENCY <= settle_ms - map_ms <= KEY_SETTLE_MAX_LATENCY,
            'unexpected Maliit keyboard presentation latency')
    require(any(paint_ms <= ms < settle_ms and keys not in
                (KEY_TRANSPARENT, KEY_BLACK, KEY_SETTLED) for ms, keys in key_frames),
            'missing Maliit slide animation intermediate frame')
    settled_at = next(i for i, (ms, _) in enumerate(key_frames) if ms == settle_ms)
    require(all(keys == KEY_SETTLED for _, keys in key_frames[settled_at:]),
            'Maliit keyboard left settled state during Contacts form')
    require(any(paint_ms < ms < settle_ms and keys not in
                (KEY_TRANSPARENT, KEY_BLACK, KEY_SETTLED) for ms, keys in key_frames),
            'missing Maliit slide animation intermediate frame')
    timing = None
    if slide:
        timing = _keyboard_slide(text, key_frames, paint_ms, settle_ms)
    else:
        require('WM key_onset' not in text and 'IME_SLIDE' not in text,
                'unbound Maliit slide evidence')
        require(KEY_SLIDE_MIN <= settle_ms - paint_ms <= KEY_SLIDE_MAX,
                'unexpected Maliit keyboard slide duration')
    transparent_seen = False
    for ms, keys in key_frames:
        if ms < paint_ms:
            if keys == KEY_TRANSPARENT:
                transparent_seen = True
            else:
                require(keys == KEY_BLACK and not transparent_seen,
                        'Maliit keyboard window painted before its map event')
        elif ms < settle_ms:
            require(keys not in (KEY_BLACK, KEY_TRANSPARENT, KEY_SETTLED),
                    'Maliit keyboard animation phase is invalid')
        else:
            require(keys == KEY_SETTLED, 'Maliit keyboard left settled state')
    painted = [(ms, _key_pixels(keys)) for ms, keys in key_frames
               if paint_ms <= ms < settle_ms]
    for (_, first), (_, second) in zip(painted, painted[1:]):
        for index in range(3):
            require(second[index][0] + KEY_ALPHA_BACKSTEP >= first[index][0],
                    'Maliit keyboard animation alpha regressed')
    books = re.findall(r'^WM book_frame=(\d+) ms=(\d+) book=([0-9a-f,]{20})$', text, re.M)
    require(len(books) >= 2 and [int(b[0]) for b in books] == list(range(len(books))),
            'missing or disordered Contacts background frames')
    book_frames = [(int(ms), book) for _, ms, book in books]
    require(all(ms >= map_ms for ms, _ in book_frames) and
            all(book_frames[i][0] < book_frames[i + 1][0] for i in range(len(book_frames) - 1)),
            'invalid Contacts background frame timing')
    require(all(book_frames[i][1] != book_frames[i + 1][1] for i in range(len(book_frames) - 1)),
            'duplicated Contacts background frame')
    settled_book = _rgb3(BOOK_SETTLED)
    old_book = BOOK_OLD
    for _, book in book_frames:
        rgb = _rgb3(book)
        require(all(min(old, new) <= value <= max(old, new)
                    for pixel, old_pixel, new_pixel in zip(rgb, BOOK_OLD, settled_book)
                    for value, old, new in zip(pixel, old_pixel, new_pixel)),
                'invalid Contacts background transition colour')
    book_done = re.findall(r'^WM book_settled ms=(\d+) book=([0-9a-f,]{20})$', text, re.M)
    require(len(book_done) == 1 and book_done[0][1] == BOOK_SETTLED,
            'missing Contacts background completion')
    book_settle_ms = int(book_done[0][0])
    require((book_settle_ms, BOOK_SETTLED) in book_frames,
            'unmatched Contacts background completion')
    require(book_frames[-1][1] == BOOK_SETTLED, 'Contacts background did not settle')
    book_values = [(ms, _rgb3(book)) for ms, book in book_frames]
    require(book_values[0][1] == settled_book,
            'Contacts background did not start from its settled state')
    old_at = next((i for i, (_, rgb) in enumerate(book_values) if rgb == old_book), None)
    require(old_at is not None, 'missing original Contacts background focus transition')
    require(book_values[old_at][0] < settle_ms,
            'Contacts background focus transition completed too late')
    for (_, first), (_, second) in zip(book_values[:old_at + 1], book_values[1:old_at + 1]):
        for channel in (0, 1):
            require(second[channel] <= first[channel],
                    'Contacts background focus transition regressed')
        require(second[2] >= first[2], 'Contacts background focus transition regressed')
    settled_at_book = next(i for i, (ms, _) in enumerate(book_values) if ms == book_settle_ms)
    for (_, first), (_, second) in zip(book_values[old_at:settled_at_book + 1],
                                       book_values[old_at + 1:settled_at_book + 1]):
        for channel in (0, 1):
            require(second[channel] >= first[channel],
                    'Contacts background fade transition regressed')
        require(second[2] <= first[2], 'Contacts background fade transition regressed')
    require(all(rgb == settled_book for ms, rgb in book_values if ms >= book_settle_ms),
            'Contacts background left settled state')
    require(BOOK_SETTLE_MIN <= book_settle_ms - map_ms <= BOOK_SETTLE_MAX,
            'unexpected Contacts background completion timing')

    displays = re.findall(r'^WM display_frame=(\d+) ms=(\d+) display=([0-9a-f]{6},[0-9a-f]{6},[0-9a-f]{6})$',
                          text, re.M)
    require(displays and [int(d[0]) for d in displays] == list(range(len(displays))),
            'missing or disordered composited keyboard frames')
    display_frames = [(int(ms), display) for _, ms, display in displays]
    require(all(ms >= map_ms for ms, _ in display_frames) and
            all(display_frames[i][0] < display_frames[i + 1][0]
                for i in range(len(display_frames) - 1)),
            'invalid composited frame timing')
    require(all(display_frames[i][1] != display_frames[i + 1][1]
                for i in range(len(display_frames) - 1)),
            'duplicated composited keyboard frame')
    book_states = [(ms, _rgb3(book)) for ms, book in book_frames]
    display_states = [(ms, _display_rgb(display)) for ms, display in display_frames]
    key_states = [(ms, _key_pixels(keys)) for ms, keys in key_frames]

    # A 60 Hz deadline is normally 16-17 ms, but an XDamage wake-up makes the
    # sampling loop run early.  The one-millisecond clock truncates the
    # observation time, and the book/display streams record those wake-ups.
    # A single 11 ms animation observation is therefore legal only when an
    # independent observation proves that the loop really ran inside it;
    # any other density, a repeat, or adjacent compression stays forbidden.
    animation_times = [ms for ms, _ in key_frames if paint_ms <= ms <= settle_ms]
    wake_times = sorted({ms for ms, _ in book_frames} |
                        {ms for ms, _ in display_frames})
    short_gap_seen = False
    for first, second in zip(animation_times, animation_times[1:]):
        gap = second - first
        if gap >= KEY_FRAME_MIN_GAP:
            continue
        wake = next((stamp for stamp in wake_times if first < stamp < second), None)
        require(gap == KEY_FRAME_MIN_GAP - 1 and not short_gap_seen and wake is not None,
                f'Maliit keyboard animation frames too close (ms={first} next_ms={second} '
                f'gap={gap} wake_ms={wake} repeated={short_gap_seen})')
        short_gap_seen = True

    def key_valid_at(index, when_ms):
        key_ms = key_frames[index][0]
        if key_ms > when_ms:
            return False
        if index + 1 < len(key_frames) and key_frames[index + 1][0] <= when_ms:
            return when_ms - key_frames[index + 1][0] <= KEY_SOURCE_SUPERSEDE_MAX
        return True

    def book_valid_at(index, when_ms):
        book_ms = book_states[index][0]
        if book_ms > when_ms:
            return False
        if index + 1 < len(book_states) and book_states[index + 1][0] <= when_ms:
            return when_ms - book_states[index + 1][0] <= KEY_BOOK_SUPERSEDE_MAX
        return True

    def has_composite(keys, ms):
        pixels = _key_pixels(keys)
        return any(ms <= display_ms <= ms + KEY_COMPOSITE_MAX_LAG and
                   any(book_valid_at(bi, display_ms) and
                       _composite_key(pixels, book_rgb) == rgb
                       for bi, (_, book_rgb) in enumerate(book_states))
                   for display_ms, rgb in display_states)

    def display_explained(display_ms, rgb):
        return any(key_valid_at(ki, display_ms) and
                   any(book_valid_at(bi, display_ms) and
                       _composite_key(key_pixels, book_rgb) == rgb
                       for bi, (_, book_rgb) in enumerate(book_states))
                   for ki, (_, key_pixels) in enumerate(key_states))

    def state_boxes(states, when_ms, supersede):
        """Time-valid recorded source states and adjacent animation steps.

        The root window is read just before the two source windows are
        sampled, so a state can reach the composited edge one sampling lead
        before its own sample.  A recorded state stays usable for the same
        bounded supersede after the next sample.  Two adjacent samples that
        are at most one display tick apart also bracket an original
        animation step: the display can show a value between them that was
        never sampled by itself.  Longer held states stay valid until their
        next recorded change, so a legal unchanged picture may persist.
        """
        for index, (state_ms, state) in enumerate(states):
            next_ms = states[index + 1][0] if index + 1 < len(states) else None
            until = None if next_ms is None else next_ms + supersede
            if when_ms < state_ms - KEY_DISPLAY_LEAD:
                continue
            if until is not None and when_ms > until:
                continue
            yield state, state
            if (next_ms is not None and
                    next_ms - state_ms <= KEY_SOURCE_TRANSITION_MAX):
                yield state, states[index + 1][1]

    def composite_derivable(key_low, key_high, book_low, book_high, rgb):
        """Can a valid source and Contacts state composite to this pixel?

        The three channels share one alpha: an intermediate Maliit pixel is
        still one premultiplied ARGB value, not three unrelated mixes.  The
        recorded alpha backstep is only available while an adjacent source
        step is being interpolated.
        """
        interpolated = key_low is not key_high
        for pixel in range(3):
            alpha_low = min(key_low[pixel][0], key_high[pixel][0])
            alpha_high = max(key_low[pixel][0], key_high[pixel][0])
            if interpolated:
                alpha_low = max(0, alpha_low - KEY_ALPHA_BACKSTEP)
            for alpha in range(alpha_low, alpha_high + 1):
                rest = 255 - alpha
                for channel in range(3):
                    colour_low = min(key_low[pixel][channel + 1],
                                     key_high[pixel][channel + 1])
                    colour_high = max(key_low[pixel][channel + 1],
                                      key_high[pixel][channel + 1])
                    base_low = min(book_low[pixel][channel],
                                   book_high[pixel][channel])
                    base_high = max(book_low[pixel][channel],
                                    book_high[pixel][channel])
                    target = rgb[pixel][channel]
                    for base in range(base_low, base_high + 1):
                        if alpha == 0:
                            if base == target:
                                break
                            continue
                        first = (colour_low * alpha + base * rest + 127) // 255
                        last = (colour_high * alpha + base * rest + 127) // 255
                        if first <= target <= last:
                            break
                    else:
                        break
                else:
                    break
            else:
                return False
        return True

    def display_supported(display_ms, rgb):
        return any(composite_derivable(key_low, key_high, book_low, book_high, rgb)
                   for key_low, key_high in state_boxes(
                       key_states, display_ms, KEY_SOURCE_SUPERSEDE_MAX)
                   for book_low, book_high in state_boxes(
                       book_states, display_ms, KEY_BOOK_SUPERSEDE_MAX))

    def book_supported(display_ms, rgb):
        return any(low == high == rgb for low, high in state_boxes(
            book_states, display_ms, KEY_BOOK_SUPERSEDE_MAX))

    def early_state(display_ms, rgb):
        return (rgb[0] == (3, 3, 3) and rgb[1] == (28, 28, 28) and
                display_supported(display_ms, rgb))

    # The composited edge is sampled on every change. Maliit's slide and the
    # Contacts indicator fade pass through original intermediate frames
    # before the recorded early, mid and final keyboard states.  The opening
    # display is either the bare settled Contacts background or the composite
    # of the mapped black Maliit state; v574's first display is black at the
    # map time and becomes the bare background 16 ms later.
    require(display_frames[0][0] <= map_ms + KEYBOARD_MAX_LAG,
            'composited keyboard did not start from the settled Contacts background')
    edge_times = [int(stamp) for stamp in
                  re.findall(r'^WM key_edge=\d+ ms=(\d+)', text, re.M)]
    observe_end = max(edge_times) if edge_times else display_frames[-1][0]

    # Every inspect_keyboard() call samples the two source windows and the
    # presented display in one iteration.  A record with a non-display source
    # observation inside a display hold therefore proves that the sampler was
    # running while the picture had no valid source.  Without such an
    # observation the old picture is only a lower bound on the change time.
    observation_times = sorted({
        int(stamp) for stamp in re.findall(
            r'^WM (?:key_map window=\S+|key_frame=\d+|key_paint|key_settled|'
            r'book_frame=\d+|book_settled|key_edge=\d+) ms=(\d+)', text, re.M)})

    def display_holds(from_ms, to_ms, rgb, supported=display_supported):
        """Every millisecond of a display state needs a valid source.

        The candidate source/background sets only change at a window start
        (recorded state minus the display lead) or just after a supersede
        window expires.  Test each resulting constant segment once instead
        of assuming that the frame's appearance instant is representative.
        """
        changes = []
        for states, supersede in ((key_states, KEY_SOURCE_SUPERSEDE_MAX),
                                  (book_states, KEY_BOOK_SUPERSEDE_MAX)):
            for index, (state_ms, _) in enumerate(states):
                point = state_ms - KEY_DISPLAY_LEAD
                if from_ms < point <= to_ms:
                    changes.append(point)
                if index + 1 < len(states):
                    point = states[index + 1][0] + supersede + 1
                    if from_ms < point <= to_ms:
                        changes.append(point)
        points = [from_ms] + sorted(set(changes))
        return [(point, supported(point, rgb)) for point in points]

    def check_display_hold(index, ms, until, rgb, supported=display_supported):
        states = display_holds(ms, until, rgb, supported)
        require(states[0][1], 'composited keyboard frame has no valid source')
        bad_at = next((point for point, ok in states if not ok), None)
        if bad_at is None:
            return
        # After a source window expires the next loop iteration is at most one
        # 60 Hz frame_deadline tick away (the integer msec stamp truncates).
        # A longer unsupported tail, or a recorded source observation inside
        # it, is not an unseen sampling gap: the sampler was running and the
        # old picture was still recorded.  This is not the fixed-sample
        # catch-up (which requires its own valid source and exact next frame).
        # The allowance is also not a budget that is renewed for free on the
        # next frame: the frame must have been explained for at least as long
        # as the gap it asks to leave unexplained.  A sequence of frames that
        # is only momentarily valid at source-window boundaries therefore
        # cannot acquire successive exemptions and accumulate a long stale
        # picture.  Fully explained (and unlimited) holds stay unaffected.
        next_ms = (display_frames[index + 1][0]
                   if index + 1 < len(display_frames) else 0)
        require(all(not ok for point, ok in states if point >= bad_at) and
                index + 1 < len(display_frames) and
                next_ms - bad_at <= KEY_DISPLAY_SAMPLE_TICK and
                bad_at - ms >= next_ms - bad_at and
                not any(bad_at <= stamp < next_ms
                        for stamp in observation_times),
                'composited keyboard frame has no valid source')

    # The keyboard window is mapped before its first visible state.  Until
    # the first non-black Maliit state becomes time-valid the display can be
    # the bare Contacts background or the composite of the mapped black
    # source (v574).  Once that state is time-valid this opening allowance
    # no longer applies: the rest of the opening is checked with the same
    # composite provenance as every other display hold.
    mapping_end = next(ms for ms, keys in key_frames
                       if keys != KEY_BLACK) - KEY_DISPLAY_LEAD

    def mapping_supported(when_ms, rgb):
        # Before the first non-black Maliit state is time-valid the display
        # can be the bare Contacts background (state-matched) or a composite
        # from the recorded state windows (the mapped black source is
        # derivable).  After that point only the ordinary composite applies.
        if when_ms < mapping_end:
            return (book_supported(when_ms, rgb) or
                    display_supported(when_ms, rgb))
        return display_supported(when_ms, rgb)

    for index in range(len(display_frames)):
        ms, value = display_frames[index]
        until = (display_frames[index + 1][0] - 1
                 if index + 1 < len(display_frames) else observe_end)
        check_display_hold(index, ms, until, _display_rgb(value),
                           mapping_supported)
    mid_states = [i for i, (_, value) in enumerate(display_frames)
                  if value == DISPLAY_MID]
    final_states = [i for i, (_, value) in enumerate(display_frames)
                    if value == DISPLAY_FINAL]
    early_states = [i for i, (ms, _) in enumerate(display_frames)
                    if early_state(ms, _display_rgb(display_frames[i][1]))]
    bands = _keyboard_bands(text, key_states, book_states, display_states, settle_ms)
    if not early_states and bands:
        early_states.append(_early_band(
            bands, composited=has_composite(key_frames[-2][1], key_frames[-2][0])))
    require(early_states and mid_states and final_states,
            'missing original composited keyboard state')
    early_index, mid_index, final_index = early_states[0], mid_states[0], final_states[0]
    require(1 < early_index < mid_index < final_index,
            'unexpected composited keyboard transition order')
    settled_rgb = _rgb3(BOOK_SETTLED)
    early_rgb = _rgb3(display_frames[early_index][1])
    mid_rgb = _rgb3(DISPLAY_MID)
    final_rgb = _rgb3(DISPLAY_FINAL)
    first_settled = next((i for i, (_, value) in enumerate(display_frames)
                          if value == BOOK_SETTLED), None)
    require(first_settled is not None and first_settled < early_index and
            all(_display_rgb(display_frames[i][1]) == ((0, 0, 0), (0, 0, 0), (0, 0, 0))
                for i in range(first_settled)),
            'wrong initial composited frame')
    for index in range(early_index):
        rgb = _display_rgb(display_frames[index][1])
        require(all(0 <= channel <= 0xf3 for pixel in rgb for channel in pixel) and
                all(max(pixel) - min(pixel) <= 4 for pixel in rgb),
                'unexpected composited keyboard slide-in colour')
    for index in range(early_index + 1, mid_index):
        ms, value = display_frames[index]
        require(display_supported(ms, _display_rgb(value)),
                'unexpected composited keyboard early-to-mid colour')
    previous = mid_rgb
    for index in range(mid_index + 1, final_index + 1):
        ms, value = display_frames[index]
        current = _display_rgb(value)
        require(display_supported(ms, current),
                'composited keyboard fade frame has no valid source')
        require(_display_between(current, mid_rgb, final_rgb),
                'unexpected composited keyboard fade colour')
        for pixel in range(3):
            for channel in range(3):
                start, end = mid_rgb[pixel][channel], final_rgb[pixel][channel]
                if end >= start:
                    require(previous[pixel][channel] <= current[pixel][channel] <= end,
                            'composited keyboard fade regressed')
                else:
                    require(end <= current[pixel][channel] <= previous[pixel][channel],
                            'composited keyboard fade regressed')
        previous = current
    require(all(value == DISPLAY_FINAL for _, value in display_frames[final_index:]),
            'composited keyboard left its settled state')
    final_at = display_frames[final_index][0]
    require(DISPLAY_FINAL_MIN <= final_at - map_ms <= DISPLAY_FINAL_MAX,
            'unexpected composited keyboard completion timing')
    require(abs(final_at - book_settle_ms) <= DISPLAY_FINAL_SKEW,
            'Contacts background and keyboard completion out of order')

    matched = [keys in (KEY_BLACK, KEY_TRANSPARENT) or has_composite(keys, ms)
               for ms, keys in key_frames]
    for index, (ms, keys) in enumerate(key_frames):
        if matched[index]:
            continue
        # Identify the exact interval in the retained report. Debugging a
        # missed paint should not require another capture or a looser check.
        next_key = key_frames[index + 1][0] if index + 1 < len(key_frames) else None
        previous = max((t for t, _ in display_frames if t <= ms), default=None)
        following = next((t for t, _ in display_frames if t > ms), None)
        detail = (f' (key_frame={index} ms={ms} next_ms={next_key} '
                  f'display_ms={previous},{following})')
        # The display edge is sampled on change at roughly one frame. A
        # genuine 16 ms source animation tick can fall between two display
        # samples; it is still bounded by matched neighbours, the minimum
        # animation spacing and the surrounding composited display frames.
        require((0 < index < len(key_frames) - 1 and
                 ms != paint_ms and ms < settle_ms and
                 key_frames[index - 1][1] not in (KEY_BLACK, KEY_TRANSPARENT) and
                 matched[index - 1] and matched[index + 1]),
                'Maliit source animation frame has no matching composite'+detail)
        next_ms = key_frames[index + 1][0]
        require(next_ms - ms <= KEY_SKIP_MAX_DURATION,
                'Maliit source animation frame lasted too long without composite'+detail)
        require(ms - key_frames[index - 1][0] >= KEY_FRAME_MIN_GAP and
                next_ms - ms >= KEY_FRAME_MIN_GAP,
                'Maliit keyboard animation frames too close'+detail)
        require(any(ms <= display_ms < next_ms for display_ms, _ in display_states),
                'Maliit source animation frame has no matching composite'+detail)
        for frame, (display_ms, rgb) in enumerate(display_states):
            if ms <= display_ms <= next_ms + KEY_SKIP_DISPLAY_LAG:
                require(display_explained(display_ms, rgb),
                        'Maliit source animation frame has no matching composite'+detail+
                        f' keys={keys} display_frame={frame} ms={display_ms} display={display_frames[frame][1]}')

    edges = re.findall(r'^WM key_edge=(.*)$', text, re.M)
    require(len(edges) == 8, 'missing keyboard samples')
    samples = []
    previous = 0
    for i, edge in enumerate(edges, 1):
        row = re.fullmatch(rf'{i} ms=(\d+) keys=([0-9a-f,]{{26}}) '
                           r'book=([0-9a-f,]{20}) display=([0-9a-f,]{20})', edge)
        require(row is not None, 'wrong Maliit keyboard source')
        ms = int(row[1])
        keys, book, display = row[2], row[3], row[4]
        nominal = KEYBOARD_TIMES[i - 1]
        require(nominal <= ms <= nominal + KEYBOARD_MAX_LAG,
                'unexpected Maliit keyboard sample timing')
        if i > 1:
            interval = nominal - KEYBOARD_TIMES[i - 2]
            require(interval - KEYBOARD_MAX_LAG <= ms - previous <= interval + KEYBOARD_MAX_LAG,
                    'wrong Maliit keyboard sample interval')
        previous = ms
        last_keys = [value for stamp, value in key_frames if stamp <= ms]
        require(last_keys and last_keys[-1] == keys, 'unmatched Maliit keyboard sample')
        direct = any(book_valid_at(bi, ms) and
                     _composite_key(_key_pixels(keys), book_rgb) == _display_rgb(display)
                     for bi, (_, book_rgb) in enumerate(book_states))
        if not direct:
            # The sampled display can still show the previous frame for a few
            # milliseconds after a source change; the next recorded display
            # frame must show the sample's own source over its background.
            # A lagging sample is only legitimate when the picture it still
            # shows was itself derived from valid sources and background.
            require(display_supported(ms, _display_rgb(display)),
                    'Maliit keyboard source does not compose to display sample')
            expected = _composite_key(_key_pixels(keys), _rgb3(book))
            later = [(stamp, value) for stamp, value in display_frames if stamp > ms]
            require(later and later[0][0] - ms <= KEY_DISPLAY_CATCHUP and
                    _display_rgb(later[0][1]) == expected,
                    'Maliit keyboard source does not compose to display sample')
        if i == 1:
            if keys != KEY_SETTLED:
                require(ms < settle_ms, 'unsettled first sample after completion')
                require(any(paint_ms <= stamp < settle_ms and value == keys
                            for stamp, value in key_frames),
                        'first sample is not a recorded animation frame')
        else:
            require(keys == KEY_SETTLED, 'Maliit keyboard not settled at fixed sample')
        last_book = [value for stamp, value in book_frames if stamp <= ms]
        require(last_book and last_book[-1] == book, 'unmatched Contacts background sample')
        if ms >= book_settle_ms:
            require(book == BOOK_SETTLED, 'Contacts background not settled at fixed sample')
        matching = [index for index, (stamp, value) in enumerate(display_frames)
                    if stamp <= ms and value == display]
        require(matching and matching[-1] == max(
            index for index, (stamp, _) in enumerate(display_frames) if stamp <= ms),
            'unmatched composited keyboard sample')
        display_index = matching[-1]
        if i == 1:
            require(display_index >= early_index,
                    'composited keyboard early state missing at first sample')
        elif i >= 2:
            require(display_index >= mid_index,
                    'composited keyboard mid state missing at fixed sample')
        if i in (7, 8):
            require(book == BOOK_SETTLED and display == DISPLAY_FINAL,
                    'unsettled Contacts or keyboard edge')
        if book != BOOK_SETTLED:
            # Rounding can make the final composited pixels appear while the
            # Contacts background is still moving.  That is legal only when
            # the sample's own source and recorded background compose
            # exactly to the displayed value; otherwise the final edge
            # cannot precede the settled background.
            require((display != DISPLAY_FINAL or direct) and
                    (display == DISPLAY_FINAL or display_index < final_index),
                    'composited edge settled before Contacts background')
        samples.append((ms, keys, book, display, display_index))
    require([sample[4] for sample in samples] ==
            sorted(sample[4] for sample in samples),
            'composited keyboard sample order regressed')
    require(samples[1][0] >= settle_ms and samples[-1][0] >= book_settle_ms,
            'completion events after fixed samples')
    return timing


def check_session(session, text, *, game=True, terminal=False, bilinear=False, configured=False, phone_trace=None,
                  slide=False, transfer_ms=0, overlay=False):
    pixels.check_shadow_sources(text, (('form', 523), ('name', 523)))
    timing = check_keyboard_sources(text, slide=slide)
    locks = check_desktop(text)
    roles = CLIENTS
    if slide:
        roles = roles | {'KeyboardSlide': ('usr/bin/meego-im-uiserver', 'libfajita-slide-check.so')}
        locks['keyboard_slide'] = timing
    clients = ui.client_owners(text, roles)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=10, cancelled=0)
    if overlay:
        check_gallery_decoder(text)
        ui.launcher_scroll(text, 'GUIDE_APP', 'userguide', ('gallery_home',))
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=3', 'set=1'],
            'unconfirmed volume changes')
    home_shots = ('home', 'unlocked', 'closed', 'contact_home',
                  'gallery_home', 'guide_home', 'after_pan', 'again')
    windows, bodies, home = {}, {}, None
    clocks = ui.clock_checks(text, images, 'again', configured_case='desktop' if configured else None,
                             transfer_ms=transfer_ms)
    for label, window, _, rgb in ui.verified_frames(session, images, clocks=clocks, bilinear=bilinear,
                                                    overlay=overlay):
        role = ROLES[label]
        if label == 'contact_reopened':
            check_relaunch(text, windows['contacts'])
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        check_render(label, rgb, game=game, terminal=terminal, configured=configured, overlay=overlay)
        if label == 'unlocked':
            home = rgb
        elif label in RINGER:
            check_ringer(label, rgb, home)
        bodies[label] = ui.body_digest(label, rgb, text, home_shots)
    require(len(set(windows.values())) == 6 and all(bodies[k] == bodies['home'] for k in home_shots),
            'failed to restore Home')
    check_phone(text, windows['call-history'], windows['home'], trace=phone_trace, desktop=True)
    require(bodies['saved'] == bodies['contact_resume'] == bodies['contact_reopened'] == bodies['switch_to_contacts']
            and bodies['article'] != bodies['scrolled'], 'lost contact or failed to scroll article')
    return dict(**locks, clients=clients, frames=len(images), volume=[1, 3, 1], ringer_keys=True,
                contacts_resumed=True, contacts_reopened=True, favorite_selected=True,
                article_scrolled=True, switcher_cards=3)
