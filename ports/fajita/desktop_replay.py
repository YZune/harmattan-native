"""Offline checks for the dedicated PR1.3 desktop replay, never a boot prerequisite."""
import re

import desktop
from image import require, sha
import retail_ui as ui

SHOTS = ('home lock unlocked menu louder silent ring quiet darker restored closed '
         'contacts form name saved contact_home contact_resume contact_reopened grid picture next tools favorite gallery_home '
         'guide chapter article scrolled guide_home after_pan switcher switch_to_contacts after_switch '
         'events again controls tones back_to_controls controls_home locked_again').split()
ROLES = dict.fromkeys(SHOTS, 'home')
ROLES.update(dict.fromkeys(('contacts', 'form', 'name', 'saved', 'contact_resume',
                            'contact_reopened', 'switch_to_contacts'), 'contacts'))
ROLES.update(dict.fromkeys(('grid', 'picture', 'next', 'tools', 'favorite'), 'gallery'))
ROLES.update(dict.fromkeys(('guide', 'chapter', 'article', 'scrolled'), 'userguide'))
ROLES.update(dict.fromkeys(('controls', 'tones', 'back_to_controls'), 'fajita-settings'))
CLIENTS = ui.SYSTEM_CLIENTS | {
    'StatusVolume': ('usr/bin/sysuid', desktop.VOLUME.split('/')[-1]),
    'Store': (desktop.STORE, 'libtracker-data.so'),
    'AddressBook': (desktop.CONTACTS, 'libfajita-contacts.so'),
    'Gallery': (desktop.GALLERY, 'libgallerycore.so'),
    'Guide': (desktop.GUIDE, 'libQtWebKit.so'),
}

# Stable PR1.3 regions in logical coordinates. Keep time, blinking caret,
# status indicators and scroll position outside the exact comparisons.
REGIONS = {
    'home': ((0, 36, 480, 502), 'b08e8fba9c9e2b0aa53f8ca0ebb9fd2e5ccb2da532d10748703b4ca87e7b06d1'),
    'controls': ((0, 84, 480, 854), '6f28569d2d7bb18e02ef6936d45565fec2c0f2c4000168d3dd1e951b6b7bcf21'),
    'tones': ((0, 84, 480, 854), '6ff9738b1509d9ea7baa32b9b140d71ef588399f7349715030af8387dff8f995'),
    'contacts': ((0, 36, 459, 165), 'cddc9b8c52a53a1cf4d61dd04f79ec3207c2612faa2b14c7a7784e404294fcf5'),
    'form': ((0, 36, 460, 204), 'fd7138d0583113a0bb4d86e3a69f2d61b87723d7e49a6f351cd368a3dbb92a16'),
    'name': ((12, 216, 112, 257), '4656732fa37ddc58c94c713bd3f246c9017a578c7f8778ba713f652ab3ffa86a'),
    'saved': ((10, 189, 355, 317), '027089fad01346f7fce53074560247318983cffeefc1e2e0a9dcc0181018e25f'),
    'grid': ((0, 12, 320, 307), 'f21865be6670ca1615cf34c6ec8651eef7b7f6b055eb74a502af04aef5afeb12'),
    'picture': ((0, 100, 480, 750), 'c1423d173bae02219738c80830e7831ee758e756a3b118ade318f97ad0d4c1fe'),
    'next': ((0, 100, 480, 750), '90012d49d267317a444bf57712a843a2f26d61d06a305a4bd43d340ef14be8af'),
    'tools': ((120, 796, 161, 839), '17966712d73a9e3e401a7976e5958e90963a151bf6b6ebc7b1a09fd63c559d78'),
    'favorite': ((120, 796, 161, 839), 'f9739ade5b0e4a14228cf2e5463c62d045d69153748c225c7ec73dbeeeccdcd7'),
    'guide': ((0, 38, 450, 451), 'fa514c27b761df102241c7cc3ba72bdd7e1f3eda8e93411ced689a496c2d61c8'),
    'chapter': ((0, 38, 450, 392), '5738021ec2647b38888afffa29a5647fbe5665cd407a64dc979237ca500f5c85'),
    'article': ((0, 38, 450, 492), 'f7ff460e847df6dc86edfe44c4ff0555ce6f9188ba0babd373da74615f666e5d'),
}
MENU = ('menu', 'louder', 'silent', 'ring', 'quiet', 'darker', 'restored')


