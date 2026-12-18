"""Offline checks for the dedicated PR1.3 desktop replay, never a boot prerequisite."""
import re

import desktop
from image import require, sha
import launcher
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
REGIONS = {
    'home': ((0, 36, 480, 854), '94c55c2c138bab58eb7c7e10c7d84eb2d6a578235dfe9590762569cffd4490f1'),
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
CONNECTIONS = 'e8c1e66f4ef92c6f283f8e3f90245ea661fff7e60186daa6338f74bb0753239d'
SHADED_HOME = '4fa9d57c734880bde5e4ab25391eec0fb4a28c1ad64db07c244beca2f6b19e67'
RINGER = {
    'key_down': '1406fdeec9681b192343f16c60cbd1c5a824a7b5f579804760880ff75ed55e7d',
    'key_up': '9252f3a8cb3087140850bdf92f33080388ad4801f7b847c599df84a3d114c7e5',
}


def check_menu(label, rgb):
    require(sha(rgb[36*1440:202*1440]) == SLIDERS[label], 'wrong profile or media slider '+label)
    require(sha(rgb[202*1440:382*1440]) == CONNECTIONS, 'wrong offline connection or Bluetooth row')
    require(sha(rgb[382*1440:]) == SHADED_HOME, 'wrong shade or extra controls below the status menu')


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


def check_region(label, rgb):
    box, digest = REGIONS[label]
    require(sha(crop(rgb, *box)) == digest, 'wrong PR1.3 desktop content '+label)


def check_render(label, rgb):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        check_region(label, ui.home_clean(rgb) if label == 'home' else rgb)
    if label == 'guide':
        for name, (x, y, _, expected) in pixels.GUIDE.items():
            require(sha(crop(rgb, x, y, x+216, y+121)) == expected, 'wrong guide tile '+name)
    elif label == 'home':
        ui.check_render(label, rgb)
    elif label in COMPOSITED_KEYS:
        require(rgb[523*1440:536*1440] == pixels.keyboard_shadow((224, 225, 226)) and
                sha(rgb[536*1440:537*1440]) == pixels.CONTACT_EDGE and
                sha(rgb[537*1440:]) == COMPOSITED_KEYS[label], 'wrong keyboard or stale keycap '+label)
    elif label in ('lock', 'locked_again'):
        ui.check_render('lock', rgb)
    elif label in MENU:
        check_menu(label, rgb)
    elif label in ('tools', 'favorite'):
        check_region('next', rgb)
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
        # The factory-empty feed contains only Home's day and date.
        require(ui.bright_pixels(rgb, 0, 47, 250, 65) >= 400 and
                not any(rgb[175*1440:]), 'missing date or unexpected Events content')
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


def check_phone(text, window, home):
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
    require(messaging and re.findall(r'^FRONT call-history .*$', before, re.M) == [phone] and
            events == [back, leave+'1', phone, f'WM down={window} dy=690',
                       back, leave+'0', phone, back, leave+'1'],
            'wrong Phone minimize, close or reopen sequence')


def check_keyboard_sources(text):
    """Check the clients below the two exact scanout crops independently."""
    maps = re.findall(r'^WM key_map window=([0-9a-f]+) ms=(\d+)$', text, re.M)
    require(len(maps) == 1, 'missing Maliit keyboard lifecycle event')
    map_ms = int(maps[0][1])
    require(29500 <= map_ms <= 30500, 'delayed Maliit keyboard presentation')
    edges = re.findall(r'^WM key_edge=(.*)$', text, re.M)
    require(len(edges) == 8, 'missing keyboard samples')
    first_delay = 1400
    max_lag = 200
    offsets = (0, 500, 700, 900, 1100, 1300, 1600, 4300)
    last = 0
    previous = 0
    for i, edge in enumerate(edges, 1):
        row = re.fullmatch(rf'{i} ms=(\d+) keys=fe474747,fd0f0f0f,fa000000 '
                           r'book=([0-9a-f,]+) display=([0-9a-f,]+)', edge)
        require(row and int(row[1]) > last, 'wrong Maliit keyboard source')
        ms = int(row[1])
        expected = map_ms + first_delay + offsets[i-1]
        require(expected <= ms <= expected + max_lag,
                'unexpected Maliit keyboard sample timing')
        if i > 1:
            nominal = offsets[i-1] - offsets[i-2]
            require(nominal - max_lag <= ms - previous <= nominal + max_lag,
                    'wrong Maliit keyboard sample interval')
        previous = last = ms
        if i in (7, 8):
            require(row.groups()[1:] == ('e0e1e2,e0e1e2,e0e1e2', '484848,111111,040404'),
                    'unsettled Contacts or keyboard edge')

def check_session(session, text):
    pixels.check_shadow_sources(text, (('form', 523), ('name', 523)))
    check_keyboard_sources(text)
    locks = check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=10, cancelled=0)
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=3', 'set=1'],
            'unconfirmed volume changes')
    home_shots = ('home', 'unlocked', 'closed', 'contact_home',
                  'gallery_home', 'guide_home', 'after_pan', 'again')
    windows, bodies, home = {}, {}, None
    clocks = ui.clock_checks(text, images, 'again')
    for label, window, _, rgb in ui.verified_frames(session, images, clocks=clocks):
        role = ROLES[label]
        if label == 'contact_reopened':
            check_relaunch(text, windows['contacts'])
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        check_render(label, rgb)
        if label == 'unlocked':
            home = rgb
        elif label in RINGER:
            check_ringer(label, rgb, home)
        bodies[label] = ui.body_digest(label, rgb, text, home_shots)
    require(len(set(windows.values())) == 6 and all(bodies[k] == bodies['home'] for k in home_shots),
            'failed to restore Home')
    check_phone(text, windows['call-history'], windows['home'])
    require(bodies['saved'] == bodies['contact_resume'] == bodies['contact_reopened'] == bodies['switch_to_contacts']
            and bodies['article'] != bodies['scrolled'], 'lost contact or failed to scroll article')
    return dict(**locks, clients=clients, frames=len(images), volume=[1, 3, 1], ringer_keys=True,
                contacts_resumed=True, contacts_reopened=True, favorite_selected=True,
                article_scrolled=True, switcher_cards=3)
