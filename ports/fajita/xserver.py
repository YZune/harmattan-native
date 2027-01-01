"""PR1.3 Xorg, its Nokia input driver and the memory display for the 6T."""
import json
from pathlib import Path
import re

import build_dummy
import llvm739
from image import require, sha

SRC = Path(__file__).resolve().parent
LATE = json.loads((SRC/'inputs.json').read_bytes())['xorg_pack']
SERVER = 'usr/bin/Xorg'
BASE = 'usr/lib/xorg/modules/'
DRIVER = BASE+'drivers/dummy_drv.so'
CONFIG = 'etc/X11/xorg.conf'
ORIGINALS = {
    BASE+'input/mtev.so': '6df3f01b5bd0c132d180f0428a0cd06d26bd9cd6a66a4a50ec93bd187f1723e5',
    BASE+'libfb.so': 'ee2c453ed195bc390e013322dd8bb9fe0bcc28a40ee1801b881eb416d92626dd',
    BASE+'extensions/libextmod.so': '05198a34420ede62217e61fcd73da9dffbb48c1f00fbbc28ba31a7e843dc0337',
    BASE+'extensions/librecord.so': 'fbd4d25453fe13b3434ea4eb424972877d802b09df9e1a5c79b04047390a58ba',
}
CLIENTS = {
    'XServer': (SERVER, 'dummy_drv.so'),
    'XInput': (SERVER, 'mtev.so'),
    'XScreen': (SERVER, 'libfb.so'),
    'XRecord': (SERVER, 'librecord.so'),
    'XExtensions': (SERVER, 'libextmod.so'),
}


def install(tree, retail, inputs, cache, headers, scratch, *, shared):
    for name in (SERVER, *ORIGINALS):
        retail.include('/'+name, executable=True)
    install_driver(tree, inputs, cache, headers, scratch, shared=shared)


def install_driver(tree, inputs, cache, headers, scratch, *, shared):
    build_dummy.build(inputs, cache, headers, scratch/'display', shared=shared)
    tree.file(DRIVER, (scratch/'display/dummy_drv.so').read_bytes(), 0o755)
    tree.file(CONFIG, (SRC/'xorg.conf').read_bytes())


def verify(tree, meta, late):
    import overlay_boot
    if overlay_boot.compact(meta):
        require({k for k in tree.rows if k.startswith(BASE) and k.endswith('.so')} == {DRIVER} and
                tree.rows[DRIVER].mode == 0o100755, 'wrong OverlayFS Xorg driver')
    else:
        require({k for k in tree.rows if k.startswith(BASE) and k.endswith('.so')} == {*ORIGINALS, DRIVER}
                and all(tree.rows[k].mode == 0o100755 for k in (*ORIGINALS, DRIVER)),
                'unexpected Xorg modules or modes')
        for name, digest in ORIGINALS.items():
            require(meta['sources'].get(name) == dict(source='/'+name, sha256=digest)
                    and sha(tree.resolve(name)) == digest, 'wrong Xorg module '+name)
        require(all(meta['sources'].get(k, {}).get('sha256') == pin['sha256']
                    and k in late and sha(late[k]) == pin['sha256'] for k, pin in LATE.items()),
                'missing original Xorg or library')
    module = build_dummy.MODULE if llvm739.active(meta) else build_dummy.ARCHIVED_MODULE
    if 'screen_dma' in meta:
        require(llvm739.active(meta), 'invalid shared screen kernel')
        module = build_dummy.SHARED_MODULE
    require(sha(tree.resolve(DRIVER)) == module and
            tree.resolve(CONFIG) == (SRC/'xorg.conf').read_bytes(), 'wrong PR1.3 screen driver or layout')
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    adapter = tree.resolve('usr/lib/fajita-gl/libGLESv2.so')
    shared = 'screen_dma' in meta
    require(all((k in blob) == shared for blob, k in (
        (init, b'FAJITA_SCREEN_RENDER'), (init, b'FAJITA_SCREEN_SCAN'), (init, b'FAJITA_SCREEN_RASTER'),
        (bridge, b'FAJITA-SCREEN'), (bridge, b'GPU dma published='), (bridge, b'vkGetMemoryFdPropertiesKHR'),
        (bridge, b'vkGetSemaphoreFdKHR')
    )), 'shared screen transport differs from manifest')
    if shared:
        require(b'FAJITA-SCREEN' in adapter and b'FAJITA_SCREEN_RENDER' in tree.resolve('bin/gles-worker'),
                'missing compositor screen transport')
    require(b'/usr/bin/Xorg' in init and b'/dev/input/pr13-touch' in init and
            b'/uinput.ko' in init and b'XORG release=' in bridge and b'XInputExtension' in bridge and
            b'Xvfb' not in init and 'usr/bin/Xvfb' not in tree.rows and
            meta.get('single_pointer') is False and meta.get('touch_context') is False and
            b'FajitaTouch' not in init and b'MInputContext' in init and
            b'/meegotouch/inputmethods/multitouch/enabled' not in init and
            'usr/lib/qt4/plugins/inputmethods/libfajitatouch.so' not in tree.rows and
            b'XTestGrabControl' in bridge and b'XTestFake' not in bridge and
            b'XShape' not in bridge and
            not any(k in adapter for k in (b'XISelectEvents', b'XGrabServer', b'XUngrabServer')),
            'unexpected desktop input or X server override')


def check_runtime(text):
    import retail_ui
    retail_ui.client_owners(text, CLIENTS)
    server = re.findall(r'^X pid=(\d+) Home pid=\d+ bridge pid=\d+$', text, re.M)
    require(len(server) == 1 and f'OWNER XServer pid={server[0]} uid=1000 gid=1000' in text.splitlines()
            and re.findall(r'^XORG (.*)$', text, re.M) == [
                'release=10905000 screen=854x480 depth=24 xi=1', 'concurrent_scanout=1']
            and re.findall(r'^PANEL_INPUT (.*)$', text, re.M) == ['setup=1']
            and 'EXIT server=' not in text and 'GConf multitouch' not in text, 'wrong PR1.3 server or input device')
