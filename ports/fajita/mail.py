"""PR1.3 Fenix Mail and its QMF message server inputs."""
import json
from pathlib import Path
import re

import probe_groups
from image import require, sha

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['mail_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
CLIENTS = {
    'Mail': ('usr/bin/fenix', 'libfenix.so.0'),
    'MailPlugin': ('usr/bin/fenix', 'libfenixmeegotouch.so'),
    'MailAccounts': ('usr/bin/accounts-ui', 'libNAccountsUI.so.1'),
}
NONEXEC = ('.xml', '.provider', '.service', '.service-type', '.desktop', '.conf', '.css', '.png', '.jpg', '.qm')


def executable(name):
    return name.startswith(('usr/bin/', 'usr/lib/', 'lib/')) and not name.endswith(NONEXEC)


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=executable(name))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Mail input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Mail input '+name)
    if not enabled:
        return
    probe = 'mail' in probe_groups.members(meta.get('probe'))
    require((b'WM mail=' in tree.resolve('bin/xbridge')) ==
            (b'/run/mail-viewed' in tree.resolve('init')) == probe, 'wrong Mail inspection')


MAIL_SHOTS = ('mail', 'mail_accounts')
PAGES = {
    'mail': 'fb0c7d6c6b22a3240c4ac7cb960eb2779d1b5bd256b21b0bc643dc577266025c',
    'mail_accounts': '579199c1ae2d1772e7c7ae21f38b38a7324217a7d3141dbf3576528a6de7db26',
}


def check_flow(text):
    owners = re.findall(r'^OWNER Mail pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Mail owner')
    pid = owners[0]
    require(re.findall(r'^OWNER MailPlugin pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M) == [pid],
            'wrong Mail UI plugin owner')
    rows = re.findall(r'^WM mail=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [('mail', pid)], 'wrong Mail window owner')
    service = re.findall(r'^\[OK\] PR1\.3 Mail owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Mail D-Bus owner')
    accounts = re.findall(r'^OWNER MailAccounts pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(accounts) == 1 and accounts[0] != pid, 'missing PR1.3 account setup handoff')
    account_service = re.findall(r'^\[OK\] PR1\.3 AccountsUI owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(account_service == accounts, 'wrong Accounts UI D-Bus owner')
    return dict(mail=int(pid), accounts=int(accounts[0]))


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in MAIL_SHOTS, 'unknown Mail view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Mail view '+key)
