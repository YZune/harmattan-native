"""PR1.3 Nokia Drive QML application and offline resources."""
import json
from pathlib import Path
import re
import stat

import probe_groups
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
    probe = 'drive' in probe_groups.members(meta.get('probe')) or meta.get('probe') == 'drive_clean'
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


# New diagnostic builds emit the drive-clean dispatch markers in init. Older
# historical images without them remain independently identifiable by the
# verified init binary digest, never by the report under inspection.
DISPATCH_MARKER_STRINGS = (
    b'DRIVE dispatch_markers=1\n',
    b'DRIVE temp_dispatch pid=%u gone=%d\n',
)
LEGACY_INIT = frozenset({
    '25826c7403a92dfb3d9d42c5e979da60545678df4646f73f1d1740e28cf0fd50',
    'dc14b66f3494b2497c8eab00ee953e564553ff0a0c41382172ae56d7fe183a9c',
    '45009c5280fca2df577bbb98bd30168aaf5f55e8928ec2379cfaacb09f438ab5',
    'e7802adf1349402848e4fe2eccf9aee275377046ad432cbbdd92aabf89474b11',
    '152f087afe41d2d8329d81812a70a9eedeb8bbc2f277f6501b6d79a9ea1e2842',
    '17535ff07e0002e503cfe991f748ca9025c916bd2ec8cb299f50d710d9037e89',
})


def dispatch_marker_capability(init):
    present = [marker in init for marker in DISPATCH_MARKER_STRINGS]
    if any(present):
        require(all(present), 'incomplete Drive dispatch marker build capability')
        return True
    require(sha(init) in LEGACY_INIT, 'unverified historical Drive build')
    return False


