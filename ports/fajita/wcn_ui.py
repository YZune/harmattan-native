"""Evidence from the paired WLAN settings replay, never ordinary panel sessions."""
import json
import re

from image import require, sha

# PR1.3 Blanco status PNGs and their 20x20 RGB pixels over the black
# status bar. These references come from the input filesystem.
ICONS = {
    'wlan': (
        'bb08ffc2b4ef622fa55c19192bb3ef54bb7459b03a1140a5fdbd948e42ef188e',
        '338c90860bb01512cada4bf91295d134bc5f0948622976d81f3ba77809e5e2fc'),
    'wlan-active': (
        '31cfe6a97076967b64920290c811f30b63b46db007a382f7164a5164f5e727d1',
        '8c5fc2c25b076b5d71767a733ed963bdce5755b91c49409f86b2f70b10fbb118'),
}


NETWORKS = {
    'wlan': '539d1178e62e02604a467aeb8d0c73a45049472ac875b38a046a0112b79e89d1',
    'wlan-strength1': '4515351ac1a16da82369805715426c9c8ad691fd32fd926ef7894530fae0db64',
    'wlan-strength2': 'ef4149eb8b8eb46d22ed19609a6e49e556709c9adbe20cd6f4a7731ac6b70c44',
    'wlan-strength3': 'ef5552107c569cfe8a748b671e2ff9605c9fdaeb76d3cb10bcbb2bd3e21da16b',
    'wlan-strength4': 'c512f058fd79c4c4639a70a56cc5c7de07c0d701753dcada1b3e884f92efd7fe',
    'wlan-strength5': '539d1178e62e02604a467aeb8d0c73a45049472ac875b38a046a0112b79e89d1',
}


LOCKS = {
    'wpa': '56b74faf4e6ef63df24534c22d0060fb2706d5ce94b27670c014fd6b5691b343',
    'wep': 'd5823d93152565a8512c5e2a0ce591be632e100643f99f13033cf12eed3605ab',
}


