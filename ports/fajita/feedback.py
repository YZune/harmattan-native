"""PR1.3 MeeGo Touch, notification policy and TouchSense inputs."""
import json
from pathlib import Path
import re
import stat

from core.pr13 import audio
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
WAKEUP = '/'+MFD+'libmeegofeedback-wakeup.so'
PARAM = 'etc/immvibed/pparam_Maemo'
LINKS = {
    PARAM: PARAM+'_RM-696.so',
    MFD+'non-threaded-backends/01-libmeegofeedback-vibra.so': MFD+'libmeegofeedback-vibra.so',
    MFD+'sources/libmeegofeedback-reactionmap.so': MFD+'libmeegofeedback-reactionmap.so',
}
MODULE = 'fajita_vibra.ko'


AUDIO_CLIENTS = {
    'Notification'+role: ('usr/bin/ngfd', 'libngfd_'+role.lower()+'.so')
    for role in ('Gst', 'Tonegen', 'StreamRestore', 'CallState', 'Mce')
}


def install_driver(tree, panel, hardware):
    path = panel.with_name(MODULE)
    require(path.is_file(), 'missing '+MODULE+' next to the panel driver, run build_linux739.py')
    data = path.read_bytes()
    pin = hardware['vibra']
    require(sha(data) == pin['sha256'] and len(data) == pin['size'], 'wrong SPMI haptics module')
    tree.file(MODULE, data, 0o600)


def select(retail, tree, panel, hardware, *, sound=False):
    install_driver(tree, panel, hardware)
    if sound:
        for name in audio.PLUGINS | audio.SOUNDS:
            retail.include('/'+name, executable=name.startswith('usr/lib/'))
    for name, pin in PINS.items():
        retail.include(pin['source'], name+'.original' if name == CONFIG else name,
                       executable=name.startswith(('usr/lib/', 'lib/', 'usr/sbin/', 'usr/bin/')))


def offline(data):
    # Keep the original event matches, filters, resource and profile policy.
    # Do not start the call, tone, backlight or audio sinks for haptics.
    require(sha(data) == PINS[CONFIG]['sha256'], 'changed ngfd configuration')
    header = b'[general]\nplugins = dbus;transform;resource;profile;immvibe\nsink-order = immvibe\n\n'
    return header + data[data.index(b'[keytypes]'):]


def install(tree, *, sound=False):
    for path, target in LINKS.items():
        tree.link(path, '/'+target)
    original = tree.resolve(CONFIG+'.original')
    tree.file(CONFIG, original if sound else offline(original))


def verify_waves(bank):
    """Check the dimensions, polarity and scale assumed by vibra_wave.h."""
    require(len(bank) == 32 * 612, 'truncated TouchSense wave bank')
    density = [int.from_bytes(bank[i:i+306]).bit_count() for i in range(0, len(bank), 306)]
    delta = [a-b for a, b in zip(density[::2], density[1::2])]
    require(delta[0] == 0 and all(a < b for a, b in zip(delta[:29], delta[1:30])) and
            delta[29] == 1558 and min(delta) == -1558 and max(delta[30:]) < 0,
            'unexpected TouchSense amplitude or brake')


def enabled(meta):
    return meta.get('feedback') is True or meta.get('probe') == 'feedback' or meta.get('feedback_test') is True


