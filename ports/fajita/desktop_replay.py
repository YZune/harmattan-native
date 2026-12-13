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
    'controls': ((0, 84, 480, 854), '9d5d12399e8af94fc89ab2f5e6b71cb5b77465842b81d2cdfd5ac1c9c56bb08e'),
    'tones': ((0, 84, 480, 854), 'b14e8dd75b971605ea33d6819221bb041875ad83e9e3957c24e9995ccc221276'),
    'contacts': ((0, 36, 459, 165), '53c122f95d4897a2df224f163aff7c026f0c399b6df04159c2b42365b4731080'),
    'form': ((0, 36, 460, 204), '8cc0f968db176b5754b0543c6b01406e111e5e7fb585e6b8d445cb1e5a1fabf2'),
    'name': ((12, 216, 112, 257), 'c9efd77aa571cdac8edca2830d948559a1b345d56c7e403225bfdda352e0fc1d'),
    'saved': ((10, 189, 355, 317), 'cd424c3b98852aa1b3d75e6fa02accc51a62dd0eb6058dc90a9d2180e5bf16be'),
    'grid': ((0, 12, 320, 307), 'b47bf5f16928aa68e51f5a6d71f73446c15e530500b75bf6e94e5409df3c7133'),
    'picture': ((0, 100, 480, 750), 'c1423d173bae02219738c80830e7831ee758e756a3b118ade318f97ad0d4c1fe'),
    'next': ((0, 100, 480, 750), '90012d49d267317a444bf57712a843a2f26d61d06a305a4bd43d340ef14be8af'),
    'tools': ((120, 796, 161, 839), '17966712d73a9e3e401a7976e5958e90963a151bf6b6ebc7b1a09fd63c559d78'),
    'favorite': ((120, 796, 161, 839), 'f9739ade5b0e4a14228cf2e5463c62d045d69153748c225c7ec73dbeeeccdcd7'),
    'guide': ((0, 38, 450, 451), '73b6a4c0655e2ea2754a8739de06e1ddd88ff6492835a78e78295ec48f55af54'),
    'chapter': ((0, 38, 450, 392), '863afdeb9e6d908cc0106d0f0d3d6159bdf53c88903f1fa6c4820a7ef83c3bd8'),
    'article': ((0, 38, 450, 492), 'd31ec57672cc008a876f5c5ba4b0dd031d19467ef3d219229c5abca7a46792c0'),
}
MENU = ('menu', 'louder', 'silent', 'ring', 'quiet', 'darker', 'restored')
# Match the entire letter area exactly, independently of the form header.
# The third reviewed rendering differs from the first at 901 dark edge
# pixels (levels 0–77, maximum delta 2). The letter shapes are unchanged.
LETTER_KEYS = {
    '2ac4b22780c93c34bc9d51a82f2cae0723eddba290e40dba84d54e8b01edadd9',
    'd86f67b5a63c768d6d9b8c2dc9ce8e9a43bdace16dfb5f9931dc7541c5d2a20f',
    '712364eb73306e0418b7b7115a767e3181454cc341035dd17b4ffd26d09eaaaf',
}


def crop(rgb, x, y, end_x, end_y):
    return b''.join(rgb[r*1440+x*3:r*1440+end_x*3] for r in range(y, end_y))


def check_menu(label, rgb):
    captions = b''.join(crop(rgb, *box) for box in (
        (5, 40, 168, 85), (5, 126, 140, 165), (5, 210, 140, 242), (5, 289, 135, 331)))
    require(sha(captions) == 'd9ed7632cb4e939d0d3138802bef25d55cf5fa17c997a0dfad26defff5aa3952'
            and ui.bright_pixels(rgb, 407, 282, 67, 50) >= 30, 'missing menu or charge level')
    require(sha(crop(rgb, 5, 342, 174, 382)) == '81946e7291cf930daf453b3641113771deaab99cdfa8b369dfa43317db685cad'
            and ui.bright_pixels(rgb, 407, 342, 67, 40) >= 30, 'missing session countdown')
    blue = bytes.fromhex('4591ff')
    require((crop(rgb, 60, 106, 61, 107) == blue) == (label == 'silent') and
            (crop(rgb, 220, 106, 221, 107) == blue) == (label != 'silent'), 'wrong sound profile')
    volume = 0 if label == 'muted' else 281 if label in ('louder', 'silent', 'ring') else 94
    brightness = 187 if label == 'darker' else 374
    require(crop(rgb, 0, 180, 480, 181).count(bytes.fromhex('cc09ba')) == volume and
            crop(rgb, 0, 260, 480, 261).count(bytes.fromhex('ffb21a')) == brightness,
            'wrong volume or brightness slider '+label)


def check_region(label, rgb):
    box, digest = REGIONS[label]
    require(sha(crop(rgb, *box)) == digest, 'wrong PR1.3 desktop content '+label)


def check_render(label, rgb):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label in REGIONS:
        check_region(label, ui.without_calendar(rgb) if label == 'home' else rgb)
    if label == 'home':
        ui.check_render(label, rgb, extended=True)
    elif label == 'form':
        require(sha(crop(rgb, 0, 542, 480, 762)) in LETTER_KEYS, 'wrong contact keyboard')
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
            require(sha(crop(rgb, 22, 454, 210, 476)) ==
                    '9f1b74aee4db93111377730a5cd5b4cd0881ce30dca8e1b49548a0f1b258a8b7',
                    'wrong lower-row Contacts preview')
    elif label == 'events':
        require(ui.bright_pixels(rgb, 0, 47, 250, 65) >= 400 and
                sha(crop(rgb, 0, 228, 464, 334)) == '6b127f98378901f9460d2eea5e708a73128fd6decdabdf2b73ade2c4f019425a'
                and sha(crop(rgb, 0, 363, 464, 463)) == 'f887f88dfd8e173ef7f1affdaa2b24e6bfb32aa4b9cc9366b3276b992258decb',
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
    require(len(second) == 1 and first != second and
            re.findall(r'^CLOSE request id=(.*)$', text, re.M) == [old] and
            re.findall(r'^DISMISS (.*)$', text, re.M) == [f'contacts id={old} dy=690'],
            'missing Contacts process restart')


def check_session(session, text):
    locks = check_desktop(text)
    clients = ui.client_owners(text, CLIENTS)
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=6, cancelled=0)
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
