"""PR1.3 mode control and device state policy on the offline 6T."""
import json
from pathlib import Path
import re
import stat

import time_service
from image import require, sha

PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['device_mode'].copy()
# Keep the old simple filter's lock for earlier images only.
del PIN['usr/lib/mce/modules/libfilter-brightness-simple.so']
CONFIG = 'etc/mce/mce.ini'
ORIGINAL = 'etc/mce/mce.original'
ADAPTERS = ('mode-peer', 'mode-input', 'time-device')
MODULES = b'Modules=callstate;filter-brightness-als;display;battery;inactivity;proximity;powersavemode'
SERVICES = ('com.nokia.dsme', 'com.nokia.mce', 'com.nokia.time')
CLIENTS = {
    'TimeService': (time_service.PROGRAM, 'libtimed.so.0'),
    'TimeDevice': (time_service.PROGRAM, 'libfajita-time-device.so'),
    'State': ('sbin/dsme-server', '/lib/dsme/state.so'),
    'Heartbeat': ('sbin/dsme-server', '/lib/dsme/heartbeat.so'),
    'Wakeups': ('sbin/dsme-server', '/lib/dsme/iphb.so'),
    'StateBus': ('sbin/dsme-server', '/lib/dsme/dbusproxy.so'),
    'Display': ('sbin/mce', '/usr/lib/mce/modules/libdisplay.so'),
    'BatteryMode': ('sbin/mce', '/usr/lib/mce/modules/libbattery.so'),
    'PowerSaving': ('sbin/mce', '/usr/lib/mce/modules/libpowersavemode.so'),
    'Inactivity': ('sbin/mce', '/usr/lib/mce/modules/libinactivity.so'),
    'Ambient': ('sbin/mce', '/usr/lib/mce/modules/libfilter-brightness-als.so'),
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


def restrict_bus(policy):
    """Keep key injection and system power requests off the application bus."""
    from xml.etree.ElementTree import SubElement
    for service, member in (('mce', 'req_trigger_powerkey_event'), ('dsme', 'req_powerup'),
                            ('dsme', 'req_shutdown'), ('dsme', 'req_reboot')):
        SubElement(policy, 'deny', send_type='method_call', send_path=f'/com/nokia/{service}/request',
                   send_member=member)
    # Only the two existing wall-clock operations are available to clients.
    # The desktop has no cellular service, alarm queue API or backup interface.
    clock = dict(send_destination='com.nokia.time', send_type='method_call')
    SubElement(policy, 'deny', **clock)
    for method in ('get_wall_clock_info', 'wall_clock_settings'):
        SubElement(policy, 'allow', **clock, send_path='/com/nokia/time', send_interface='com.nokia.time',
                   send_member=method)
    SubElement(policy, 'deny', send_destination='com.nokia.csd.CSNet', send_type='method_call')


def config(data, *, station=False, audio=False):
    # Only the hardware module selection changes. In particular do not
    # rewrite PowerKey, TKLock or the display timing policy.
    require(sha(data) == PIN[CONFIG]['sha256'], 'wrong original mode configuration')
    selected = MODULES + (b';radiostates' if station else b'')
    if audio:
        selected = selected.replace(b'callstate;', b'callstate;audiorouting;')
    settings, count = re.subn(rb'^Modules=.*$', selected, data, flags=re.M)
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
            retail.include(PIN[path].get('source', '/'+path), path, executable=True)


def install(tree, *, station=False, audio=False):
    time_service.install(tree)
    tree.file(CONFIG, config(tree.resolve(ORIGINAL), station=station, audio=audio))


def verify(tree, meta):
    time_service.verify(tree, meta)
    for name, pin in PIN.items():
        key = ORIGINAL if name == CONFIG else name
        data = tree.resolve(key)
        require(meta['sources'].get(key) == dict(source=pin.get('source', '/'+name), sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'unexpected mode input '+name)
    import upstart
    station = ((meta.get('hardware') or {}).get('wcn739') in ('station', 'mobile', 'daily') or
               meta.get('upstart') in upstart.HAL_MODES)
    audio = upstart.supervised_audio(meta)
    require(tree.resolve(CONFIG) == config(tree.resolve(ORIGINAL), station=station, audio=audio), 'changed PR1.3 key or lock policy')
    peer = tree.resolve('bin/battery-hal')
    require(all(t in peer for t in (b'AddonIsReady', b'SetMultipleProperties', b'battery_state_changed',
                                     b'battery.charge_level.percentage', b'battery.charge_level.current',
                                     b'battery.charge_level.design', b'battery.voltage.current')) and
            b'com.nokia.bme.signal' not in tree.resolve('bin/power-context') and
            all(t in tree.resolve('init') for t in (b'HALD_DIRECT_ADDR', b'/bin/battery-hal',
                                                     b'/usr/lib/hal/hald-addon-bme')) and
            not {'usr/sbin/bme_RX-71', 'usr/lib/hwi/hw/rx71.so', 'usr/sbin/hald'} & tree.rows.keys(),
            'missing battery add-on or unexpected board control')
    modules = set(PIN)
    if audio:
        modules.add('usr/lib/mce/modules/libaudiorouting.so')
    if station:
        import wcn_station
        modules.add(wcn_station.MODULE)
    for directory in ('lib/dsme/', 'usr/lib/mce/modules/'):
        require({p for p in tree.rows if p.startswith(directory) and not stat.S_ISDIR(tree.rows[p].mode)}
                == {p for p in modules if p.startswith(directory)}, 'wrong modules under '+directory)
