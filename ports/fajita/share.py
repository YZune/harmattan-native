"""PR1.3 Share UI and its original plugin packages."""
import json
from pathlib import Path
import re

from image import require, sha
import probe_groups

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['share_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
CLIENTS = {
    'Share': ('usr/bin/share-ui', 'libshare-widgets.so.0'),
    'ShareCommon': ('usr/bin/share-ui', 'libshare-ui-common.so.0'),
}


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=name.startswith(('usr/bin/', 'usr/lib/')))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Share input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Share input '+name)
    if not enabled:
        return
    probe = 'share' in probe_groups.members(meta.get('probe'))
    require((b'WM share=' in tree.resolve('bin/xbridge')) ==
            (b'/run/share-viewed' in tree.resolve('init')) == probe, 'wrong Share inspection')


SHARE_SHOTS = ('share',)
PAGES = {
    'share': '10e3836b1945e467f56af65c7051325f6c408e29804b28656c1e994529332ac8',
}


def check_flow(text):
    owners = re.findall(r'^OWNER Share pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Share owner')
    pid = owners[0]
    require(re.findall(r'^OWNER ShareCommon pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M) == [pid],
            'wrong Share UI module owner')
    rows = re.findall(r'^WM share=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('share', pid)], 'wrong Share window owner')
    service = re.findall(r'^\[OK\] PR1\.3 Share service rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Share D-Bus owner')
    return dict(share=int(pid))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in SHARE_SHOTS, 'unknown Share view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Share view '+key)
