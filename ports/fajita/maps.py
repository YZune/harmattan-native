"""PR1.3 Nokia Maps application, QML modules and offline resources."""
import json
from pathlib import Path
import re
import stat

from image import require, sha

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['maps_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
ASSETS = {
    'usr/lib/qt4/imports/MapsPlugin/libMapsPlugin.so':
        'cbc0e0e1b965400cc74c2265c75acd38c01c7feb8ec7afdb6d325f71361f6157',
    'usr/lib/qt4/imports/odml/libODML.so':
        '14c8782f45baa49437980a24f4534d831053b4424c7e621e867e546cc4ad9706',
    'usr/lib/qt4/imports/com/nokia/meego/libmeegoplugin.so':
        '8120b0856f9ea38a9942259e3aa8955ddb6d8099008bb4853e91adc8fe17be39',
    'usr/lib/qt4/imports/com/nokia/extras/libmeegoextrasplugin.so':
        '31001bbf099073a4cf5ff81464f818cb37bfa9e5eca30b1d01b85c07cb39f37c',
    'usr/lib/qt4/imports/noasso/libqmlplugin-noa.so':
        '4155bbc7c6830618aa81ab822d294fef5e8d7d2fb5e0c11798cf436422d1154f',
    'usr/lib/qt4/imports/QtComponents/libqtcomponentsplugin.so':
        'e59124bcadada13d35c8d340270e7f901c5e4ef672f3045feec5106f02a58e54',
    'usr/lib/syncshareplugin/imports/libqtsyncshareplugin.so':
        'c540637982b76ece2223b54253465085e71588303f7d884f7412afa32aa86cd3',
    'usr/share/maps/images/maps_splash.png':
        'ce5591757e0e47e5e8687b8c50df39284685dc4cb016877a2c151afe7447f50e',
    'usr/share/maps/qml/MapsMain.qml':
        'd1be404fe41b57c5e009e4d55f17c19b3431e7ec7e019d93ba1083ae932657b2',
}
TREES = (
    '/usr/share/maps', '/usr/share/geoengine', '/usr/share/geoengine-mapwidget',
    '/usr/share/ovi/connector', '/usr/lib/qt4/imports/MapsPlugin',
    '/usr/lib/qt4/imports/odml', '/usr/lib/qt4/imports/com/nokia/meego',
    '/usr/lib/qt4/imports/com/nokia/extras', '/usr/lib/qt4/imports/com/nokia/odml',
    '/usr/lib/qt4/imports/noasso', '/usr/lib/qt4/imports/ovi/connector',
    '/usr/lib/qt4/imports/QtComponents', '/usr/lib/qt4/imports/QtMobility/location',
    '/usr/lib/syncshareplugin',
)


def _include_tree(retail, directory):
    for name, (_, mode, _) in sorted(retail.listing(directory).items()):
        path = directory.rstrip('/') + '/' + name
        if stat.S_ISDIR(mode):
            _include_tree(retail, path)
        elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            retail.include(path, executable=path.endswith('.so'))


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=not name.startswith('usr/lib/nokia-maps/'))
    for directory in TREES:
        _include_tree(retail, directory)


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Maps input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'],
                'changed PR1.3 Maps input '+name)
    for name, digest in ASSETS.items():
        require((name in tree.rows) == enabled, 'unexpected Maps asset '+name)
        if enabled:
            require(meta['sources'].get(name) == dict(source='/'+name, sha256=digest) and
                    sha(tree.resolve(name)) == digest, 'changed PR1.3 Maps asset '+name)
    if not enabled:
        return
    probe = meta.get('probe') == 'maps'
    require((b'WM maps=' in tree.resolve('bin/xbridge')) ==
            (b'/run/maps-viewed' in tree.resolve('init')) == probe, 'wrong Maps inspection')


MAPS_SHOTS = ('maps',)
# The PR1.3 3D globe slowly changes its shading by at most 8 levels between
# boots; its silhouette and every surrounding pixel stay identical. Pin the
# masked page exactly, the globe silhouette by a binary mask and the globe
# brightness mean within four levels.
MAPS_GLOBE = (145, 308, 383, 594)
PAGES = {
    'maps': '93756b588431c1c01f0639ae2360c43b47ef3f0a4090304892066745aa6a06e9',
}
GLOBE_MASK = '1a7ae8e10655130d6c124485222e9258ab812671d0111e1dd52dfd423e0eb7c5'
GLOBE_MEAN = (61, 66, 66)


def check_flow(text):
    require(re.findall(r'^\[OK\] PR1\.3 maps sso rc=0$', text, re.M) == ['[OK] PR1.3 maps sso rc=0'],
            'missing Maps SSO configuration')
    owners = re.findall(r'^OWNER Maps pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Maps owner')
    pid = owners[0]
    require(re.findall(r'^PROCESS Maps /usr/bin/maps pid=([1-9]\d*) QtGui=1 '
                       r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M) == [pid],
            'wrong PR1.3 Maps process')
    require(re.findall(r'^WM maps=(\S+) pid=([1-9]\d*)$', text, re.M) == [('maps', pid)],
            'wrong Maps window owner')
    return dict(maps=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in MAPS_SHOTS, 'unknown Maps view or wrong resolution')
    require(key in PAGES, 'unknown PR1.3 Maps view '+key)
    x0, y0, x1, y1 = MAPS_GLOBE
    masked = bytearray(rgb[36*1440:])
    for y in range(y0, y1):
        offset = (y-36)*1440 + x0*3
        masked[offset:offset+(x1-x0)*3] = bytes((x1-x0)*3)
    require(sha(bytes(masked)) == PAGES[key], 'wrong PR1.3 Maps view '+key)
    mask = bytearray()
    totals = [0, 0, 0]
    count = (x1-x0)*(y1-y0)
    for y in range(y0, y1):
        for x in range(x0, x1):
            offset = (y*480+x)*3
            pixel = rgb[offset:offset+3]
            mask.append(1 if max(pixel) > 16 else 0)
            for channel in range(3):
                totals[channel] += pixel[channel]
    require(sha(bytes(mask)) == GLOBE_MASK, 'wrong PR1.3 Maps globe silhouette')
    require(all(abs(total/count - mean) <= 4 for total, mean in zip(totals, GLOBE_MEAN)),
            'wrong PR1.3 Maps globe shading')
