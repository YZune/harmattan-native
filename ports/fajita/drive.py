"""PR1.3 Nokia Drive QML application and offline resources."""
import json
from pathlib import Path
import re
import stat

from image import require, sha
import launcher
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
    require(re.findall(r'^DRIVE clean=absent$', text, re.M) == ['DRIVE clean=absent'],
            'clean Drive environment was not empty')
    owners = re.findall(r'^OWNER Drive pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(owners and len(set(owners)) == 2, 'missing PR1.3 Drive process owners')
    first = owners[0]
    stages = []
    for index, label in enumerate(('account', 'resume', 'reopen')):
        row = re.findall(r'^DRIVE stage='+label+r' pid=([1-9]\d*) window=([0-9a-f]+) '
                         r'ovi_pid=([1-9]\d*) ovi_window=([0-9a-f]+)$', text, re.M)
        require(len(row) == 1, 'missing Drive lifecycle stage '+label)
        stages.append((int(row[0][0]), row[0][1], int(row[0][2]), row[0][3]))
    pid = stages[0][0]
    require(stages[1] == stages[0], 'minimized Drive process or window was replaced')
    require(stages[2][0] > 1 and stages[2][0] != pid, 'restarted Drive process was not new')
    require(stages[0][2] > 1 and stages[2][2] > 1, 'missing original Ovi account process')
    for index, label, stage in zip(range(3), ('drive_account', 'drive_resume', 'drive_reopen'), stages):
        require(stage[0] == (pid if index < 2 else stages[2][0]),
                'wrong Drive stage owner')
    process_rows = re.findall(r'^PROCESS Drive /usr/bin/drive-qml pid=([1-9]\d*) QtGui=1 '
                              r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M)
    require(process_rows.count(str(pid)) >= 2 and
            process_rows.count(str(stages[2][0])) >= 1 and
            set(process_rows) == {str(pid), str(stages[2][0])},
            'wrong PR1.3 Drive process')
    ovi_owners = re.findall(r'^OWNER DriveOvi pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    ovi_process = re.findall(r'^PROCESS DriveOvi /usr/bin/applauncherd\.bin pid=([1-9]\d*) '
                             r'QtGui=1 libQtDeclarative\.so\.4=1 emulation=0$', text, re.M)
    ovi_plugin = re.findall(r'^PROCESS DriveOviPlugin /usr/bin/applauncherd\.bin pid=([1-9]\d*) '
                            r'QtGui=1 oviplugin=1 emulation=0$', text, re.M)
    ovi_plugin_owners = re.findall(r'^OWNER DriveOviPlugin pid=([1-9]\d*) uid=1000 gid=1000$',
                                   text, re.M)
    expected_ovi = [str(stage[2]) for stage in stages]
    require(ovi_owners == expected_ovi and ovi_process == expected_ovi and
            ovi_plugin == expected_ovi and ovi_plugin_owners == expected_ovi,
            'wrong original Ovi account process identity')
    boost_code = launcher.ALL_APPS.index('usr/lib/AccountSetup/bin/oviplugin') + 1
    boosted = re.findall(rf'^BOOST app={boost_code} pid=([1-9]\d*)$', text, re.M)
    invokers = re.findall(r'^BOOST invoker=[1-9]\d* pid=([1-9]\d*)$', text, re.M)
    for opid in set(expected_ovi):
        require(boosted.count(opid) == 1 and invokers.count(opid) == 1,
                'Ovi account process was not the original boosted oviplugin')
    rows = re.findall(r'^WM drive=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('drive_account', str(stages[0][0])),
                     ('drive_resume', str(stages[1][0])),
                     ('drive_reopen', str(stages[2][0]))],
            'wrong clean Drive window or process lifecycle')
    owner_rows = re.findall(r'^WM drive_owner=(\S+) window=([0-9a-f]+) pid=([1-9]\d*) '
                            r'ovi_window=([0-9a-f]+) ovi_pid=([0-9]+)$', text, re.M)
    expected_owner = [
        ('drive_account', stages[0][1], str(stages[0][0]), stages[0][3], str(stages[0][2])),
        ('drive_resume', stages[1][1], str(stages[1][0]), stages[1][3], str(stages[1][2])),
        ('drive_reopen', stages[2][1], str(stages[2][0]), stages[2][3], str(stages[2][2])),
    ]
    require(owner_rows == expected_owner, 'wrong Drive or Ovi window owner')
    windows = re.findall(r'^X_WINDOW ([0-9a-f]+) (nokia-drive-qml/Drive-qml|oviplugin/Oviplugin) '
                         r'xy=0,0 wh=854x480 depth=[0-9]+ override=0 class=1$', text, re.M)
    drive_windows = {wid for wid, cls in windows if cls == 'nokia-drive-qml/Drive-qml'}
    ovi_windows = {wid for wid, cls in windows if cls == 'oviplugin/Oviplugin'}
    require(all(stage[1] in drive_windows for stage in stages) and
            all(stage[3] in ovi_windows for stage in stages) and drive_windows and ovi_windows,
            'missing original Drive or Ovi account window')
    service = re.findall(r'^\[OK\] PR1\.3 Drive service rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [str(stage[0]) for stage in stages], 'wrong Drive D-Bus owner')
    exit_rows = re.findall(r'^DRIVE exit label=(drive_exit_home|drive_exit_home2) pid=([1-9]\d*) '
                           r'gone=([01]) ovi_pid=([1-9]\d*) ovi_gone=([01]) ovi_window=([0-9a-f]+)$',
                           text, re.M)
    require(exit_rows == [
        ('drive_exit_home', str(stages[0][0]), '1', str(stages[0][2]), '1', '0'),
        ('drive_exit_home2', str(stages[2][0]), '1', str(stages[2][2]), '1', '0'),
    ], 'Drive or Ovi account did not exit on cancel')
    exit_window = re.findall(r'^WM drive_exit=(drive_exit_home|drive_exit_home2) '
                             r'ovi_window=([0-9a-f]+) ovi_pid=([0-9]+)$', text, re.M)
    require(exit_window == [('drive_exit_home', '0', '0'),
                            ('drive_exit_home2', '0', '0')],
            'Ovi account window survived cancel')
    return dict(drive=int(pid), reopened=int(stages[2][0]), account=True)
