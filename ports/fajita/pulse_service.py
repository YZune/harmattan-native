"""Original PR1.3 system sound server and the 6T speaker profile."""
import json
from pathlib import Path
import re
import stat

from image import require, sha

PINS = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['pulse_service']
LATE = {n: dict(size=v['size'], sha256=v['sha256']) for n, v in PINS.items()
        if n.startswith(('lib/', 'usr/bin/'))}
SERVER = 'usr/bin/pulseaudio'
PROFILE = 'etc/pulse/fajita.pa'
SPEAKER = 'etc/pulse/fajita/algs/mainvolume/speaker'
ROUTE = 'etc/pulse/fajita/modes/fajita/mainvolume'
REFERENCE = 'var/lib/pulse-nokia/algs/mainvolume/ihf'
ACCOUNT = b'pulse:x:1002:1002:PulseAudio:/var/run/pulse:/bin/false\n'
GROUP = b'pulse:x:1002:\npulse-access:x:1003:user\n'

# The RM-696 ALSA cards, telephony, RF and microphone paths do not exist
# here. The original clocked sink's output monitor feeds one PCM worker.
SCRIPT = (b'.fail\n'
          b'load-module module-null-sink sink_name=fajita format=s16le rate=48000 channels=2\n'
          b'set-default-sink fajita\n'
          b'load-module module-dbus-protocol access=local\n'
          b'load-module module-meego-parameters directory=/etc/pulse/fajita cache=true initial_mode=fajita\n'
          b'load-module module-meego-mainvolume.so\n'
          b'load-module module-match table=/etc/pulse/x-maemo-match.table key=application.name\n'
          b'load-module module-native-protocol-unix socket=/var/run/pulse/native '
          b'auth-anonymous=no auth-cookie-enabled=no auth-group=pulse-access\n')


def steps(reference):
    # The board has six bounded PCM gains including mute. Keep the unused
    # call table from the locked profile. The physical gain is applied once,
    # after the PR1.3 mixer, by speaker.h (step / 16).
    require(sha(reference) == PINS[REFERENCE]['sha256'], 'changed original main volume profile')
    return (reference.splitlines(keepends=True)[0] +
            b'x-maemo.mainvolume.media = "0:-30000,1:-2408,2:-1806,3:-1454,4:-1204,5:-1010"\n')


def select(retail):
    # The firmware executable has DT_NEEDED entries even for dormant
    # Bluetooth and ALSA modules. Make the exact closure visible in /lib.
    for name, pin in PINS.items():
        retail.include(pin['source'], name, executable=name in LATE)


def install(tree):
    tree.file(PROFILE, SCRIPT)
    tree.file(SPEAKER, steps(tree.resolve(REFERENCE)))
    # module-meego-parameters appends readlink() to the mode directory
    # before calling realpath(), even for absolute targets.
    tree.link(ROUTE, '/'+SPEAKER, relative=True)


def audio_accounts(data):
    return b''.join(row for row in data.splitlines(keepends=True)
                    if row.startswith((b'pulse:', b'pulse-access:')))


def verify(tree, meta, late):
    for name, pin in PINS.items():
        data = late[name] if name in LATE else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 audio input '+name)
    profile = {name for name, entry in tree.rows.items()
               if name.startswith('etc/pulse/') and not stat.S_ISDIR(entry.mode)}
    require(profile == {name for name in PINS if name.startswith('etc/pulse/')} | {PROFILE, SPEAKER, ROUTE} and
            tree.resolve(PROFILE) == SCRIPT and tree.resolve(SPEAKER) == steps(tree.resolve(REFERENCE)) and
            stat.S_ISLNK(tree.rows[ROUTE].mode) and tree.rows[ROUTE].data == b'../../algs/mainvolume/speaker' and
            audio_accounts(tree.resolve('etc/passwd')) == ACCOUNT and audio_accounts(tree.resolve('etc/group')) == GROUP,
            'unexpected 6T speaker profile')
    service = tree.resolve('bin/hardware')
    monitor = tree.resolve('bin/pulse-output')
    client = tree.resolve('bin/screen-service')
    require(all(k in service for k in (b'/usr/bin/pulseaudio', b'--system', b'--disallow-exit=yes',
                                       b'--disallow-module-loading=yes', b'/bin/pulse-output')) and
            b'/etc/pulse/fajita.pa' in service and 'bin/pulseaudio' not in tree.rows and
            not {b'/bin/pulseaudio', b'/run/music'} & set(service.split(b'\0')) and
            b'fajita.monitor' in monitor and b'pa_simple_read' in monitor and
            b'dbus_server_listen' not in client and b'StepsUpdated' in client and
            b'/var/run/pulse/dbus-socket' in client and b'ListenForSignal' in client,
            'missing original PulseAudio transport or duplicate volume service')


MODULES = {
    'SoundServer': 'libpulsecore-0.9.19.so',
    'MainVolume': 'module-meego-mainvolume.so',
    'SoundProfile': 'module-meego-parameters.so',
    'SoundBus': 'module-dbus-protocol.so',
    'SoundSink': 'module-null-sink.so',
    'SoundNative': 'module-native-protocol-unix.so',
    'SoundMatch': 'module-match.so',
}


def check_runtime(text):
    """Bind the PCM worker, private volume peer and system bus to one server."""
    records = re.findall(r'^AUDIO pr13=(.*)$', text, re.M)
    row = len(records) == 1 and re.fullmatch(r'([1-9]\d*) monitor=([1-9]\d*) worker=([1-9]\d*)', records[0])
    require(row and min(map(int, row.groups())) > 1 and len(set(row.groups())) == 3,
            'missing original sound server, mix reader or PCM worker')
    pid = row[1]
    require(re.findall(r'^PULSE (.*)$', text, re.M) == [f'peer={pid} steps=6 current=1'] and
            re.findall(r'^BUS system org\.pulseaudio\.Server (.*)$', text, re.M) == [f'pid={pid} other=0'] and
            re.findall(r'^AUDIO server=(.*)$', text, re.M) == ['1 fifo=1'] and
            re.findall(r'^AUDIO arm32=(.*)$', text, re.M) == ['0'] and
            not re.search(r'^(?:AUDIO (?:monitor_exit|direct|card|fifo)=|EXIT screen-service=(?!0$))', text, re.M),
            'wrong PulseAudio peer, gain table or playback path')
    for role, module in MODULES.items():
        require(re.findall(r'^PROCESS '+role+r' (.*)$', text, re.M) ==
                [f'/{SERVER} pid={pid} QtGui=0 {module}=1 emulation=0'] and
                re.findall(r'^OWNER '+role+r' (.*)$', text, re.M) == [f'pid={pid} uid=1002 gid=1002'],
                'unverified PulseAudio process or module '+role)
    return dict(pid=int(pid), steps=6, initial=1)
