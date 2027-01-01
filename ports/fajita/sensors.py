"""Fajita's sensor DSP and PR1.3 RM-696 input and APDS interfaces."""
import hashlib
import json
from pathlib import Path
import re
import stat

from image import require, sha
from packages import payload

START_SECONDS = 18
FW = 'lib/firmware/qcom/sdm845/oneplus6/'
ROOT = 'lib/firmware/ssc/'
SOURCE = 'usr/share/qcom/sdm845/OnePlus/oneplus6/'
HEADERS = ('glib-dev', 'libssc-dev')
MODULE = 'modules/fastrpc.ko'
DRIVERS = {f'modules/fajita_{key}.ko': key for key in ('apds', 'accel')}
MODULES = ''.join(f'/{name}\n' for name in (MODULE, *DRIVERS)).encode()
PROGRAM = 'usr/sbin/sensord'
SERVICE = 'com.nokia.SensorService'
CLIENTS = {
    'SensorService': (PROGRAM, 'libsensorfw.so.1'),
    'SensorALS': (PROGRAM, '/usr/lib/sensord/libalssensor.so'),
    'SensorLightDevice': (PROGRAM, '/usr/lib/sensord/libalsadaptor.so'),
    'SensorPS': (PROGRAM, '/usr/lib/sensord/libproximitysensor.so'),
    'SensorProxDevice': (PROGRAM, '/usr/lib/sensord/libproximityadaptor.so'),
    'SensorAccelDevice': (PROGRAM, '/usr/lib/sensord/libaccelerometeradaptor.so'),
    'SensorAlign': (PROGRAM, '/usr/lib/sensord/libcoordinatealignfilter.so'),
    'SensorAccelChain': (PROGRAM, '/usr/lib/sensord/libaccelerometerchain.so'),
    'SensorAccel': (PROGRAM, '/usr/lib/sensord/libaccelerometersensor.so'),
    'SensorInterpreter': (PROGRAM, '/usr/lib/sensord/liborientationinterpreter.so'),
    'SensorPoseChain': (PROGRAM, '/usr/lib/sensord/liborientationchain.so'),
    'SensorPose': (PROGRAM, '/usr/lib/sensord/liborientationsensor.so'),
    'SensorContext': (PROGRAM, '/usr/lib/sensord/libcontextsensor.so'),
}
PROVIDER = 'usr/share/contextkit/providers/'+SERVICE+'.context'
PINS = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['sensor_service']
LATE = {k: dict(size=v['size'], sha256=v['sha256']) for k, v in PINS.items()
        if k.startswith(('lib/', 'usr/lib/', 'usr/sbin/'))}
LIBS = {
    'libssc': 'libssc.so.1',
    'libqmi': 'libqmi-glib.so.5.11.0',
    'libmbim': 'libmbim-glib.so.4.9.0',
    'libqrtr-glib': 'libqrtr-glib.so.0.0.0',
    'protobuf-c': 'libprotobuf-c.so.1.0.0',
    'glib': 'libgio-2.0.so.0.8600.5 libglib-2.0.so.0.8600.5 libgmodule-2.0.so.0.8600.5 libgobject-2.0.so.0.8600.5',
    'libmount': 'libmount.so.1.1.0',
    'libblkid': 'libblkid.so.1.1.0',
    'libeconf': 'libeconf.so.0.8.3',
    'pcre2': 'libpcre2-8.so.0.16.1',
}


def files():
    libs = {pkg: {'usr/lib/'+name: 'xl/lib/'+re.sub(r'(\.so\.\d+)\..*', r'\1', name)
                  for name in names.split()} for pkg, names in LIBS.items()}
    libs['hexagonrpcd'] = {'usr/bin/hexagonrpcd': 'bin/hexagonrpcd',
                           'usr/lib/libhexagonrpc.so.0.4': 'xl/lib/libhexagonrpc.so.0.4'}
    libs['firmware-oneplus-sdm845'] = {FW+n: FW+n for n in ('slpi.mbn', 'slpir.jsn', 'slpius.jsn')}
    return libs


def registry(tree):
    # Hash the complete set including the empty settings file, paths and lengths.
    digest = hashlib.sha256()
    for name, item in sorted(tree.rows.items()):
        if not name.startswith(ROOT) or stat.S_ISDIR(item.mode):
            continue
        require(item.mode == stat.S_IFREG | 0o644, 'bad sensor registry entry')
        digest.update(name.encode('ascii')+b'\0'+len(item.data).to_bytes(4, 'big')+item.data)
    return digest.hexdigest()