def check_clean_flow(text, tracked):
    require(type(tracked) is bool, 'missing Drive dispatch marker capability')
    clean = re.findall(r'^DRIVE clean=absent$', text, re.M)
    require(clean == ['DRIVE clean=absent'], 'clean Drive environment was not empty')
    clean_at = text.index('DRIVE clean=absent\n')
    markers = list(re.finditer(r'^DRIVE dispatch_markers=(\d+)$', text, re.M))
    if tracked:
        require([marker[1] for marker in markers] == ['1'],
                'missing or duplicated Drive dispatch marker record')
        require(markers[0].start() < clean_at, 'Drive dispatch marker out of order')
    else:
        require(not markers, 'Drive dispatch marker record in a legacy build')
    stage_matches = list(re.finditer(
        r'^DRIVE stage=(\w+) pid=([1-9]\d*) window=([0-9a-f]+) '
        r'ovi_pid=([1-9]\d*) ovi_window=([0-9a-f]+)$', text, re.M))
    require([m[1] for m in stage_matches] == ['account', 'resume', 'reopen'],
            'missing, duplicated or reordered Drive lifecycle stage')
    require(clean_at < stage_matches[0].start(), 'Drive environment record out of order')
    stages = []
    temp_rows = None
    for index, match in enumerate(stage_matches):
        pid, window, opid, owin = int(match[2]), match[3], int(match[4]), match[5]
        require(pid > 1 and opid > 1 and window != '0' and owin != '0',
                'invalid Drive lifecycle stage identities')
        start = match.end()
        end = stage_matches[index + 1].start() if index + 1 < len(stage_matches) else len(text)
        if index + 1 == len(stage_matches):
            exit_at = text.find('\nDRIVE exit label=', start)
            if exit_at >= 0:
                end = min(end, exit_at)
        segment = text[start:end]
        owners = re.findall(r'^OWNER Drive pid=([1-9]\d*) uid=1000 gid=1000$', segment, re.M)
        require(owners == [str(pid)], 'Drive owner not bound to stage ' + match[1])
        process = re.findall(r'^PROCESS Drive /usr/bin/drive-qml pid=([1-9]\d*) QtGui=1 '
                             r'libQtDeclarative\.so\.4=1 emulation=0$', segment, re.M)
        require(process == [str(pid)], 'Drive process not bound to stage ' + match[1])
        ovi_owners = re.findall(r'^OWNER DriveOvi pid=([1-9]\d*) uid=1000 gid=1000$',
                                segment, re.M)
        require(ovi_owners == [str(opid)], 'Drive Ovi owner not bound to stage ' + match[1])
        ovi_process = re.findall(r'^PROCESS DriveOvi /usr/bin/applauncherd\.bin pid=([1-9]\d*) '
                                 r'QtGui=1 libQtDeclarative\.so\.4=1 emulation=0$', segment, re.M)
        require(ovi_process == [str(opid)], 'Drive Ovi process not bound to stage ' + match[1])
        ovi_plugin = re.findall(r'^PROCESS DriveOviPlugin /usr/bin/applauncherd\.bin pid=([1-9]\d*) '
                                r'QtGui=1 oviplugin=1 emulation=0$', segment, re.M)
        require(ovi_plugin == [str(opid)], 'Drive Ovi plugin not bound to stage ' + match[1])
        ovi_plugin_owners = re.findall(r'^OWNER DriveOviPlugin pid=([1-9]\d*) uid=1000 gid=1000$',
                                       segment, re.M)
        require(ovi_plugin_owners == [str(opid)], 'Drive Ovi plugin owner not bound to stage ' + match[1])
        service = re.findall(r'^\[OK\] PR1\.3 Drive service rc=0\n([1-9]\d*)\n\n', segment, re.M)
        require(service == [str(pid)], 'Drive service owner not bound to stage ' + match[1])
        rows = re.findall(r'^DRIVE temp_dispatch pid=([1-9]\d*) gone=([01])$', segment, re.M)
        if index == 1:
            temp_rows = rows
        else:
            require(not rows, 'Drive temporary dispatch record outside resume stage')
        stages.append((pid, window, opid, owin))
    # No second copies of any stage identity may appear outside the blocks.
    for role, pattern in (
            ('Drive', r'^OWNER Drive pid=[1-9]\d* uid=1000 gid=1000$'),
            ('Drive', r'^PROCESS Drive /usr/bin/drive-qml pid=[1-9]\d* '
                      r'QtGui=1 libQtDeclarative\.so\.4=1 emulation=0$'),
            ('DriveOvi', r'^OWNER DriveOvi pid=[1-9]\d* uid=1000 gid=1000$'),
            ('DriveOvi', r'^PROCESS DriveOvi /usr/bin/applauncherd\.bin pid=[1-9]\d* '
                        r'QtGui=1 libQtDeclarative\.so\.4=1 emulation=0$'),
            ('DriveOviPlugin', r'^PROCESS DriveOviPlugin /usr/bin/applauncherd\.bin pid=[1-9]\d* '
                              r'QtGui=1 oviplugin=1 emulation=0$'),
            ('DriveOviPlugin', r'^OWNER DriveOviPlugin pid=[1-9]\d* uid=1000 gid=1000$')):
        require(len(re.findall(pattern, text, re.M)) == 3,
                'duplicated or misplaced Drive identity for ' + role)
    require(len(re.findall(r'^\[OK\] PR1\.3 Drive service rc=0\n[1-9]\d*\n\n', text, re.M)) == 3,
            'duplicated or misplaced Drive D-Bus owner')
    pid = stages[0][0]
    require(stages[1] == stages[0], 'minimized Drive process or window was replaced')
    require(stages[2][0] > 1 and stages[2][0] != pid, 'restarted Drive process was not new')
    require(stages[0][2] > 1 and stages[2][2] > 1 and stages[2][2] != stages[0][2],
            'missing or reused original Ovi account process')
    boost_code = launcher.ALL_APPS.index('usr/lib/AccountSetup/bin/oviplugin') + 1
    # Drive asks AccountSetup to raise the account page while resuming. The
    # original single-instance oviplugin booster (a separate applauncherd
    # child) forwards activation to the existing instance and exits; it must
    # never replace the window owner or the process reported by the stage.
    boost_rows = list(re.finditer(r'^BOOST ([^\n]*)$', text, re.M))
    require(len(boost_rows) == 6, 'wrong Drive booster dispatch count')
    pairs = []
    for pair in range(3):
        req, app_row = boost_rows[pair*2:pair*2+2]
        one = re.fullmatch(r'invoker=([1-9]\d*) pid=([1-9]\d*)', req[1])
        two = re.fullmatch(rf'app={boost_code} pid=([1-9]\d*)', app_row[1])
        require(one and two and one[2] == two[1],
                'invalid Drive booster dispatch record')
        pairs.append((int(one[1]), int(one[2]), req.start(), app_row.end()))
    stage0, stage1, stage2 = stage_matches
    require(pairs[0][3] < stage0.start() and
            stage0.end() < pairs[1][2] and pairs[1][3] < stage1.start() and
            stage1.end() < pairs[2][2] and pairs[2][3] < stage2.start(),
            'Drive booster dispatch out of stage order')
    invoker_pids = [pair[0] for pair in pairs]
    dispatch_pids = [pair[1] for pair in pairs]
    require(len(set(invoker_pids)) == 3 and len(set(dispatch_pids)) == 3 and
            set(invoker_pids).isdisjoint(dispatch_pids) and
            set(invoker_pids).isdisjoint((stages[0][0], stages[0][2],
                                          stages[2][0], stages[2][2])),
            'reused Drive invoker or booster process identity')
    require(dispatch_pids[0] == stages[0][2],
            'Drive account booster did not own the Ovi window')
    temp_pid = dispatch_pids[1]
    require(temp_pid not in (stages[0][0], stages[0][2], stages[2][0], stages[2][2]),
            'resume booster reused a Drive process identity')
    require(dispatch_pids[2] == stages[2][2],
            'Drive reopen booster did not own the new Ovi window')
    require(len(re.findall(r'^DRIVE temp_dispatch pid=[1-9]\d* gone=[01]$', text, re.M)) ==
            len(temp_rows), 'misplaced Drive temporary dispatch record')
    if tracked:
        require(temp_rows is not None and len(temp_rows) == 1,
                'missing or duplicated Drive temporary dispatch exit record')
        require(int(temp_rows[0][0]) == temp_pid,
                'Drive temporary dispatch pid mismatch')
        require(temp_rows[0][1] == '1', 'Drive temporary dispatch booster did not exit')
    else:
        require(not temp_rows, 'Drive temporary dispatch record without tracking marker')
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
