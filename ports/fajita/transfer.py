"""PR1.3 Transfer UI and its original implementation package."""
import json
from pathlib import Path
import re

from image import require, sha
import probe_groups

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['transfer_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
CLIENTS = {
    'Transfer': ('usr/bin/transfer-ui', 'libnokia-transfer-widgets.so.1'),
    'TransferUI': ('usr/bin/transfer-ui', 'libdefault.so'),
}


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=name.startswith(('usr/bin/', 'usr/lib/')))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Transfer input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Transfer input '+name)
    if not enabled:
        return
    probe = 'transfer' in probe_groups.members(meta.get('probe'))
    require((b'WM transfer=' in tree.resolve('bin/xbridge')) ==
            (b'/run/transfer-viewed' in tree.resolve('init')) == probe, 'wrong Transfer inspection')


TRANSFER_SHOTS = ('transfer',)
PAGES = {
    'transfer': '19428d53e3f6379352c2b010e9972ccf3d964dbe4857c0cb45f63091c746e51f',
}


def check_flow(text):
    owners = re.findall(r'^OWNER Transfer pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Transfer owner')
    pid = owners[0]
    require(re.findall(r'^OWNER TransferUI pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M) == [pid],
            'wrong Transfer UI plugin owner')
    rows = re.findall(r'^WM transfer=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('transfer', pid)], 'wrong Transfer window owner')
    service = re.findall(r'^\[OK\] PR1\.3 Transfer service rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Transfer D-Bus owner')
    return dict(transfer=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in TRANSFER_SHOTS, 'unknown Transfer view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Transfer view '+key)