def verify(tree, meta):
    import upstart
    active = enabled(meta)
    sound = active and upstart.supervised_audio(meta)
    import overlay_boot
    if overlay_boot.compact(meta):
        require(active and sound and MODULE in tree.rows and
                all(path in tree.resolve('init') for path in (b'/fajita_vibra.ko', b'/dev/input/vibra',
                    b'/dev/input/ts', b'/usr/sbin/immvibed', b'/usr/bin/meegofeedbackd', b'/usr/bin/ngfd')),
                'incomplete OverlayFS feedback path')
        return
    for name, digest in (audio.PLUGINS | audio.SOUNDS).items():
        require((name in tree.rows) == sound and (not sound or
                (meta['sources'].get(name) == dict(source='/'+name, sha256=digest) and
                 sha(tree.resolve(name)) == digest)), 'wrong notification audio input '+name)
    replay = meta.get('probe') == 'feedback'
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    paths = (MODULE, CONFIG+'.original', *LINKS, *PINS)
    require(all((name in tree.rows) == active for name in paths) and
            ('bin/ngf-check' in tree.rows) == replay and (b'VIBRA manual ' in init) == ('feedback_test' in meta) and
            (b'/bin/ngf-check' in init) == replay and (b'/run/ui-vibra-' in bridge) == replay,
            'feedback components do not match the desktop or diagnostic mode')
    if not active:
        return
    if replay:
        observer = tree.resolve('bin/ngf-check')
        require(all(token in observer for token in (b'ngf_client_play_event', b'libngf0-0.1.so.0',
                                                     b'warning_tacticon', b'ngf_client_set_callback')) and
                (b'warning_snd' in observer) == sound and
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
    extra = audio.PLUGINS if sound else {}
    for prefix in (MFD, 'etc/immvibed/', 'etc/meegofeedbackd/', 'usr/lib/ngf/', 'usr/share/ngfd/'):
        files = {p for p, e in tree.rows.items() if p.startswith(prefix) and not stat.S_ISDIR(e.mode)}
        expected = {p for p in (*PINS, *LINKS, *extra, CONFIG+'.original') if p.startswith(prefix)}
        require(files == expected, 'unexpected files in '+prefix)
    original = tree.resolve(CONFIG+'.original')
    require(tree.resolve(CONFIG) == (original if sound else offline(original)) and
            all(path in init for path in (b'/fajita_vibra.ko', b'/dev/input/vibra',
                b'/dev/input/ts', b'/usr/sbin/immvibed', b'/usr/bin/meegofeedbackd', b'/usr/bin/ngfd')),
            'incomplete PR1.3 feedback path')


def notification_frames(text):
    """Require a separate speaker drain after the haptic-only notification."""
    start = text.find('VIBRA notification ')
    end = text.find('VIBRA note ')
    require(0 < start < end and re.findall(r'^EXIT ngf-sound=(.*)$', text, re.M) == ['0'] and
            start < text.find('EXIT ngf-sound=0') < end, 'missing public NGF sound acknowledgement')
    def drains(chunk):
        return [(int(n), int(i)) for n, i in
                re.findall(r'^AUDIO pcm=2 rate=48000 frames=(\d+) drained=(\d+)$', chunk, re.M)]
    before, during = drains(text[:start]), drains(text[start:end])
    require(before and len(during) == 1 and during[0][1] == before[-1][1]+1 and
            during[0][0] > before[-1][0] and
            re.findall(r'^AUDIO gaps=(.*)$', text[start:end], re.M) == ['0 interrupted=0'],
            'missing or interrupted notification mix')
    return during[0][0]-before[-1][0]


def check_runtime(text, *, manual=False, desktop=False, upstart_owner=None, sound=False, overlay=False):
    from retail_ui import client_owners, KEYBOARD_CLIENTS
    import sysuid

    require(not (manual and desktop), 'ambiguous haptics mode')
    replay = not (manual or desktop)
    roles = CLIENTS | {'Policy': sysuid.CLIENTS['Policy']}
    if overlay:
        require(upstart_owner is not None, 'missing overlay TouchSense owner')
        roles['FeedbackWakeup'] = (CLIENTS['Feedback'][0], WAKEUP)
    if sound:
        roles.update(AUDIO_CLIENTS)
    if sound and replay:
        roles.update(NotificationWave=('usr/bin/ngfd', 'libgstwavparse.so'),
                     NotificationPulse=('usr/bin/ngfd', 'libgstpulse.so'))
    if replay:
        roles.update(Keyboard=KEYBOARD_CLIENTS['Keyboard'],
                     KeyboardFeedback=('usr/bin/meego-im-uiserver', 'libmeegofeedback.so.0'))
    client_owners(text, roles, overlay=overlay)
    require(re.findall(r'^module /fajita_vibra\.ko (.*)$', text, re.M) == ['loaded'] and
            re.findall(r'^FEEDBACK (.*)$', text, re.M) == ['request=1 reply=1 player=1 maps=1'] and
            not re.search(r'^EXIT (?:immvibed|ngfd|meegofeedbackd|ohmd)=', text, re.M) and
            re.findall(r'^EXIT ngf-check=(.*)$', text, re.M) == (['0'] if replay else []),
            'missing feedback driver, daemon, endpoint or NGF acknowledgement')
    pid = re.search(r'^OWNER TouchSense pid=(\d+) ', text, re.M)[1]
    if upstart_owner is not None:
        # The driver exports current->tgid in the initial namespace. Both
        # snapshots and initctl have already authenticated this same job.
        outer, inner = upstart_owner
        require((replay or desktop) and outer > 1 and outer != inner and inner == int(pid),
                'wrong TouchSense PID namespace')
        pid = str(outer)
    rows = re.findall(r'^VIBRA (.*)$', text, re.M)
    require(rows[:3] == ['preparing', 'evdev=1', 'device=1'] and
            text.index('VIBRA preparing') < text.index('module /fajita_vibra.ko loaded') <
            text.index('VIBRA evdev=1'), 'incomplete haptics setup')
    rows = rows[3:]
    phases = ('initial', 'unlocked', 'notification', 'note', 'text', 'final')
    if desktop:
        phases = ('initial', 'final')
    elif manual:
        require(3 <= len(rows) <= 14, 'missing or excessive manual feedback reports')
        phases = ('initial',) + ('manual',) * (len(rows)-2) + ('final',)
    require(len(rows) == len(phases), 'incomplete haptics probe')
    counts = {}
    previous = dict(requests=0, starts=0, full=0, expired=0, drive_us=0, step_us=0, busy_stop=0, drained=0)
    play_clear = peak = 0
    for phase, row in zip(phases, rows):
        fault = re.search(r' errors=[1-9]\d* (failed=(?:write-vmax|enable|play|disable|read-mode|read-enable|read-play|'
                          r'pre-status|pre-enable|pre-play|armed-status|brake-status|idle-status|irq-status|'
                          r'read-debounce|read-limit|read-brake|'
                          r'read-status|read-vmax) rc=-?\d+ target=\d+ observed=-?\d+ '
                          r'(?:status=-?\d+ )?shutdown=-?\d+)$', row)
        if fault:
            raise ValueError('haptics driver fault at '+phase+' '+fault[1])
        match = re.fullmatch(rf'{phase} pid={pid} slots=32 requests=(\d+) starts=(\d+) stops=(\d+) '
                             r'full=(\d+) expired=(\d+) drive_us=(\d+) step_us=(\d+) '
                             r'busy_stop=(\d+) drained=(\d+) play_clear=(\d+) peak=(\d+) active=0 errors=0', row)
        require(match, 'wrong driver owner, wave bank or motor state at '+phase)
        nr, on, off, full, expired, drive, steps, busy, drained, clear, level = map(int, match.groups())
        current = dict(requests=nr, starts=on, full=full, expired=expired, drive_us=drive, step_us=steps,
                       busy_stop=busy, drained=drained)
        delta = {k: current[k]-previous[k] for k in previous}
        require(on == off and 0 <= clear-play_clear <= delta['starts'] <= delta['requests'] and
                peak <= level <= 18 and bool(on) == bool(level), 'invalid haptics counters at '+phase)
        require(0 <= delta['full'] <= delta['requests'] and 0 <= delta['expired'] <= delta['requests'] and
                0 <= delta['drained'] <= delta['busy_stop'] <= delta['starts'] and
                0 <= delta['drive_us'] <= delta['step_us'] <= level*delta['drive_us'] and
                bool(delta['drive_us']) == bool(delta['starts']), 'invalid haptics intervals at '+phase)
        previous, play_clear, peak = current, clear, level
        counts[phase] = current
    result = dict(previous, play_clear=play_clear, peak=peak)
    if desktop:
        return result
    if manual:
        require(counts['manual']['starts'] > counts['initial']['starts'], 'no actuator readback during manual use')
        return result
    if sound:
        result['notification_frames'] = notification_frames(text)
    for name, start, end in [('notification', 'unlocked', 'notification'), ('keyboard', 'note', 'text')]:
        interval = {k: counts[end][k]-counts[start][k] for k in previous}
        result[name] = interval.pop('starts')
        result[name+'_drive'] = interval
    require(result['notification'] >= 1 and result['keyboard'] >= 4, 'missing notification or keyboard motor readback')
    return result
