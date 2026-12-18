"""PR1.3 Nokia Drive QML application and offline resources."""
import json
from pathlib import Path
import re
import stat

from image import require, sha
import maps

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['drive_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
ASSETS = {
    'usr/lib/drive-qml/views/splash.qml':
        '4b36c4a164fc27e62742563a1bbe44e4970272b9a66bda8c2310a2a796f141be',
    'usr/lib/drive-qml/views/main.qml':
        '4eda5e459ce4c5720f2312e8aad0f51b711df2c49ef1e38afbcfc314e4b4443a',
    'usr/lib/drive-qml/components/Application.qml':
        '107eceabcb966549281dd48ae74e5f1c900826ea3012a53b5c2a9746e2596f4d',
    'usr/lib/drive-qml/components/DialogWelcome.qml':
        '220a82ba9216f4377fa022c457eb415bc7cc4a5d054dccb52e4742b3f09049ff',
    'usr/lib/drive-qml/views/assistancePage.qml':
        'c15c62b3021f19b12b8466a71f7b4012c03dfe5eb8931e4c8fa7851f76f75373',
    'usr/lib/drive-qml/resources/icon_drive.png':
        '1066eb0f7b217406043489e803723666aef9a0192965e2dcad0ed9ced4ee95e2',
}
TREES = ('/usr/lib/drive-qml',)


def _include_tree(retail, directory):
    for name, (_, mode, _) in sorted(retail.listing(directory).items()):
        path = directory.rstrip('/') + '/' + name
        if stat.S_ISDIR(mode):
            _include_tree(retail, path)
        elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            retail.include(path, executable=path.endswith(('.so', '.sh')))


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=True)
    for directory in TREES:
        _include_tree(retail, directory)


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Drive input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'],
                'changed PR1.3 Drive input '+name)
    for name, digest in ASSETS.items():
        require((name in tree.rows) == enabled, 'unexpected Drive asset '+name)
        if enabled:
            require(meta['sources'].get(name) == dict(source='/'+name, sha256=digest) and
                    sha(tree.resolve(name)) == digest, 'changed PR1.3 Drive asset '+name)
    if not enabled:
        return
    probe = meta.get('probe') in ('drive', 'drive_clean')
    require((b'WM drive=' in tree.resolve('bin/xbridge')) ==
            (b'/run/drive-viewed' in tree.resolve('init')) == probe, 'wrong Drive inspection')


DRIVE_SHOTS = ('drive_terms', 'drive')
PAGES = {
    'drive_terms': '3b0512e4fe5835b7c5a22972febb3d8420f5887bfa49c365424b1ba7845ec5b8',
    'drive': 'd5fa3d8641271513e7ed849fa0978f5224f96fdbe75603d302b1144326578103',
}


def check_flow(text):
    owners = re.findall(r'^OWNER Drive pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Drive owner')
    pid = owners[0]
    require(re.findall(r'^PROCESS Drive /usr/bin/drive-qml pid=([1-9]\d*) QtGui=1 '
                       r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M) == [pid],
            'wrong PR1.3 Drive process')
    require(re.findall(r'^WM drive=(\S+) pid=([1-9]\d*)$', text, re.M) ==
            [('drive_terms', pid), ('drive', pid)], 'wrong Drive window owner')
    service = re.findall(r'^\[OK\] PR1\.3 Drive service rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Drive D-Bus owner')
    return dict(drive=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in DRIVE_SHOTS, 'unknown Drive view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Drive view '+key)


CLEAN_SHOTS = ('drive_account', 'drive_resume', 'drive_reopen')


def check_account(rgb):
    maps.check_account(rgb)


def check_clean_flow(text):
    owners = re.findall(r'^OWNER Drive pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Drive owner')
    pid = owners[0]
    require(re.findall(r'^PROCESS Drive /usr/bin/drive-qml pid='+pid+r' QtGui=1 '
                       r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M) ==
            [f'PROCESS Drive /usr/bin/drive-qml pid={pid} QtGui=1 libQtDeclarative.so.4=1 emulation=0'],
            'wrong PR1.3 Drive process')
    rows = re.findall(r'^WM drive=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(len(rows) == 3 and [key for key, _ in rows] == list(CLEAN_SHOTS) and
            rows[0][1] == pid and rows[1][1] == pid and int(rows[2][1]) > 1 and rows[2][1] != pid,
            'wrong clean Drive window or process lifecycle')
    service = re.findall(r'^\[OK\] PR1\.3 Drive service rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Drive D-Bus owner')
    windows = re.findall(r'^X_WINDOW [0-9a-f]+ (nokia-drive-qml/Drive-qml|oviplugin/Oviplugin) xy=0,0 '
                         r'wh=854x480 depth=[0-9]+ override=0 class=1$', text, re.M)
    require(windows.count('nokia-drive-qml/Drive-qml') >= 1 and windows.count('oviplugin/Oviplugin') >= 2,
            'missing original Drive or Ovi account window')
    return dict(drive=int(pid), reopened=int(rows[2][1]), account=True)