def verify_icons(tree, meta):
    from retail_pixels import decode
    from wcn_settings import _NEW, _SHARED

    def pixels(path, origin, size):
        require(meta['sources'].get(path) == dict(source='/'+path, sha256=origin), 'wrong WLAN icon')
        rgba = decode(tree.resolve(path), origin, size, size, 4)
        return sha(bytes((rgba[i+c]*rgba[i+3]+127)//255 for i in range(0, len(rgba), 4) for c in range(3)))

    prefix = 'usr/share/themes/blanco/meegotouch/icons/icon-'
    for name, (origin, expected) in ICONS.items():
        require(pixels(prefix+'s-status-'+name+'.png', origin, 20) == expected, 'wrong WLAN status reference')
    for name, expected in NETWORKS.items():
        path = prefix+'m-common-'+name+'.png'
        require(pixels(path, _SHARED[path][1], 64) == expected, 'wrong WLAN network reference')
    for name, expected in LOCKS.items():
        path = prefix+'s-wlan-'+name+'.png'
        require(pixels(path, _NEW[path][1], 32) == expected, 'wrong WLAN lock reference')


def _tile(rgb, x, y, size):
    at = 3*(480*y+x)
    return b''.join(rgb[i:i+size*3] for i in range(at, at+size*1440, 1440))


def _square(rgb, x, y, size):
    return sha(_tile(rgb, x, y, size))


def indicator(rgb):
    """Match the complete original alpha-blended icon, ignoring the clock."""
    require(len(rgb) == 480*854*3, 'wrong logical screen')
    for x in range(58, 205):
        digest = _square(rgb, x, 5, 20)
        for name, (_, expected) in ICONS.items():
            if expected == digest:
                return name, x
    return None


def _module(text, role, exe, library, count=1):
    pattern = (rf'^PROCESS {role} /usr/bin/{re.escape(exe)} pid=([1-9]\d*) QtGui=1 '
               rf'{re.escape(library)}=1 emulation=0\nOWNER {role} pid=\1 uid=1000 gid=1000$')
    matches = re.findall(pattern, text, re.M)
    require(len(matches) == count == text.count('\nPROCESS '+role+' ') and
            len(set(matches)) == 1 and int(matches[0]) > 1, 'wrong original WLAN process '+role)
    return matches[0]


def _services(text):
    ui = _module(text, 'WlanStatus', 'sysuid', '/lib/mce-1.so', 2)
    menu = _module(text, 'WlanMenu', 'sysuid', 'libstatusindicatormenu-internetconnection.so', 2)
    dialogs = _module(text, 'WlanDialogs', 'applauncherd.bin', 'libselectconnectiondialogplugin.so', 2)
    page = _module(text, 'WlanSettings', 'applauncherd.bin', 'libinternetapplet.so', 3)
    editor = _module(text, 'WlanEdit', 'applauncherd.bin', 'libwlaniaptype.so', 3)
    require(ui == menu and page == editor and len({ui, dialogs, page}) == 3 and
            '\nEXIT wcn-dialogs=' not in text, 'mismatched original Settings and System UI services')


SHOTS = (
    'main', 'menu', 'internet', 'saved', 'editor', 'security', 'advanced',
    'dns', 'auto', 'stored', 'new', 'scan', 'more', 'counters',
    'return', 'ready', 'down', 'off', 'on', 'list', 'chosen',
    'back', 'status', 'refresh', 'final',
)


def _networks(rgb, start):
    """Count distinct, populated rows with original signal and lock pixels.

    Never include network names, hashes of names or BSSIDs in the report.
    The synthetic 'hidden WLAN' entry cannot provide a lock.
    """
    labels = set()
    for y in range(start, 823, 80):
        if (_square(rgb, 16, y-32, 64) not in NETWORKS.values() or
                _square(rgb, 432, y-16, 32) not in LOCKS.values()):
            continue
        at = 3*(480*(y-16)+96)
        name = b''.join(rgb[i:i+320*3] for i in range(at, at+32*1440, 1440))
        if name.count(b'\xff\xff\xff') > 0:
            labels.add(name)
    return len(labels)


def _switch(rgb, y, enabled):
    # PR1.3 Blanco thumb centres. Check both the thumb and the rail.
    def pixel(x):
        at = 3*(480*y+x)
        return rgb[at:at+3]
    return ((pixel(442) == b'\xff'*3 and pixel(419)[2] > 140 and pixel(419)[0] < 80)
            if enabled else (pixel(419) == b'\xff'*3 and max(pixel(442)) < 85))


def _screens(frames):
    icons = {name: indicator(rgb) for name, rgb in frames.items()}
    require(set(frames) == set(SHOTS), 'incomplete WLAN views')
    for name in ('main', 'internet', 'saved', 'editor', 'advanced', 'dns', 'auto', 'stored',
                 'ready', 'back'):
        require(icons[name], 'missing original WLAN status indicator in '+name)
    # The translucent menu and input method can differ by one level on
    # alpha edges. Compare every channel to an independently verified
    # opaque rendering from the same capture. Keep both endpoints exact.
    def overlay(a, b):
        return all(abs(p-q) <= 1 for p, q in zip(a, b, strict=True))

    x = icons['main'][1]
    require(overlay(_tile(frames['new'], x, 5, 20), _tile(frames['main'], x, 5, 20)),
            'missing indicator with the original input method')
    connected_rows = (148, *range(294, 823, 80))
    tiles = [_tile(frames[k], 16, y-32, 64) for k in ('scan', 'list', 'refresh')
             for y in (range(206, 823, 80) if k == 'list' else connected_rows)]
    references = [tile for tile in tiles if sha(tile) in NETWORKS.values()]
    require(any(overlay(_tile(frames['status'], 16, 230, 64), tile) for tile in references),
            'missing network indicator in the status menu')
    # The offline status glyph stays visible while WLAN is disconnected.
    require(not icons['down'] and _square(frames['main'], 39, 5, 20) ==
            _square(frames['down'], 39, 5, 20) == _square(frames['back'], 39, 5, 20)
            and _square(frames['down'], icons['main'][1], 5, 20) == sha(bytes(20*20*3)),
            'unexpected status bar during disconnection')
    require(_switch(frames['editor'], 292, False) and _switch(frames['auto'], 292, True) and
            _switch(frames['advanced'], 446, True) and _switch(frames['dns'], 446, False),
            'missing auto-use or DNS control transition')
    require(_switch(frames['down'], 290, True) and _switch(frames['off'], 290, False) and
            _switch(frames['on'], 290, True) and not any(icons[k] for k in ('off', 'on', 'list', 'chosen')),
            'missing original WLAN switch or offline state')
    others = _networks(frames['scan'], 294)
    available = _networks(frames['list'], 206)
    refreshed = _networks(frames['refresh'], 294)
    require(others >= 2 and available >= 2 and refreshed >= 2 and icons['final'],
            'missing original status menu or nearby protected WLANs')
    return dict(connected=icons['main'], reconnected=icons['back'], nearby_protected=others,
                listed_protected=available, refreshed_protected=refreshed, frames=len(frames))


def _receipts(text):
    require(text.count('\nWCN_UI ready=1\n') == 1 and '\nCONTACT ' not in text,
            'non-exclusive WLAN replay')
    order = re.findall(r'^WCN_UI modules=(\d+)$', text, re.M)
    require(order == list(map(str, range(len(SHOTS)))), 'out-of-order WLAN application checks')
    checks = re.findall(r'^WCN_UI context=(\d+) value=(\d+)$', text, re.M)
    # System.WlanEnabled, the original dialog owner and Internet.NetworkState
    # are independent of the pixels and the kernel association.
    expected = [(str(SHOTS.index(name)), value) for name, value in (
        ('main', '61'), ('down', '58'), ('back', '61'))]
    require(checks == expected and text.count('\nWCN_UI ') == 1+len(checks)+2*len(SHOTS),
            'unexpected WLAN UI context or receipts')
    _services(text)
    require(text.index('\nWCN_STA target=2 ') < text.index('\nWCN_CHANGE left=1\n')
            < text.index('\nWCN_UI modules='+str(SHOTS.index('down'))+'\n')
            < text.index('\nWCN_CHANGE target=1 ') < text.index('\nWCN_UI modules='+str(SHOTS.index('back'))+'\n'),
            'out-of-order link change and settings capture')


def check_frames(session, text, *, bilinear=False):
    from verify import reverse_rgb

    records = re.findall(r'^WCN_UI frame=(\d+) bytes=(\d+)$', text, re.M)
    checksums = json.loads((session/'frames.json').read_bytes())
    require(len(records) == len(checksums) == len(SHOTS) and
            set(session.glob('*.png')) == {session/f'frame-{i:02}.png' for i in range(len(records))},
            'incomplete WLAN settings capture set')
    _receipts(text)
    frames = {}
    for i, (index, size) in enumerate(records):
        blob = (session/f'frame-{i:02}.png').read_bytes()
        require(str(i) == index and int(size) == len(blob) and checksums.get(index) == sha(blob),
                'bad WLAN settings receipt')
        frames[SHOTS[i]] = reverse_rgb(blob, bilinear=bilinear)
    return _screens(frames)


def reconnect(text, samples):
    """Require two sustained leases, an actual link loss and a fresh kernel match."""
    changes = re.findall(r'^WCN_CHANGE (.*)$', text, re.M)
    require(len(changes) == 2 and changes[0] == 'left=1' and
            re.fullmatch(r'target=1 band=[25]', changes[1]), 'incomplete Settings handoff')
    left = text.index('\nWCN_CHANGE left=1\n')
    back = text.index('\nWCN_CHANGE target=1 band=')
    require(text.index('\nWCN_STA target=2 band=') < left < back, 'early Settings handoff')
    activations = re.findall(r'^EXIT wcn-(security|reactivate)=(.*)$', text, re.M)
    require(activations == [('security', '0'), ('reactivate', '0')] and
            text.index('\nWCN_STA target=2 ') < text.index('\nEXIT wcn-security=0\n') < text.index('\nEXIT wcn-reactivate=0\n') < back,
            'missing original security service reactivation')
    first = [int(t) for state, t in samples if state == 'lease']
    require(first, 'no original lease')
    start = next(i for i, (_, t) in enumerate(samples) if int(t) == first[0])
    end = next((i for i in range(start, len(samples)) if samples[i][0] != 'lease'), len(samples))
    renewed = next((i for i in range(end, len(samples)) if samples[i][0] == 'lease'), len(samples))
    require(end < renewed < len(samples) and any(s in ('up', 'idle') for s, _ in samples[end:renewed])
            and all(s == 'lease' for s, _ in samples[renewed:]), 'missing distinct link and lease intervals')
    before = [int(t) for _, t in samples[start:end]]
    after = [int(t) for _, t in samples[renewed:]]
    require(before[-1]-before[0] >= 60000 and after[-1]-after[0] >= 60000 and
            re.search(r'^WCN_LINK state=(?:up|idle) ms=\d+$', text[left:back], re.M) and
            '\nWCN_LINK state=lease ms=' in text[back:], 'unconfirmed disconnection or short second lease')
    return before, dict(rejoined=True, rejoin_band_ghz='5' if changes[1].endswith('5') else '2.4',
                        rejoined_samples=len(after), rejoined_ms=after[-1]-after[0])
