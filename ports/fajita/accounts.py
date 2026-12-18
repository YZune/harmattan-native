"""PR1.3 Accounts UI, local account database and provider descriptors."""
import json
from pathlib import Path
import re

from image import require, sha

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['accounts_pack']
# Late libraries are resolved by SONAME in /lib like the other app packs.
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
CLIENTS = {
    'Accounts': ('usr/bin/accounts-ui', 'libNAccountsUI.so.1'),
    'AccountsPlugin': ('usr/bin/accounts-ui', 'libAccountPlugin.so.1'),
    'AccountsProvider': ('usr/lib/AccountSetup/bin/emailplugin', 'libNAccountPlugin.so.1'),
}
PROVIDERS = ('GenericProvider', 'caldav', 'dropbox', 'email', 'facebook', 'flickr',
             'google', 'mfe', 'ovi', 'picasa', 'sip', 'skype', 'twitter', 'youtube')
PROVIDER_SERVICES = tuple('com.nokia.AccountPlugin.'+name for name in PROVIDERS)
NONEXEC = ('.xml', '.provider', '.service', '.service-type', '.desktop', '.conf', '.css', '.png', '.jpg', '.qm')


def executable(name):
    if name.startswith('usr/lib/AccountSetup/'):
        rest = name[len('usr/lib/AccountSetup/'):]
        return rest.endswith('.so') or rest.startswith('bin/') or (
            rest.endswith('plugin') and '/' not in rest)
    return name.startswith(('usr/bin/', 'usr/lib/')) and not name.endswith(NONEXEC)


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=executable(name))


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Accounts input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'changed PR1.3 Accounts input '+name)
    if not enabled:
        return
    require(not any(name in tree.rows for name in FILES if name.startswith('usr/share/applications/')),
            'unexpected Accounts desktop copy')


def check_flow(text):
    owners = re.findall(r'^OWNER Accounts pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Accounts owner')
    pid = owners[0]
    provider = re.findall(r'^\[OK\] PR1\.3 AccountPlugin email rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(len(provider) == 1 and int(provider[0]) > 1 and provider[0] != pid,
            'missing PR1.3 email provider process')
    ppid = provider[0]
    require(re.findall(r'^OWNER AccountsProvider pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M) ==
            [ppid], 'wrong email provider owner')
    rows = re.findall(r'^WM accounts=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [(key, ppid if key == 'email_setup' else pid) for key in ACCOUNTS_SHOTS],
            'wrong Accounts window owner')
    service = re.findall(r'^\[OK\] PR1\.3 AccountsUI owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(service == [pid], 'wrong Accounts UI D-Bus owner')
    db = re.findall(r'^ACCOUNTS db=([1-9]\d*)$', text, re.M)
    require(len(db) == 1 and int(db[0]) > 0, 'missing original Accounts database')
    return dict(database=int(db[0]))


ACCOUNTS_SHOTS = ('accounts', 'providers', 'providers_more', 'email_setup', 'email_return')
PAGES = {
    'accounts': '8509e01559360e9388f2d09f676419b32f19623c07d9a2016c32809ded6a073a',
    'providers': '73547c8364fa6776c88a6a2443221c2564ecdd74d36f08a12216ba57ed563b67',
    'providers_more': '32c7e00fcdb3a4514e345eb1f8b127927943ad5a4bba22eb276b845b2c277f96',
    # Restoring the original emailplugin style with Mail changes only the
    # provider window's stock bottom navigation bar drawing.
    'email_setup': '645a6063ae8e705291b54ec96429318061ca17281d1293983dcae148588ff527',
    'email_return': '32c7e00fcdb3a4514e345eb1f8b127927943ad5a4bba22eb276b845b2c277f96',
}


def check_frame(key, rgb):
    require(len(rgb) == 480*854*3 and key in ACCOUNTS_SHOTS, 'unknown Accounts view or wrong resolution')
    require(key in PAGES and sha(rgb[36*1440:]) == PAGES[key], 'wrong PR1.3 Accounts view '+key)