def crop(rgb, x, y, end_x, end_y):
    return b''.join(rgb[r*1440+x*3:r*1440+end_x*3] for r in range(y, end_y))


def check_menu(label, rgb):
    captions = b''.join(crop(rgb, *box) for box in (
        (5, 40, 168, 85), (5, 126, 140, 165), (5, 210, 140, 242), (5, 289, 135, 331)))
    # Quarter-turn rasterization changes coverage on antialiased edges.
    labels = '1a393343ed61727200a0a75858f1db4fcbd9f3f14fa9fe060facee2c1c09bdd6'
    timer = '3875339882960c42cddccbb9f3fa12a80ff1fc652da570112dd5b09db7b79948'
    require(sha(captions) == labels and ui.bright_pixels(rgb, 407, 282, 67, 50) >= 30,
            'missing menu or charge level')
    require(sha(crop(rgb, 5, 342, 174, 382)) == timer and ui.bright_pixels(rgb, 407, 342, 67, 40) >= 30,
            'missing session countdown')
    blue = bytes.fromhex('4591ff')
    require((crop(rgb, 60, 106, 61, 107) == blue) == (label == 'silent') and
            (crop(rgb, 220, 106, 221, 107) == blue) == (label != 'silent'), 'wrong sound profile')
    volume = 0 if label == 'muted' else 281 if label in ('louder', 'silent', 'ring') else 94
    brightness = 187 if label == 'darker' else 374
    require(crop(rgb, 0, 180, 480, 181).count(bytes.fromhex('cc09ba')) == volume and
            crop(rgb, 0, 260, 480, 261).count(bytes.fromhex('ffb21a')) == brightness,
            'wrong volume or brightness slider '+label)


# The original compositor uses the PR1.3 854 x 480 canvas. Pin rotated
# Qt layout, text coverage and composited Maliit separately. Home and
# full-size photos must still match the portrait references exactly.
COMPOSITED = {
    'desktop_switcher': 'b475de066f634021ffbf484ec64031bcc309258ea34ba367a1bf029e205f36da',
    'event1': '29c2da01b718b4fea3a7751a5bb57351d39610fa2f03afd7d08dfd9654f38aa5',
    'event2': '4456387b14c9ccde66f27837292381e9fb30fd445345f40498af7703a88d217e',
}


# Sample both layouts after the Contacts scroll indicator settles. Derive
# the upper case reference from the verified PR1.3 form, with its 6 x 92
# indicator strip (470,536) taken from the settled lower case readback.
# Compare the *entire* keyboard, including that strip and both corners.
COMPOSITED_KEYS = {
    'form': 'c53c7a110140bdb9830c043978cef85c60f4987812bf03f285760d0efdd0ea36',
    'name': 'b5b93bd01c5f51fd4131da724e2abe227f56ae009db89963d7dfaf81bb1bfca3',
}


def check_region(label, rgb):
    box, digest = REGIONS[label]
    require(sha(crop(rgb, *box)) == digest, 'wrong PR1.3 desktop content '+label)


def check_render(label, rgb):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        check_region(label, ui.without_calendar(rgb) if label == 'home' else rgb)
    if label == 'home':
        ui.check_render(label, rgb)
    elif label in COMPOSITED_KEYS:
        require(sha(rgb[536*1440:]) == COMPOSITED_KEYS[label], 'wrong keyboard or stale keycap '+label)
    elif label == 'back_to_controls':
        check_region('controls', rgb)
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
        first, second = COMPOSITED['event1'], COMPOSITED['event2']
        require(ui.bright_pixels(rgb, 0, 47, 250, 65) >= 400 and
                sha(crop(rgb, 0, 228, 464, 334)) == first and sha(crop(rgb, 0, 363, 464, 463)) == second,
                'missing session or gallery event')
    elif label == 'scrolled':
        require(ui.bright_pixels(rgb, 15, 80, 431, 660) > 160000 and
                rgb.count(bytes.fromhex('0047ba')) > 250, 'missing user guide illustration')


