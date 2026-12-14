"""Offline checks for the dedicated PR1.3 desktop replay, never a boot prerequisite."""
import re

import desktop
from image import require, sha
import retail_pixels as pixels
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
    'BookInput': (desktop.CONTACTS, 'libminputcontext.so'),
    'AddressBook': (desktop.CONTACTS, 'libqtcontacts_tracker.so'),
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
    'form': ((0, 36, 460, 204), 'f1c823f3f96e39d6328639a7a3e7da49107427274944330c9c59687e6d0b96f2'),
    'name': ((12, 216, 112, 257), '2280c29a13a36df68c94482cac8908829a2525a3a462fa717aa0fe71a04b37d5'),
    'saved': ((10, 189, 355, 317), '027089fad01346f7fce53074560247318983cffeefc1e2e0a9dcc0181018e25f'),
    'grid': ((0, 12, 320, 307), 'f21865be6670ca1615cf34c6ec8651eef7b7f6b055eb74a502af04aef5afeb12'),
    'picture': ((0, 100, 480, 750), 'c1423d173bae02219738c80830e7831ee758e756a3b118ade318f97ad0d4c1fe'),
    'next': ((0, 80, 480, 773), '2bf628297b97a269e7ecb29ea18c3bab2fc93234a8a1862501661402b25eb83e'),
    'tools': ((0, 773, 480, 854), 'e9cfdf98c0ec4ae1e0011cb6803a1562b1fb26d0676d6bbd12e7eb2346824ccf'),
    'favorite': ((0, 773, 480, 854), '3709568b81910670aa3669d1c7b2c942b06e3093076d99d64f1d1b6de4f06dea'),
    # Include every column of all three stock thumbnails before the first tap.
    'guide': ((0, 38, 472, 451), '70ea3f2f3bfa4e3c35426ae93ba251f636513bb61ad8a1decd8d7c5ac95dfad4'),
    'chapter': ((0, 38, 450, 392), '5738021ec2647b38888afffa29a5647fbe5665cd407a64dc979237ca500f5c85'),
    'article': ((0, 38, 450, 492), 'f7ff460e847df6dc86edfe44c4ff0555ce6f9188ba0babd373da74615f666e5d'),
}
MENU = ('menu', 'louder', 'silent', 'ring', 'quiet', 'darker', 'restored')


def crop(rgb, x, y, end_x, end_y):
    return b''.join(rgb[r*1440+x*3:r*1440+end_x*3] for r in range(y, end_y))


def check_menu(label, rgb):
    captions = b''.join(crop(rgb, *box) for box in (
        (5, 40, 168, 85), (5, 126, 140, 165), (5, 210, 140, 242), (5, 289, 135, 331)))
    # Keep premultiplied coverage from the native EGLImage. The Qt copy
    # round trip changed some antialiased glyph channels by one level.
    labels = '9881906408d3f8a245925195aa3e621255dfe5a93546dba7dc16e366b6bd7bbb'
    timer = 'bc8c45a712973bf303126d339b5289baaf4ef43a591688c19fe8dcfde791daae'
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


# Pin both settled layouts, including the 6 x 92 indicator strip and
# both corners. With EGLImage the former Qt conversion is gone. A
# channel-by-channel comparison of the entire form and typed view
# against the verified Qt path showed at most one level of rounding.
COMPOSITED_KEYS = {
    'form': 'ef7d3d0340a243086411b4269af3fcef69701a9d30d8f52d7d1090e692d49e28',
    'name': '544cf5cd7105e973274e532f679d11b1ee44bc6667ffa831e08948f45747fe08',
}


def check_region(label, rgb):
    box, digest = REGIONS[label]
    require(sha(crop(rgb, *box)) == digest, 'wrong PR1.3 desktop content '+label)


def check_render(label, rgb):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        check_region(label, ui.without_calendar(rgb) if label == 'home' else rgb)
    if label == 'guide':
        for name, (x, y, _, expected) in pixels.GUIDE.items():
            require(sha(crop(rgb, x, y, x+216, y+121)) == expected, 'wrong guide tile '+name)
    elif label == 'home':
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
    # PR1.3 Contacts sets LazyShutdownMultiWindow in main. Distinguish
    # closing a window from sending a still-mapped window to the background.
    ui.client_owners(text, {'FirstBook': CLIENTS['AddressBook']})
    first, second = (re.findall(rf'^OWNER {role} pid=(\d+) ', text, re.M)
                     for role in ('FirstBook', 'AddressBook'))
    between = text.partition(' label=contact_resume ')[2].partition(' label=contact_reopened ')[0]
    actions = re.findall(r'^WM (down=.+|destroyed=.+|book_(?:unmap|map)=.+)$', between, re.M)
    require(first == second and len(first) == 1 and
            actions == [f'down={old} dy=690', f'book_unmap={old}', f'book_map={old}'] and
            f'WM leave=contacts id={old} mapped=0' in between.splitlines() and
            re.findall(r'^FRONT (.*)$', between, re.M)[-1:] == [f'contacts id={old}'] and
            re.search(r'^FRONT home id=[0-9a-f]+$', between, re.M),
            'missing Contacts close and prestarted window return')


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
            check_relaunch(text, windows['contacts'])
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