def prepare(tree, cache, pins, scratch):
    for pkg in HEADERS:
        with payload(cache/(pkg+'.apk'), pins['packages'][pkg+'.apk']) as archive:
            for item in archive:
                if item.isfile() and item.name.endswith('.h') and item.name.startswith(
                        ('usr/include/glib-2.0/', 'usr/lib/glib-2.0/include/', 'usr/include/libssc/')):
                    archive.extract(item, path=scratch/'ssc', filter='data')
    name = 'firmware-oneplus-sdm845.apk'
    with payload(cache/name, pins['packages'][name]) as archive:
        for item in archive:
            relative = item.name.removeprefix(SOURCE)
            if item.isfile() and relative != item.name and (relative == 'sensors/sns_reg.conf' or
                    relative.startswith(('sensors/config/', 'sensors/registry/'))):
                tree.file(ROOT+relative, archive.extractfile(item).read())
    require(registry(tree) == pins['registry'], 'wrong SLPI board configuration')


PACK = sorted({MODULE, *DRIVERS} | {dest for mappings in files().values() for dest in mappings.values()})


def install_drivers(tree, panel, hardware):
    for name, key in DRIVERS.items():
        path = panel.with_name(Path(name).name)
        require(path.is_file(), 'missing '+path.name+' next to the panel driver, run build_linux739.py')
        data = path.read_bytes()
        require(sha(data) == hardware[key]['sha256'], 'rebuild '+key+' with build_linux739.py')
        tree.file(name, data, 0o600)


def select(retail, tree, panel, hardware):
    install_drivers(tree, panel, hardware)
    for name, pin in PINS.items():
        retail.include(pin['source'], name+'.original' if name == PROVIDER else name,
                       executable=not name.startswith(('etc/', 'usr/share/')))


def provider(data):
    # The heading bin needs a magnetometer. All other bins use APDS or acceleration.
    return b''.join(line for line in data.splitlines(keepends=True)
                    if b'name="Location.Heading"' not in line)


def install(tree):
    tree.file(PROVIDER, provider(tree.resolve(PROVIDER+'.original')))


