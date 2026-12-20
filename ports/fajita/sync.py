"""PR1.3 Synchronization UI and its offline session inputs."""
import json
from pathlib import Path
import re

from image import require, sha
import probe_groups

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['sync_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
CLIENTS = {
    'Sync': ('usr/bin/sync-ui', 'libsyncwidget.so.0'),
    'SyncTransfer': ('usr/bin/sync-ui', 'libsynctransferui.so.0'),
}


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=name.startswith(('usr/bin/', 'usr/lib/')))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Sync input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Sync input '+name)
    if not enabled:
        return
    probe = 'sync' in probe_groups.members(meta.get('probe'))
    require((b'WM sync=' in tree.resolve('bin/xbridge')) ==
            (b'/run/sync-viewed' in tree.resolve('init')) == probe, 'wrong Sync inspection')


SYNC_SHOTS = ('sync',)
PAGES = {
    'sync': '53de81cd9753f2275ccbea9e1f8bebcccea748718b771d2b9969b60748606c95',
}


def check_flow(text):
    owners = re.findall(r'^OWNER Sync pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Sync owner')
    pid = owners[0]
    require(re.findall(r'^OWNER SyncTransfer pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M) == [pid],
            'wrong Sync UI module owner')
    rows = re.findall(r'^WM sync=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('sync', pid)], 'wrong Sync window owner')
    service = re.findall(r'^\[OK\] PR1\.3 SyncUI owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Sync D-Bus owner')
    return dict(sync=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in SYNC_SHOTS, 'unknown Sync view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Sync view '+key)
