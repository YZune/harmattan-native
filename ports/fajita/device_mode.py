"""PR1.3 mode control and device state policy on the offline 6T."""
import json
from pathlib import Path
import re
import stat

import time_service
from image import require, sha

PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['device_mode']
CONFIG = 'etc/mce/mce.ini'
ORIGINAL = 'etc/mce/mce.original'
ADAPTERS = ('mode-peer', 'mode-input', 'time-device')
MODULES = b'Modules=filter-brightness-simple;display;inactivity;proximity'
SERVICES = ('com.nokia.dsme', 'com.nokia.time')
CLIENTS = {
    'TimeService': (time_service.PROGRAM, 'libtimed.so.0'),
    'TimeDevice': (time_service.PROGRAM, 'libfajita-time-device.so'),
    'State': ('sbin/dsme-server', '/lib/dsme/state.so'),
    'Heartbeat': ('sbin/dsme-server', '/lib/dsme/heartbeat.so'),
    'Wakeups': ('sbin/dsme-server', '/lib/dsme/iphb.so'),
    'StateBus': ('sbin/dsme-server', '/lib/dsme/dbusproxy.so'),
    'Display': ('sbin/mce', '/usr/lib/mce/modules/libdisplay.so'),
    'Inactivity': ('sbin/mce', '/usr/lib/mce/modules/libinactivity.so'),
    'Proximity': ('sbin/mce', '/usr/lib/mce/modules/libproximity.so'),
}


def check_heartbeat(text):
    records = re.findall(r'^MODE pulse=(.*)$', text, re.M)
    row = len(records) == 1 and re.fullmatch(r'(\d+) replies=(\d+) span=(\d+) ok=1', records[0])
    require(row, 'missing DSME heartbeat')
    sent, replies, span = map(int, row.groups())
    # DSME can still be processing the last byte when the display exits.
    require(sent-1 <= replies <= sent and replies > 0 and
            sent*12000 <= span <= (sent+1)*12500, 'unconfirmed DSME heartbeat')


def restrict_bus(data):
    """MCE receives the private key stream. No application can generate it
    over D-Bus or request a system power transition on the shared test bus."""
    anchor = b'    <allow send_destination="*"/>'
    require(data.count(anchor) == 1, 'unexpected mode bus policy')
    rules = b''.join(
        f'\n    <deny send_type="method_call" send_path="/com/nokia/{service}/request" send_member="{member}"/>'.encode()
        for service, member in (('mce', 'req_trigger_powerkey_event'), ('dsme', 'req_powerup'),
                                ('dsme', 'req_shutdown'), ('dsme', 'req_reboot')))
    # Only the two existing wall-clock operations are available to clients.
    # The desktop has no cellular service, alarm queue API or backup interface.
    rules += b'\n    <deny send_destination="com.nokia.time" send_type="method_call"/>'
    for method in ('get_wall_clock_info', 'wall_clock_settings'):
        rules += (f'\n    <allow send_destination="com.nokia.time" send_type="method_call"'
                  f' send_path="/com/nokia/time" send_interface="com.nokia.time"'
                  f' send_member="{method}"/>').encode()
    rules += b'\n    <deny send_destination="com.nokia.csd.CSNet" send_type="method_call"/>'
    return data.replace(anchor, anchor+rules)


def config(data):
    # Only the hardware module selection changes. In particular do not
    # rewrite PowerKey, TKLock or the display timing policy.
    require(sha(data) == PIN[CONFIG]['sha256'], 'wrong original mode configuration')
    settings, count = re.subn(rb'^Modules=.*$', MODULES, data, flags=re.M)
    require(count == 1, 'missing mode module list')
    return settings


def check_keys(text, sequence):
    rows = re.findall(r'^POWER_EDGE (.*)$', text, re.M)
    parsed = [re.fullmatch(r'down=([01]) ms=([1-9]\d*)', row) for row in rows]
    require(len(rows) == 2*len(sequence) and
            all(m and int(m[1]) == 1-i%2 for i, m in enumerate(parsed)), 'wrong power key sequence')
    times = [int(m[2]) for m in parsed]
    require(all(a < b for a, b in zip(times, times[1:])), 'unordered key edges')
    for action, down, up in zip(sequence, times[::2], times[1::2]):
        require(150 <= up-down < 1000 if action == 'short' else
                action in ('locked', 'shutdown') and 2350 <= up-down < 3000, 'wrong key timing')
    hold = sequence[-1:] == ('shutdown',)
    signals = re.findall(r'^MODE shutdown=(.*)$', text, re.M)
    require(len(signals) == int(hold), 'unexpected shutdown indication count')
    if hold:
        signal = re.fullmatch(r'dsme pid=([1-9]\d*) ms=([1-9]\d*) held=1', signals[0])
        order = re.findall(r'^(POWER_EDGE |MODE shutdown=)', text, re.M)
        require(signal and order[-3:] == ['POWER_EDGE ', 'MODE shutdown=', 'POWER_EDGE '] and
                re.findall(r'^Heartbeat pid=(.*)$', text, re.M) == [signal[1]] and
                1500 <= int(signal[2])-times[-2] <= 1900 and
                int(signal[2]) < times[-1],
                'DSME did not announce shutdown during the original hold')
        return int(signal[2])-times[-2]


def select(retail):
    time_service.select(retail)
    for path in PIN:
        if path == CONFIG:
            retail.include('/'+path, ORIGINAL)
        else:
            retail.include('/'+path, executable=True)


def install(tree):
    time_service.install(tree)
    tree.file(CONFIG, config(tree.resolve(ORIGINAL)))


def verify(tree, meta):
    time_service.verify(tree, meta)
    for name, pin in PIN.items():
        key = ORIGINAL if name == CONFIG else name
        data = tree.resolve(key)
        require(meta['sources'].get(key) == dict(source='/'+name, sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'unexpected mode input '+name)
    require(tree.resolve(CONFIG) == config(tree.resolve(ORIGINAL)), 'changed PR1.3 key or lock policy')
    for directory in ('lib/dsme/', 'usr/lib/mce/modules/'):
        require({p for p in tree.rows if p.startswith(directory) and not stat.S_ISDIR(tree.rows[p].mode)}
                == {p for p in PIN if p.startswith(directory)}, 'wrong modules under '+directory)