def check_desktop(text):
    locks = ui.check_locks(text)
    require(locks == dict(opened=2, unlocked=1) and re.findall(r'^LOCK cause=(.*)$', text, re.M) ==
            ['initial delay=60', 'key delay=60'] and
            re.findall(r'^STANDBY request=(.*)$', text, re.M) == ['1 cause=idle'],
            'wrong desktop lock sequence')
    return locks


def check_relaunch(text, old):
    # X can reuse the same window ID for a new client. Check both process
    # owners, the close request and the actual change of PID.
    ui.client_owners(text, {'FirstBook': CLIENTS['AddressBook']})
    first, second = (re.findall(rf'^OWNER {role} pid=(\d+) ', text, re.M)
                     for role in ('FirstBook', 'AddressBook'))
    # The plugin receives the gesture and sends its own close request.
    # Require a real DestroyNotify between the two verified readbacks.
    events = re.findall(r'^WM (down=.+|destroyed=.+)$', text, re.M)
    closed = (events == [f'down={old} dy=690', f'destroyed={old}'] and
              re.search(r' label=contact_resume .*?\nWM down=.*?\nWM destroyed=.*?'
                        r' label=contact_reopened ', text, re.S))
    require(len(first) == len(second) == 1 and first != second and closed,
            'missing Contacts process restart')


def check_keyboard_sources(text):
    """Check the clients below the two exact scanout crops independently."""
    edges = re.findall(r'^WM key_edge=(.*)$', text, re.M)
    require(len(edges) == 8, 'missing keyboard samples')
    last = 0
    for i, edge in enumerate(edges, 1):
        row = re.fullmatch(rf'{i} ms=(\d+) keys=fe474747,fd0f0f0f,fa000000 '
                           r'book=([0-9a-f,]+) display=([0-9a-f,]+)', edge)
        require(row and int(row[1]) > last, 'wrong Maliit keyboard source')
        last = int(row[1])
        if i in (7, 8):
            require(row.groups()[1:] == ('e0e1e2,e0e1e2,e0e1e2', '484848,111111,040404'),
                    'unsettled Contacts or keyboard edge')


def check_session(session, text):
    check_keyboard_sources(text)
    locks = check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=7, cancelled=0)
    require(re.findall(r'^MAIN_VOLUME (.*)$', text, re.M) == ['read=1', 'set=3', 'set=1'],
            'unconfirmed volume changes')
    changes = re.findall(r'^(?:LIGHT (.*)|UI_TEST image=\d+ label=(quiet|darker|restored) .*)$', text, re.M)
    require([a or b for a, b in changes][:5] ==
            ['quiet', 'target=256 status=0', 'darker', 'target=512 status=0', 'restored'],
            'unconfirmed brightness changes')
    launcher = ('home', 'unlocked', 'closed', 'contact_home',
                'gallery_home', 'guide_home', 'after_pan', 'again', 'controls_home')
    windows, bodies, countdown = {}, {}, {}
    for label, window, _, rgb in ui.verified_frames(session, images):
        role = ROLES[label]
        if label == 'contact_reopened':
            check_relaunch(text, windows.pop('contacts'))
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        check_render(label, rgb)
        if label in MENU:
            countdown[label] = crop(rgb, 407, 342, 474, 382)
        bodies[label] = ui.body_digest(label, rgb, text, launcher)
    require(countdown['menu'] != countdown['restored'], 'frozen session countdown')
    require(len(set(windows.values())) == 5 and all(bodies[k] == bodies['home'] for k in launcher),
        'failed to restore Home')
    require(bodies['saved'] == bodies['contact_resume'] == bodies['contact_reopened'] == bodies['switch_to_contacts']
            and bodies['article'] != bodies['scrolled'], 'lost contact or failed to scroll article')
    return dict(**locks, clients=clients, frames=len(images), volume=[1, 3, 1], brightness=[4, 2, 4],
                contacts_resumed=True, contacts_reopened=True, favorite_selected=True,
                article_scrolled=True, switcher_cards=3)
