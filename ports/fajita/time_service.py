"""Original PR1.3 wall clock on the offline system bus."""
import json
from pathlib import Path
import re
import stat

from image import require, sha

PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['time_service']
PROFILE = 'usr/share/timed/customization.data'
ORIGINAL = 'etc/timed.original'
PROGRAM = 'usr/bin/timed'
DEVICE = 'usr/lib/libfajita-time-device.so'
ZONE = 'Asia/Shanghai'
ZONE_FILE = '/usr/share/zoneinfo/'+ZONE


def customize(data):
    # No cellular time, automatic zone discovery or network clock on this
    # board. Resolve the same locale defaults as the existing RAM session.
    require(sha(data) == PIN[PROFILE]['sha256'], 'wrong original time profile')
    for key, value in ((b'format24', b'true'), (b'useNitz', b'false'), (b'autoTime', b'false'),
                       (b'guessTz', b'false'), (b'tz', ZONE.encode())):
        data, n = re.subn(rb'^(' + key + rb' *= *")[^"]*"', rb'\1' + value + b'"', data, flags=re.M)
        require(n == 1, 'unexpected time profile field')
    return data


def overlay_profile(retail):
    """The guest and screen-service must agree on local time before the first Calendar icon."""
    from core.pr13 import exclusions
    zone = retail.lookup(ZONE_FILE)
    profile = retail.lookup('/'+PROFILE)
    require(set(exclusions.CLOCK_ADAPTATIONS) == {PROFILE, 'etc/localtime'} and
            not retail.lookup('/etc/localtime') and zone and zone[1] == 0o100644 and
            profile and profile[1:] == (0o100644, PIN[PROFILE]['size']) and
            retail.resolve('/bin/ln')[0] == '/bin/busybox', 'unexpected retail time zone inputs')
    return customize(retail.read(f'cat "/{PROFILE}"').encode())


def select(retail):
    for path in PIN:
        if not path.startswith('lib/'):  # The ELF dependencies come from Retail.link_dependencies.
            retail.include('/'+path, ORIGINAL if path == PROFILE else path, path == PROGRAM)


def install(tree):
    tree.file(PROFILE, customize(tree.resolve(ORIGINAL)))
    tree.directory('var/cache/timed/aegis', 0o700)


def verify(tree, meta):
    for path, pin in PIN.items():
        name = ORIGINAL if path == PROFILE else path
        data = tree.resolve(name)
        source = pin.get('source', '/'+path)
        require(meta['sources'].get(name) == dict(source=source, sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'], 'unexpected time input '+name)
    require(tree.resolve(PROFILE) == customize(tree.resolve(ORIGINAL)) and
            tree.resolve('etc/localtime') == tree.resolve('usr/share/zoneinfo/Asia/Shanghai'),
            'wrong offline time or zone configuration')
    init, service, device = (tree.resolve(name) for name in ('init', 'bin/screen-service', DEVICE))
    require(b'/usr/bin/timed' in init and b'/usr/lib/libfajita-time-device.so' in init and
            not any(key in service for key in (b'com.nokia.time', b'get_wall_clock_info', b'wall_clock_settings')) and
            b'settimeofday' in device and b'/run/fajita' in device and b'clock_settime' not in device,
            'wrong time service or clock adapter')
    require({name for name in tree.rows if name.startswith('var/cache/timed/')} == {'var/cache/timed/aegis'}
            and tree.rows['var/cache/timed/aegis'].mode == stat.S_IFDIR | 0o700 and
            not any(name.endswith('/hwclock') for name in tree.rows),
            'unexpected hardware clock tool or saved time data')