def verify(tree, meta, late):
    import overlay_boot
    if not overlay_boot.compact(meta):
        for name, pin in PINS.items():
            key = name+'.original' if name == PROVIDER else name
            data = late[key] if key in late else tree.resolve(key)
            require(meta['sources'].get(key) == dict(source=pin['source'], sha256=pin['sha256']) and
                    len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed sensor service '+name)
        require(tree.resolve(PROVIDER) == provider(tree.resolve(PROVIDER+'.original')),
                'wrong sensor context provider')
        for directory in ('etc/sensorfw/', 'usr/lib/sensord/', 'usr/lib/qt4/plugins/sensors/'):
            names = {p for p, row in tree.rows.items() if p.startswith(directory) and not stat.S_ISDIR(row.mode)}
            require(names | {p for p in late if p.startswith(directory)} ==
                    {p for p in PINS if p.startswith(directory)}, 'unexpected sensor inputs under '+directory)
    transport = tree.resolve('bin/hardware')
    reader = tree.resolve('bin/ssc-reader')
    client = tree.resolve('bin/sensor-check')
    init = tree.resolve('init')
    require(all(x in transport for x in (b'/dev/apds990x0', b'/dev/fastrpc-sdsp', b'/bin/hexagonrpcd',
                                         b'/bin/ssc-reader', b'/lib/firmware/ssc', b'/dev/fajita-accel',
                                         b'/sys/class/input/input%d/poll')) and
            all(x in reader for x in (b'libssc.so.1', b'ssc_sensor_accelerometer_open_sync',
                                       b'ssc_sensor_light_open_sync', b'ssc_sensor_proximity_open_sync')) and
            b'Screen.TopEdge' not in tree.resolve('bin/power-context') and
            b'/dev/apds990x0' not in tree.resolve('usr/lib/libfajita-mode-input.so') and
            b'/usr/sbin/sensord' in init and b'-fixed-orientation' not in init and
            b'SENSOR held=' in init and b'SENSOR held=' in client and
            all(x in client for x in (b'libQtSensors.so.1', b'meego.accelerometer', b'meego.orientationsensor',
                                       b'/dev/input/fajita-accel', b'Screen.TopEdge', b'Position.IsFlat',
                                       b'Screen.IsCovered', b'/Screen/Desktop/OrientationAngle',
                                       b'/Screen/CurrentWindow/OrientationAngle')),
            'missing sensor path')


def measurements(text):
    """On-change channels may stay steady for the entire capture."""
    samples = re.findall(r'^DSP ssc (.*)$', text, re.M)
    require(samples, 'missing SSC samples')
    previous = (0, 0, 0, 0)
    for line in samples:
        match = re.fullmatch(r'light=(\d+) changes=(\d+) proximity=(\d+) edges=(\d+)', line)
        require(match, 'invalid sensor counters')
        values = tuple(map(int, match.groups()))
        light, changes, prox, edges = values
        dl, dc, dp, de = (b-a for a, b in zip(previous, values))
        require(0 <= changes < light and 0 <= edges < prox and
                0 <= dc <= dl and 0 <= de <= dp, 'inconsistent sensor counters')
        previous = values
    return dict(light=light, changes=changes, proximity=prox, edges=edges)


POSES = ('', 'TopUp', 'TopDown', 'LeftUp', 'RightUp', 'FaceUp', 'FaceDown')
EDGES = ('', 'left', 'right', 'bottom', 'top')


def orientation(text):
    samples = 0
    for line in re.findall(r'^DSP accel (.*)$', text, re.M):
        count = re.fullmatch(r'samples=(\d+)', line)
        require(count and samples < int(count[1]), 'invalid SSC acceleration counter')
        samples = int(count[1])
    totals = re.findall(r'^SENSOR accel=(.*)$', text, re.M)
    proof = len(totals) == 1 and re.fullmatch(r'(\d+) turns=(\d+) sides=(\d+) stability=([01])', totals[0])
    require(samples >= 2 and proof, 'missing accelerometer observation')
    matches, turns, sides, stability = map(int, proof.groups())
    require(matches >= 2 and max(turns, sides) < matches, 'inconsistent accelerometer observations')
    angles = re.findall(r'^SENSOR desktop=(.*)$', text, re.M)
    pair = len(angles) == 1 and re.fullmatch(r'(0|90|180|270) window=(0|90|180|270)', angles[0])
    require(pair, 'missing compositor orientation')
    history = []
    aligned = False
    changed = rotated = held = 0
    for kind, line in re.findall(r'^SENSOR (pose|held)=(.*)$', text, re.M):
        if kind == 'held':
            row = re.fullmatch(r'([1-4]) side=([1-4]) age=(\d+) mg=(-?\d+),(-?\d+),(-?\d+)', line)
            require(row and history and 'held_mg' not in history[-1] and changed + rotated < 32,
                    'missing or duplicate held pose')
            pose, side, age, x, y, z = map(int, row.groups())
            prior = history[-1]
            require(250 <= age <= 90000 and prior['pose'] == POSES[pose] and prior['edge'] == EDGES[side]
                    and pose == side and (y, -y, -x, x)[pose-1] >= 800 and x*x + y*y + z*z <= 1250**2,
                    'unmatched held acceleration or orientation')
            prior.update(held_mg=[x, y, z], held_ms=age)
            held += 1
            aligned = True
            continue
        row = re.fullmatch(r'([1-6]) side=([1-4]) flat=([01]) covered=([01]) mg=(-?\d+),(-?\d+),(-?\d+)', line)
        require(row and changed + rotated < 32, 'invalid orientation sample')
        pose, side, flat, covered, x, y, z = map(int, row.groups())
        require(max(abs(x), abs(y), abs(z)) <= 16000 and flat == (pose >= 5) and
                (not flat or covered == (pose == 6)), 'inconsistent screen context')
        # Context and the two Qt channels are asynchronous. Require at
        # least one physically consistent observation within PR1.3's range.
        # A flat phone retains its previous edge.
        upward = (y, -y, -x, x, z, -z)[pose-1]
        if 800**2 <= x*x + y*y + z*z <= 1250**2 and upward > 0 and (flat or side == pose):
            aligned = True
        if history:
            previous = history[-1]
            turn = previous['pose'] != POSES[pose]
            edge = previous['edge'] != EDGES[side]
            require(turn or edge, 'duplicate orientation transition')
            changed += turn
            rotated += edge
        history.append(dict(pose=POSES[pose], edge=EDGES[side], flat=bool(flat),
                            covered=bool(covered), mg=[x, y, z]))
    # The observer bounds its log even when the user keeps turning the phone.
    require(aligned, 'no aligned acceleration, orientation and screen context')
    require(len(history) + held <= matches and changed <= turns and rotated <= sides and
            (changed + rotated >= 32 or (changed, rotated) == (turns, sides)),
            'missing orientation transitions')
    return dict(samples=samples, matches=matches, turns=turns, sides=sides, stability=bool(stability),
                desktop=int(pair[1]), window=int(pair[2]), history=history)


def require_orientation_events(result, *, both_turns=False):
    # Check the physical exercise independently of a normal stationary boot.
    # TopUp is the native X server's left edge with PR1.3 orientation_offset=3.
    steps = [('TopUp', 'left', 1), ('RightUp', 'top', 0), ('TopUp', 'left', 1)]
    motion = result['orientation']
    if both_turns:
        # orientation() checked each held sample's signed axis and magnitude.
        # A mirrored sequence also contains a left turn, so check the order.
        held = [(s['pose'], s['edge']) for s in motion['history'] if 'held_mg' in s]
        expected = [(p, e) for p, e, _ in steps] + [('LeftUp', 'bottom'), ('TopUp', 'left')]
        require(held[:len(expected)] == expected and motion['turns'] >= 4 and motion['sides'] >= 4,
                'need held upright, left, upright, right and upright in that order')
    for sample in motion['history']:
        pose, edge, axis = steps[0]
        vector = sample.get('held_mg', sample['mg'])
        if (sample['pose'] == pose and sample['edge'] == edge and vector[axis] >= 800
                and sum(v*v for v in vector) <= 1250**2):
            steps.pop(0)
            if not steps:
                break
    require('observed' in result and motion['turns'] >= 2 and motion['sides'] >= 2 and not steps,
            'need upright, left turn and return in both Qt Mobility and ContextKit')


def check_runtime(text, *, lock_probe=False):
    from retail_ui import client_owners
    # A steady 0 lux may yield no timestamped event on the original
    # ALS channel. Keep the failure distinct from an unloaded plugin.
    require(not re.search(r'^SENSOR mismatch ', text, re.M), 'device, Qt sensor or ContextKit sample mismatch')
    client_owners(text, CLIENTS)
    require(re.findall(r'^DRIVER group=sensors(.*)$', text, re.M) == [' count=3 errno=0'] and
            set(re.findall(r'^DSP slpi(.*)$', text, re.M)) == {'=1 rpc=1 reader=1'} and
            not re.search(r'^EXIT sensord=', text, re.M), 'sensor driver or service unavailable')
    counts = measurements(text)
    ready = re.findall(r'^SENSOR ready=(.*)$', text, re.M)
    warmup = len(ready) == 1 and re.fullmatch(r'1 wait=(\d+)', ready[0])
    require(warmup and int(warmup[1]) <= START_SECONDS*1000 and
            re.findall(r'^EXIT sensor-check=(.*)$', text, re.M) == ['0'], 'missing initial sensor read')
    clients = re.findall(r'^SENSOR client=(.*)$', text, re.M)
    row = len(clients) == 1 and re.fullmatch(r'meego lux=(\d+) near=([01]) dark=([01]) bright=([01])', clients[0])
    require(row, 'missing Qt sensor client')
    lux, near, dark, bright = map(int, row.groups())
    require(lux <= 1000000 and dark == (lux < 10) and bright == (lux > 290), 'unexpected ALS context')
    result = dict(ssc=counts, orientation=orientation(text), wait_ms=int(warmup[1]), lux=lux, near=bool(near),
                  dark=bool(dark), bright=bool(bright))
    observed = re.findall(r'^SENSOR observed (.*)$', text, re.M)
    if observed or lock_probe:
        proof = len(observed) == 1 and re.fullmatch(r'changes=(\d+) edges=(\d+)', observed[0])
        require(proof, 'incomplete Qt sensor observation')
        changes, edges = map(int, proof.groups())
        require(changes <= counts['changes'] and edges <= counts['edges'], 'unmatched Qt sensor events')
        result['observed'] = dict(changes=changes, edges=edges)
    return result


def require_events(result):
    observed = result.get('observed', {})
    require(observed.get('changes', 0) > 0 and observed.get('edges', 0) >= 2,
            'need a light change and proximity transitions in both directions at the Qt client')
