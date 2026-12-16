"""PR1.3 MeeGo Touch, notification policy and TouchSense inputs."""
import json
from pathlib import Path
import re
import stat

from image import require, sha

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
PINS = _LOCK['feedback_service']
SHARED = _LOCK['feedback_clients']
SERVICE = 'com.nokia.NonGraphicFeedback1'
BACKEND = SERVICE+'.Backend'
ROUTES = {SERVICE: 'Policy', BACKEND: 'Notification'}
CLIENTS = {
    'NotificationPolicy': ('usr/sbin/ohmd', 'libohm_notification.so'),
    'VibraPolicy': ('usr/sbin/ohmd', 'libohm_vibra.so'),
    'PolicyImmVibe': ('usr/sbin/ohmd', 'libimmvibe.so.0'),
    'Notification': ('usr/bin/ngfd', 'libngfd_dbus.so'),
    'NotificationTransform': ('usr/bin/ngfd', 'libngfd_transform.so'),
    'NotificationProfile': ('usr/bin/ngfd', 'libngfd_profile.so'),
    'NotificationResource': ('usr/bin/ngfd', 'libngfd_resource.so'),
    'NotificationVibra': ('usr/bin/ngfd', 'libngfd_immvibe.so'),
    'NotificationImmVibe': ('usr/bin/ngfd', 'libimmvibe.so.0'),
    'TouchSense': ('usr/sbin/immvibed', 'pparam_Maemo_RM-696.so'),
    'Feedback': ('usr/bin/meegofeedbackd', 'libmeegofeedback-vibra.so'),
    'FeedbackImmVibe': ('usr/bin/meegofeedbackd', 'libimmvibe.so.0'),
    'ReactionMap': ('usr/bin/meegofeedbackd', 'libmeegofeedback-reactionmap.so'),
}
CONFIG = 'usr/share/ngfd/ngfd.ini'
MFD = 'usr/lib/meegofeedbackd/'
PARAM = 'etc/immvibed/pparam_Maemo'
LINKS = {
    PARAM: PARAM+'_RM-696.so',
    MFD+'non-threaded-backends/01-libmeegofeedback-vibra.so': MFD+'libmeegofeedback-vibra.so',
    MFD+'sources/libmeegofeedback-reactionmap.so': MFD+'libmeegofeedback-reactionmap.so',
}
MODULE = 'fajita_vibra.ko'


def select(retail, tree, panel, hardware):
    path = panel.with_name(MODULE)
    require(path.is_file(), 'missing '+MODULE+' next to the panel driver, run build_panel.py')
    data = path.read_bytes()
    pin = hardware['vibra']
    require(sha(data) == pin['sha256'] and len(data) == pin['size'], 'wrong SPMI haptics module')
    tree.file(MODULE, data, 0o600)
    for name, pin in PINS.items():
        retail.include(pin['source'], name+'.original' if name == CONFIG else name,
                       executable=name.startswith(('usr/lib/', 'lib/', 'usr/sbin/', 'usr/bin/')))


def offline(data):
    # Keep the original event matches, filters, resource and profile policy.
    # Do not start the call, tone, backlight or audio sinks for haptics.
    require(sha(data) == PINS[CONFIG]['sha256'], 'changed ngfd configuration')
    header = b'[general]\nplugins = dbus;transform;resource;profile;immvibe\nsink-order = immvibe\n\n'
    return header + data[data.index(b'[keytypes]'):]


def install(tree):
    for path, target in LINKS.items():
        tree.link(path, '/'+target)
    tree.file(CONFIG, offline(tree.resolve(CONFIG+'.original')))


def verify_waves(bank):
    """Check the dimensions, polarity and scale assumed by vibra_wave.h."""
    require(len(bank) == 32 * 612, 'truncated TouchSense wave bank')
    density = [int.from_bytes(bank[i:i+306]).bit_count() for i in range(0, len(bank), 306)]
    delta = [a-b for a, b in zip(density[::2], density[1::2])]
    require(delta[0] == 0 and all(a < b for a, b in zip(delta[:29], delta[1:30])) and
            delta[29] == 1558 and min(delta) == -1558 and max(delta[30:]) < 0,
            'unexpected TouchSense amplitude or brake')


