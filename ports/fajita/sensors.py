"""Fajita's sensor DSP and the PR1.3 RM-696 light and proximity interface."""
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
APDS = 'modules/fajita_apds.ko'
MODULES = ('/'+MODULE+'\n/'+APDS+'\n').encode()
PROGRAM = 'usr/sbin/sensord'
SERVICE = 'com.nokia.SensorService'
CLIENTS = {
    'SensorService': (PROGRAM, 'libsensorfw.so.1'),
    'SensorALS': (PROGRAM, '/usr/lib/sensord/libalssensor.so'),
    'SensorLightDevice': (PROGRAM, '/usr/lib/sensord/libalsadaptor.so'),
    'SensorPS': (PROGRAM, '/usr/lib/sensord/libproximitysensor.so'),
    'SensorProxDevice': (PROGRAM, '/usr/lib/sensord/libproximityadaptor.so'),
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


PACK = sorted({MODULE, APDS} | {dest for mappings in files().values() for dest in mappings.values()})


def select(retail, tree, panel, driver):
    path = panel.with_name('fajita_apds.ko')
    require(path.is_file(), 'missing fajita_apds.ko next to the panel driver, run build_panel.py')
    data = path.read_bytes()
    require(sha(data) == driver['sha256'], 'rebuild the RM-696 driver with build_panel.py')
    tree.file(APDS, data, 0o600)
    for name, pin in PINS.items():
        retail.include(pin['source'], name+'.original' if name == PROVIDER else name,
                       executable=not name.startswith(('etc/', 'usr/share/')))


def provider(data):
    # The orientation, stability and heading inputs have no board driver yet.
    # Leave Screen.TopEdge with the fixed portrait desktop until that changes.
    return b''.join(line for line in data.splitlines(keepends=True)
                    if b'<key name=' not in line or b'name="Environment.' in line)


def install(tree):
    tree.file(PROVIDER, provider(tree.resolve(PROVIDER+'.original')))


def verify(tree, meta, late):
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
    require(all(x in transport for x in (b'/dev/apds990x0', b'/dev/fastrpc-sdsp', b'/bin/hexagonrpcd',
                                         b'/bin/ssc-reader', b'/lib/firmware/ssc')) and
            b'libssc.so.1' in tree.resolve('bin/ssc-reader') and
            b'/dev/apds990x0' not in tree.resolve('usr/lib/libfajita-mode-input.so') and
            b'/usr/sbin/sensord' in tree.resolve('init') and
            b'libQtSensors.so.1' in tree.resolve('bin/sensor-check'), 'missing sensor path')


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


def check_runtime(text, *, lock_probe=False):
    from retail_ui import client_owners
    client_owners(text, CLIENTS)
    require(re.findall(r'^DRIVER group=sensors(.*)$', text, re.M) == [' count=2 errno=0'] and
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
    result = dict(ssc=counts, wait_ms=int(warmup[1]), lux=lux, near=bool(near),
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