def verify(tree, meta):
    enabled = meta.get('probe') == 'feedback'
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    paths = (MODULE, 'bin/ngf-check', CONFIG+'.original', *LINKS, *PINS)
    require(all((name in tree.rows) == enabled for name in paths) and
            (b'/bin/ngf-check' in init) == enabled and (b'/run/ui-vibra-' in bridge) == enabled,
            'feedback components outside the isolated probe or incomplete')
    if not enabled:
        return
    observer = tree.resolve('bin/ngf-check')
    require(all(token in observer for token in (b'ngf_client_play_event', b'libngf0-0.1.so.0',
                                                 b'warning_tacticon', b'ngf_client_set_callback')) and
            b'/dev/input' not in observer and BACKEND.encode() not in observer,
            'missing public notification client')
    for name, pin in (PINS | SHARED).items():
        key = name+'.original' if name == CONFIG else name
        data = tree.resolve(key)
        require(meta['sources'].get(key) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 feedback input '+name)
    # In the pinned ARM ELF the exported wave_forms array is at VA
    # 0x22298 in .data, file offset 0x12298. Keep the samples in the ELF.
    verify_waves(tree.resolve('usr/sbin/immvibed')[0x12298:0x12298+0x4c80])
    for path, target in LINKS.items():
        require(stat.S_ISLNK(tree.rows[path].mode) and tree.target(path) == target, 'wrong feedback link '+path)
    for prefix in (MFD, 'etc/immvibed/', 'etc/meegofeedbackd/', 'usr/lib/ngf/', 'usr/share/ngfd/'):
        files = {p for p, e in tree.rows.items() if p.startswith(prefix) and not stat.S_ISDIR(e.mode)}
        expected = {p for p in (*PINS, *LINKS, CONFIG+'.original') if p.startswith(prefix)}
        require(files == expected, 'unexpected files in '+prefix)
    require(tree.resolve(CONFIG) == offline(tree.resolve(CONFIG+'.original')) and
            all(path in init for path in (b'/fajita_vibra.ko', b'/dev/input/vibra',
                b'/dev/input/ts', b'/usr/sbin/immvibed', b'/usr/bin/meegofeedbackd', b'/usr/bin/ngfd')),
            'incomplete PR1.3 feedback path')


def check_runtime(text):
    from retail_ui import client_owners, KEYBOARD_CLIENTS
    import sysuid

    client_owners(text, CLIENTS | {'Policy': sysuid.CLIENTS['Policy'],
                                   'Keyboard': KEYBOARD_CLIENTS['Keyboard'],
                                   'KeyboardFeedback': ('usr/bin/meego-im-uiserver', 'libmeegofeedback.so.0')})
    require(re.findall(r'^module /fajita_vibra\.ko (.*)$', text, re.M) == ['loaded'] and
            re.findall(r'^FEEDBACK (.*)$', text, re.M) == ['request=1 reply=1 player=1 maps=1'] and
            not re.search(r'^EXIT (?:immvibed|ngfd|meegofeedbackd|ohmd)=', text, re.M) and
            re.findall(r'^EXIT ngf-check=(.*)$', text, re.M) == ['0'],
            'missing feedback driver, daemon, endpoint or NGF acknowledgement')
    pid = re.search(r'^OWNER TouchSense pid=(\d+) ', text, re.M)[1]
    rows = re.findall(r'^VIBRA (.*)$', text, re.M)
    phases = ('initial', 'unlocked', 'notification', 'note', 'text', 'final')
    require(rows[:2] == ['preparing', 'device=1'] and len(rows) == 2+len(phases),
            'incomplete haptics probe')
    counts = {}
    requests = starts = peak = 0
    for phase, row in zip(phases, rows[2:]):
        match = re.fullmatch(rf'{phase} pid={pid} slots=32 requests=(\d+) starts=(\d+) stops=(\d+) '
                             r'peak=(\d+) active=0 errors=0', row)
        require(match, 'wrong driver owner, wave bank or motor state at '+phase)
        nr, on, off, level = map(int, match.groups())
        require(on == off and on >= starts and nr-requests >= on-starts and
                peak <= level <= 18 and bool(on) == bool(level), 'invalid haptics counters at '+phase)
        requests, starts, peak = nr, on, level
        counts[phase] = on
    notification = counts['notification']-counts['unlocked']
    keyboard = counts['text']-counts['note']
    require(notification >= 1 and keyboard >= 4, 'missing notification or keyboard motor readback')
    return dict(requests=requests, starts=starts, notification=notification, keyboard=keyboard, peak=peak)
