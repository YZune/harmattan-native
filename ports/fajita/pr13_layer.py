"""One pinned, read-only PR1.3 loop filesystem (and optional OverlayFS root) for 6T RAM sessions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from image import require, sha
import linux739
import time_service
from core.pr13 import dbus_subtractive, exclusions, first_use, identities, overlay_jobs
from tools.host import host_resources, host_work, retail_layer
from tools.host.newc import Tree

NAME = 'retail.z'
PLAN = 'etc/pr13.pages'
WHITEOUTS = 'etc/pr13.whiteouts'
BOARD_DIR = 'pr13-board'
OVERLAY_MODULE = 'modules/overlay.ko'
PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
SECONDS = 120
SPACE_GIB = retail_layer.WIRE_LIMIT / (1 << 30)
GAME_DIRS = tuple(item.path for item in exclusions.OPTIONAL_GAMES)
# Reproduced from PIN with e2fsprogs 1.47.4, independent of the descriptor
# and transport compression. Untrimmed images retain the original lock.
TRIMMED = dict(trimmed_sha256='3a5cac89f1a52721ab229e536a159579d0f4fe0b0fc2693e88874d790731807e',
               raw_bytes=1_447_034_880, excluded_files=2607, excluded_bytes=780_185_999)
LEGACY_TRIMMED = dict(trimmed_sha256='a4b3a792802849124926418adbb1b2ac0a5dcedab9ed7d738d14dcf4a0b689d1',
                      raw_bytes=1_447_034_880, excluded_files=2607, excluded_bytes=780_185_999)
MACHINE_ID = 'var/lib/dbus/machine-id'
MOUNTPOINTS = ('proc', 'sys', 'dev', 'dev/shm', 'run', 'tmp', 'home/user', 'bin', 'var/run/pulse',
               'usr/lib/fajita-gl', 'usr/lib/fajita-app-gl', 'usr/lib/fajita-mpi')
CSD_SCRIPT = 'usr/lib/csd/csd.sh'
RING_ACTIVATION = f'usr/share/dbus-1/services/{dbus_subtractive.RING_MANAGER}.service'
RCS = 'etc/init.d/rcS'
RCS_SHA256 = '5a65b71f945ec9f6296525fbcae41453ab7996e3bc0e25ca1fad92f28d7b370a'
ACTD_INDICATOR = 'usr/bin/act-dead-charging-indicator'
ACTD_SHA256 = 'b3902e5a1d3073c13a5bd72665ca9aa207b637a0ef8a619644f84e666fb3599c'
AEGIS_STATE = 'var/run/aegis-session'
ACTD_MARKER = 'tmp/ACT_DEAD'
CSD_GPRS = 'etc/default/csd-gprs'
CSD_GPRS_SHA256 = '4aff01f5a75779aeac0b49cacef29fb2b22fe96812bfb905e400b8a708ebdc91'
CSD_VARIANTS = 'usr/lib/csd/variant-settings/'
CSD_CALL = CSD_VARIANTS+'csd-call'
DAILY_CSD = {
    CSD_CALL: 'aca58e9fc01d721f15aed9a0b402cd8bd92464a870fe0ce5c2b37c99ce2f2584',
    'etc/default/csd-sms': '145ba975538d95aad13a2e7b85c09585a744ccb8c86d9cbec1d751d68579b8a7',
}
BOARD_EVENTS = dict(session='fajita-session-requested', mode='fajita-mode-ready',
                    sensors='fajita-sensors-ready', panel='fajita-x-ready',
                    desktop='fajita-desktop-ready')
# A paired check may only have the private image. Pin paths, modes and
# contents of the deterministic output, including unchanged parent directories.
LEGACY_POLICY_SHA256 = '8df72bebf6efc5223f13455b1a23e3b0426773a875ff6136c863010a76bfc408'
PREVIOUS_POLICY_SHA256 = '88ea71dfb70aa86eb391095356b4f1e761d849eb6120ee7172fc17bcff350aeb'
PREVIOUS_DAILY_POLICY_SHA256 = 'c94dd60b11b318594514dae521c846194eeace0392dcde0c0d155358a908e071'
POLICY_SHA256 = 'e4c711bb6c07c71d43ad219e47e52c6f93f280e03d09fa6b20e30e61d63e2651'
PRE_SPLIT_DAILY_POLICY_SHA256 = '4ab2c8d59f78e0dace0de997cea0d86ec0aea8045a1345283e39ad46ce4ee1b9'
PRE_DIAL_DAILY_POLICY_SHA256 = '4b2ff36eb022f030a2275fc3463a5be2320ed1b4036eab84b28c86e67d5b170b'
PRE_LAZY_DAILY_POLICY_SHA256 = 'a1d4d2474a959e6664db58ac03aa6b81534372eecc5ec70ab6cacfa40c5dfedd'
LAZY_CALL_UI_DAILY_POLICY_SHA256 = '9af43707abf7d2b1f63959a4554192c11ca8b3a7a0ba595b9e8c4711fcd2721e'
DAILY_POLICY_SHA256 = '2fb4df22e9d47cc920f625e3517664f5d4373ec26b6b7bc8f9d816071fcae079'
PRESTART_CALL_SHA256 = '51fa9070328071b4f0c1d7adf3f9682696c7374f83b3fb55fcb715e55ef55942'
DBUS_TRANSLATED = 43
HELPER_SHA256 = 'db7d15363eab7e2da95b19701aea57ab47c3424b202cfc9d5f2e2a334be2548e'


def _read_dbus_tree(retail) -> dict[str, bytes]:
    """Read all original retail D-Bus policies directly from the locked ext4."""
    files: dict[str, bytes] = {}
    for base in (dbus_subtractive.SYSTEM_CONF, dbus_subtractive.SESSION_CONF):
        files[base] = retail.read(f'cat "/{base}"').encode('utf-8')
    for directory in (dbus_subtractive.SYSTEM_D, dbus_subtractive.SESSION_D):
        listing = retail.listing('/' + directory.rstrip('/'))
        for name in sorted(listing):
            if name.endswith('.conf'):
                rel = directory + name
                files[rel] = retail.read(f'cat "/{rel}"').encode('utf-8')
    return files


def _system_info_inputs(retail):
    """The dispatcher must see the unmodified declaration and both original executables."""
    import desktop
    from core.pr13.retail import read_originals
    require(retail.lookup(dbus_subtractive.SYSTEM_INFO_HELPER) is None,
            'SystemInfo adapter would hide a retail file')
    service = retail.lookup(desktop.INFO_SOURCE)
    require(service and service[1] == 0o100644, 'missing original SystemInfo declaration')
    declaration = retail.read(f'cat "{desktop.INFO_SOURCE}"').encode()
    require(sha(declaration) == desktop.INFO_DIGEST and declaration.splitlines() ==
            [b'[D-BUS Service]', ('Name='+desktop.INFO_BUS).encode(), ('Exec=/'+desktop.SYSINFO).encode(),
             b'User=root'], 'unexpected original SystemInfo declaration')
    programs = {'/'+desktop.SYSINFO: desktop.PINS[desktop.SYSINFO], dbus_subtractive.RETAIL_HELPER: HELPER_SHA256}
    requests = []
    for path in programs:
        entry = retail.lookup(path)
        require(entry and entry[1] == 0o100755, 'missing original SystemInfo executable '+path)
        requests.append((path, entry[2]))
    require(read_originals(retail.fs, requests, hashes=True) == list(programs.values()),
            'changed retail SystemInfo service or launch helper')


def _touchsense_input(retail):
    """Verify the original parameter link used when no product key is available."""
    import feedback
    from core.pr13.retail import read_originals
    link = '/'+feedback.PARAM
    target = feedback.PINS[feedback.LINKS[feedback.PARAM]]
    original = retail.lookup(link)
    parameter = retail.lookup(target['source'])
    require(original and original[1:] == (0o120777, len(Path(target['source']).name)) and
            parameter and parameter[1:] == (0o100644, target['size']) and
            retail.resolve(link) == (target['source'], parameter[0], target['size']),
            'unexpected retail TouchSense parameter link or target')
    require(read_originals(retail.fs, [(parameter[0], target['size'])], hashes=True) == [target['sha256']],
            'changed retail TouchSense parameter file')


def _csd_switch(retail, path):
    """Change the last ENABLE assignment read by the locked CSD launcher."""
    if path == CSD_GPRS:
        pin, registry = CSD_GPRS_SHA256, exclusions.SCRIPT_ADAPTATIONS
    else:
        pin, registry = DAILY_CSD.get(path), exclusions.DAILY_ADAPTATIONS
    entry = retail.lookup('/'+path)
    variant = CSD_VARIANTS+path.rsplit('/', 1)[-1]
    require(pin and path in registry and entry and entry[1] == 0o100644 and
            (path == variant or retail.lookup('/'+variant) is None),
            'unexpected retail CSD defaults or variant '+path)
    data = retail.read(f'cat "/{path}"').encode()
    require(sha(data) == pin and data.count(b'\nENABLE=1\n') == 1, 'changed retail CSD switch '+path)
    return data.replace(b'\nENABLE=1\n', b'\nENABLE=0\n', 1)


def _offline_mce(retail, *, factory=False):
    import wcn_station
    config = wcn_station.RADIOS
    store = 'var/lib/mce'
    original = retail.lookup('/'+config)
    directory = retail.lookup('/'+store)
    require({config, store} == exclusions.MCE_ADAPTATIONS.keys() and
            original and original[1] == 0o100644 and directory and directory[1] == 0o40755 and
            not retail.listing('/'+store),
            'unexpected retail MCE defaults or state directory')
    original = retail.read(f'cat "/{config}"').encode()
    if factory:
        require(sha(original) == wcn_station.PINS[config][1], 'changed retail MCE defaults')
        return {}
    return {config: wcn_station.ram_radios(original)}


def _check_offline_mce(tree, *, compact=False, factory=False):
    import wcn_station
    if factory:
        require(compact and all(prefix+path not in tree.rows for prefix in ('', BOARD_DIR+'/')
                                for path in (wcn_station.RADIOS, wcn_station.ORIGINAL)),
                'resident must read retail MCE defaults from the lower filesystem')
    elif compact:
        require(wcn_station.ORIGINAL not in tree.rows and wcn_station.RADIOS not in tree.rows,
                'unexpected outer MCE defaults')
        # The board policy digest authenticates the guest's exact defaults.
        expected = tree.resolve(BOARD_DIR+'/'+wcn_station.RADIOS)
    else:
        expected = wcn_station.ram_radios(tree.resolve(wcn_station.ORIGINAL))
    for prefix in ('', BOARD_DIR+'/'):
        name = prefix+wcn_station.RADIOS
        if not factory and (prefix or not compact):
            require(name in tree.rows and tree.rows[name].mode == 0o100644 and tree.rows[name].data == expected,
                    'wrong offline MCE defaults in '+name)
        store = prefix+'var/lib/mce'
        require(not any(p == store or p.startswith(store+'/') for p in tree.rows),
                'unexpected preloaded MCE state')


def _policy_mode(path):
    return {CSD_SCRIPT: 0o755, RCS: 0o740}.get(path, 0o644)


def _offline_rcs(retail):
    entry = retail.lookup('/'+RCS)
    require(RCS in exclusions.SCRIPT_ADAPTATIONS and entry and entry[1] == 0o100000 | _policy_mode(RCS),
            'missing or unsafe original rcS')
    data = retail.read(f'cat "/{RCS}"').encode()
    require(sha(data) == RCS_SHA256, 'changed original rcS')
    return overlay_jobs.rcs(data)


def _session_inputs(retail):
    from core.pr13.retail import read_originals
    for path, mode in (('/var/run', 0o40755), ('/var/tmp', 0o41777), ('/var/lib/upstart', 0o40755)):
        entry = retail.lookup(path)
        require(entry and entry[1] == mode, 'unsafe original session directory '+path)
    require(all(retail.lookup('/var/lib/upstart/'+name) is None for name in ('events.log', 'log_to_file')),
            'preloaded retail Upstart log')
    require(retail.lookup('/'+AEGIS_STATE) is None, 'preloaded retail session settings')
    entry = retail.lookup('/'+ACTD_INDICATOR)
    require(entry and entry[1] == 0o100755 and
            read_originals(retail.fs, [(entry[0], entry[2])], hashes=True) == [ACTD_SHA256],
            'unexpected original charging indicator')


def _check_job_guards(retail=None, *, daily=False):
    """Keep each original offline guard effective in the merged guest."""
    import desktop
    import upstart
    # The original no-bme fallback emits BME_OK. Its only consumers can
    # wipe data or enable swap. runlevel-switch could start charging mode.
    require({'etc/init/check_wipe.conf', 'etc/init/enable-swap.conf', 'etc/init/bme.conf',
             'etc/init/runlevel-switch.conf'}
            <= exclusions.EXCLUDED_JOBS.keys(), 'missing PR1.3 offline job isolation')
    # Runtime /dev and /sys are isolated tmpfs mounts. Neither a bound
    # console nor the serial flag may reach the retail ttyS0 job.
    mounts = {'dev', 'tmp', 'sys', 'sys/class', 'sys/class/backlight'}
    targets = (upstart.OVERLAY_RUNTIME - mounts) | {dst for _, dst in upstart.overlay_bindings(daily=daily)}
    require('dev' in upstart.OVERLAY_RUNTIME and b'/device/rd-flags' not in desktop.MODEL_VALUE and
            not any(dst in ('dev', 'dev/ttyS0', desktop.MODEL) or desktop.MODEL.startswith(dst+'/')
                    for dst in targets), 'unexpected PR1.3 serial console access')
    for branch, kind in (('security', 'securityfs'), ('debug', 'debugfs')):
        path = 'sys/kernel/'+branch
        require(not any(dst in ('sys', 'sys/kernel', path) or dst.startswith(path+'/') for dst in targets),
                f'unexpected PR1.3 {kind} mount')
    # /tmp is volatile. The private /sys exposes no N9 LPM device.
    require({'tmp', 'sys'} <= upstart.OVERLAY_RUNTIME, 'missing PR1.3 guest mounts')
    for path in (ACTD_MARKER, 'sys/class/backlight/display0/device/lpm', ACTD_INDICATOR, AEGIS_STATE, 'var/tmp', RCS):
        require(not any(dst == path or path.startswith(dst+'/') or dst.startswith(path+'/') for dst in targets),
                'conflicting PR1.3 session mount '+path)
    for path in ('usr/bin/libcreds-audit', 'sbin/klogd', 'sbin/syslogd', 'usr/sbin/sshd', 'usr/sbin/sim-snitch',
                 'etc/init.d/rich-core-dumps', 'usr/bin/crash-reporter-daemon', 'usr/bin/bugreporter-daemon'):
        require((retail is None or retail.lookup('/'+path) is None) and
                not any(path == dst or path.startswith(dst+'/') for dst in targets),
                'unexpected optional PR1.3 program '+path)


def _check_ring_activation(retail):
    """The full root supplies the ring manager and its session activation."""
    from core.pr13.retail import read_originals
    import message_bus
    name = dbus_subtractive.RING_MANAGER
    service = '/'+RING_ACTIVATION
    entry = retail.lookup(service)
    command = retail.read(f'cat "{service}"')
    require(RING_ACTIVATION in exclusions.DAILY_ADAPTATIONS and entry and entry[1] == 0o100644 and command ==
            f'[D-BUS Service]\nName={name}\nExec=/usr/lib/telepathy/telepathy-ring\n\n',
            'wrong retail Telepathy ring activation')
    for path, mode in (('usr/lib/telepathy/telepathy-ring', 0o100755),
                       ('usr/lib/mission-control-plugins.0/mcp-ring-tel-ring.so', 0o100644),
                       ('usr/share/telepathy/managers/ring.manager', 0o100644)):
        entry = retail.lookup('/'+path)
        require(entry and entry[1] == mode and
                read_originals(retail.fs, [(entry[0], entry[2])], hashes=True) == [message_bus.PHONE[path]],
                'wrong retail Telepathy account input '+path)
    return command.replace('Exec=', 'Exec=/bin/telephony --activate-ring ', 1).encode()


def _ohm_policy(retail):
    """Keep the same retail decision rules and console isolation as the board desktop."""
    import sysuid
    path = sysuid.DRES
    entry = retail.lookup('/'+path)
    require(path in exclusions.OHM_ADAPTATIONS and entry and entry[1] == 0o100644,
            'unexpected OHM decision policy')
    return {path: sysuid.rules(retail.read(f'cat "/{path}"').encode())}


OHM_RESOURCE = 'etc/ohm/plugins.d/resource.ini'
OHM_RESOURCE_SHA256 = 'd6cd25bf765d41f92f88cff41373527aac18460e1c4c09eed9100388a8cc2691'


def _ohm_resource(retail):
    """Omit the retail call credential rule so daily RAM uses default = accept."""
    entry = retail.lookup('/'+OHM_RESOURCE)
    require(OHM_RESOURCE in exclusions.DAILY_ADAPTATIONS and entry and entry[1] == 0o100644,
            'unexpected OHM resource policy')
    data = retail.read(f'cat "/{OHM_RESOURCE}"').encode()
    require(sha(data) == OHM_RESOURCE_SHA256 and data.count(b'\nclasses = call\ncall = creds:Cellular\n') == 1,
            'changed retail OHM resource policy')
    return {OHM_RESOURCE: data.replace(b'\nclasses = call\ncall = creds:Cellular\n', b'\n', 1)}


HOME_LAZY = b'    <allow_lazy_shutdown binary_path="/usr/bin/meegotouchhome"/>\n'
CALL_UI_ENTRY = b'    <application name="call-ui" service="Com.Nokia.Telephony.CallUi" priority="1"/>\n'
CALL_UI_LAZY = b'    <allow_lazy_shutdown binary_path="/usr/bin/call-ui"/>\n'


def _standby_policy(retail, *, daily, call_mode='boosted'):
    """Keep the retail priority order, invoker and D-Bus activation files."""
    from core.pr13 import first_use
    import upstart

    require(call_mode in ('boosted', 'lazy', 'omitted') and (daily or call_mode == 'boosted'),
            'invalid CallUi standby mode')
    path = upstart.PRESTART
    source, size, digest = first_use.INPUTS[path]
    entry = retail.lookup(source)
    require(path in exclusions.STANDBY_ADAPTATIONS and entry and entry[1:] == (0o100644, size),
            'missing retail standby declaration')
    data = retail.read(f'cat "{source}"').encode()
    require(sha(data) == digest and data.count(CALL_UI_ENTRY) == 1, 'unexpected retail standby applications')
    entries = upstart.standby_entries(data)
    if call_mode != 'boosted':
        # Retained only to validate archived pre-booster daily/resident images.
        entries = entries.replace(CALL_UI_ENTRY, b'')
        if call_mode == 'lazy':
            require(entries.count(HOME_LAZY) == 1, 'unexpected lazy shutdown list')
            entries = entries.replace(HOME_LAZY, HOME_LAZY + CALL_UI_LAZY, 1)
    else:
        # Both retail names select the same prestarted M-booster client.
        # Neither the activation files nor the client need a board copy.
        for name in ('Com.Nokia.Telephony.CallUi', 'org.freedesktop.Telepathy.Client.CallUi'):
            service = '/usr/share/dbus-1/services/'+name+'.service'
            command = f'[D-BUS Service]\nName={name}\nExec=/usr/bin/invoker --type=m /usr/bin/call-ui -prestart\n'
            require(retail.read(f'cat "{service}"') == command, 'wrong CallUi standby activation')
    return {path: entries}


def _policy_files(retail, *, standby=True, daily=False, factory=False, split_gprs=True, call_mode='boosted'):
    """Project the registered 6T overrides onto the retail layer."""
    _check_job_guards(retail, daily=daily)
    _session_inputs(retail)
    for path in exclusions.whiteout_paths(resident=factory):
        parent, name = path.rsplit('/', 1)
        require(name in retail.listing('/'+parent), 'missing retail exclusion '+path)
    import upstart
    names = (*(overlay_jobs.DAILY_INPUTS if daily else overlay_jobs.INPUTS), 'etc/passwd', 'etc/group', CSD_SCRIPT)
    retail.prefetch(f'cat "/{path}"' for path in names)
    files = {path: retail.read(f'cat "/{path}"').encode() for path in names}
    # The merged root already has all retail modules in their original location.
    command = upstart.OVERLAY_PULSE_COMMAND
    jobs = overlay_jobs.project(files, pulse_command=command, daily=daily,
                                zone_file=time_service.ZONE_FILE if standby else None, **BOARD_EVENTS)
    accounts = identities.project_accounts(files['etc/passwd'], files['etc/group'])
    _system_info_inputs(retail)
    _touchsense_input(retail)
    bus = dbus_subtractive.project_dbus_tree(_read_dbus_tree(retail), jobs=jobs, offline=not daily,
                                             daily=daily, system_info=True, volume_keys=standby,
                                             split_gprs=split_gprs)
    require(dbus_subtractive.NETWORK_MANAGER_POLICY in bus and
            dbus_subtractive.NETWORK_MANAGER_POLICY in exclusions.DBUS_ADAPTATIONS,
            'missing offline ICD2 NetworkManager owner handoff')
    # Keep retail plugin discovery and every other plugin's defaults.
    scripts = {CSD_SCRIPT: upstart.csd_script(files[CSD_SCRIPT], modem=daily), CSD_GPRS: _csd_switch(retail, CSD_GPRS),
               RCS: _offline_rcs(retail)}
    if standby:
        scripts[time_service.PROFILE] = time_service.overlay_profile(retail)
        scripts.update(_ohm_policy(retail))
    if daily:
        scripts.update({path: _csd_switch(retail, path) for path in DAILY_CSD})
        scripts.update(_ohm_resource(retail))
        grants = dbus_subtractive.DAILY_CELLULAR | {dbus_subtractive.SYSTEM_D+'aegis.mce.conf'}
        require(grants <= bus.keys() and grants <= exclusions.DAILY_ADAPTATIONS.keys(),
                'missing radio policy handoff')
        path = first_use.ACTIVATION
        scripts[RING_ACTIVATION] = _check_ring_activation(retail)
        require(path in exclusions.DAILY_ADAPTATIONS, 'unregistered Mission Control handoff')
        scripts[path] = upstart.mission_activation(retail.read(f'cat "/{path}"').encode())
    standby_files = _standby_policy(retail, daily=daily, call_mode=call_mode) if standby else {}
    return jobs | accounts | bus | scripts | _offline_mce(retail, factory=factory) | standby_files


def _whiteouts(*, resident=False, legacy_resident=False):
    return ('\n'.join(exclusions.whiteout_paths(resident=resident, legacy_resident=legacy_resident))+'\n').encode('ascii')


def mask_counts(*, resident=False, legacy_resident=False):
    masks = _whiteouts(resident=resident, legacy_resident=legacy_resident)
    return dict(whiteouts=masks.count(b'\n'), whiteouts_sha256=sha(masks))


def legacy_resident_masks(meta):
    """True only for archived pre-booster resident builds that masked CallUi."""
    if not (meta.get('hardware') or {}).get('resident'):
        return False
    overlay = meta.get('pr13_overlay') or {}
    prestart = (meta.get('entries') or {}).get(f'{BOARD_DIR}/etc/prestart/nokia.conf', {})
    return (overlay.get('whiteouts_sha256') == mask_counts(resident=True, legacy_resident=True)['whiteouts_sha256']
            and prestart.get('sha256') != PRESTART_CALL_SHA256)


def overlay_counts(*, daily=False, lifecycle=True, resident=False, legacy_resident=False):
    """The manifest cannot select its own policy inventory."""
    return dict(**mask_counts(resident=resident, legacy_resident=legacy_resident),
                dbus_translated=DBUS_TRANSLATED, dbus_overrides=DBUS_TRANSLATED + 4,
                upstart_overrides=len(overlay_jobs.DAILY_INPUTS if daily else overlay_jobs.INPUTS)-int(not lifecycle))


PRE_SPLIT_LOCAL_SHA256 = '4470703d38ab44389a3d3c86c3ba2a16e38850251d309b822e15b5df5dbed8b9'


def verify_original(rootfs, meta):
    """Rebuild the file decisions from the locked ext4, independent of the boot archive."""
    from core.pr13.retail import Retail
    import upstart
    retail = Retail(rootfs, PIN)
    daily = upstart.daily_desktop(meta)
    upstart.check_overlay_targets(retail, daily=daily, slide=meta.get('keyboard_slide', False))
    local = meta['entries'].get(BOARD_DIR+'/'+dbus_subtractive.SYSTEM_LOCAL, {})
    files = _policy_files(retail, daily=daily, split_gprs=local.get('sha256') != PRE_SPLIT_LOCAL_SHA256,
                          factory=(meta.get('hardware') or {}).get('resident', False),
                          standby=meta['pr13_overlay'].get('boot_files') == 1)
    if not lifecycle(meta):
        files = {path: data for path, data in files.items() if path != overlay_jobs.LAUNCHER_SIGNAL}
    entries = meta['entries']
    if daily and f'{BOARD_DIR}/{OHM_RESOURCE}' not in entries:
        files = {path: data for path, data in files.items() if path != OHM_RESOURCE}
        if upstart.PRESTART in files:
            files.update(_standby_policy(retail, daily=True, call_mode='omitted'))
    elif daily and upstart.PRESTART in files:
        for mode in ('lazy', 'omitted'):
            candidate = _standby_policy(retail, daily=True, call_mode=mode)[upstart.PRESTART]
            if entries.get(f'{BOARD_DIR}/{upstart.PRESTART}') == dict(
                    mode=oct(0o100000 | _policy_mode(upstart.PRESTART)),
                    size=len(candidate), sha256=sha(candidate)):
                files[upstart.PRESTART] = candidate
                break
    for path, data in files.items():
        require(entries.get(f'{BOARD_DIR}/{path}') ==
                dict(mode=oct(0o100000 | _policy_mode(path)), size=len(data), sha256=sha(data)),
                'unexpected PR1.3 board projection '+path)
    return len(files)


def _pulse_files(tree, reference, *, adapted=False):
    import pulse_service as pulse
    prefix = BOARD_DIR+'/'
    tree.file(prefix+pulse.PROFILE, pulse.profile(True))
    tree.file(prefix+pulse.SPEAKER, reference if adapted else pulse.steps(reference))
    tree.link(prefix+pulse.ROUTE, '/'+prefix+pulse.SPEAKER, relative=True)


def _credential_links(tree):
    for path in ('/usr/bin/aegis-session', dbus_subtractive.SYSTEM_INFO_HELPER):
        tree.link(BOARD_DIR+path, '/'+BOARD_DIR+'/usr/bin/aegis-exec', relative=True)


PRE_SPLIT_RESIDENT_POLICY_SHA256 = 'dd13649e713985db2297efcd4470ad593616c11aa08a8ec22455794315f3cecb'
PRE_DIAL_RESIDENT_POLICY_SHA256 = '9248ba69c740994f58f1152b888f4e2811255e41ffa9c4c1b7276a44642e3407'
PRE_LAZY_RESIDENT_POLICY_SHA256 = '7e4dcb87ff9f6d28174ebc44b67b3f851a4cd5e8433b0792a432a21f826fe8ed'
LAZY_CALL_UI_RESIDENT_POLICY_SHA256 = 'd1f0d8fc576263e8fa950162c05e66afe2e69ff7af6d16fd5c94a9421b12bf92'
RESIDENT_POLICY_SHA256 = '48d975a8d42a537a012918168698ebd8a9d9e99b6ee0ded876b51b96d93d720d'


def _check_board(tree, run_id, *, standby=True, daily=False, compact=False, current=True, power=None):
    """Reject extra overrides, links, devices and unexpected directory modes."""
    import desktop
    import pulse_service
    import upstart
    _check_job_guards(daily=daily)
    require(ACTD_MARKER not in tree.rows and AEGIS_STATE not in tree.rows, 'preloaded PR1.3 session state')
    _check_offline_mce(tree, compact=compact, factory=power is not None)
    policy = Tree()
    expected = Tree()
    prefix = BOARD_DIR+'/'
    for name, entry in tree.rows.items():
        if entry.mode == 0o40755 or name.startswith(prefix+'etc/pulse/'):
            continue
        if name.startswith(prefix+'etc/') or name in (prefix+CSD_SCRIPT, prefix+first_use.ACTIVATION, prefix+RING_ACTIVATION,
                                                      prefix+time_service.PROFILE, prefix+CSD_CALL):
            mode = _policy_mode(name[len(prefix):])
            require(entry.mode == 0o100000 | mode, 'invalid PR1.3 board policy type '+name)
            policy.file(name[len(prefix):], entry.data, mode)
            expected.file(name, entry.data, mode)
    live = daily and current and b'/usr/share/dbus-1/system-services/com.nokia.eap.service' in tree.resolve(
        prefix+'usr/bin/aegis-exec')
    dial = live and (prefix + OHM_RESOURCE) in tree.rows
    prestart = tree.resolve(prefix + upstart.PRESTART) if (prefix + upstart.PRESTART) in tree.rows else b''
    boosted = dial and CALL_UI_ENTRY in prestart
    lazy = dial and not boosted and CALL_UI_LAZY.strip() in prestart
    if power is not None:
        import resident
        require(current and daily and compact, 'invalid resident policy')
        resident.install_overlay(expected, power, program=tree.resolve(resident.PROGRAM))
        pin = (RESIDENT_POLICY_SHA256 if boosted else LAZY_CALL_UI_RESIDENT_POLICY_SHA256 if lazy
               else PRE_LAZY_RESIDENT_POLICY_SHA256 if dial
               else PRE_DIAL_RESIDENT_POLICY_SHA256 if live else PRE_SPLIT_RESIDENT_POLICY_SHA256)
    elif current:
        pin = (DAILY_POLICY_SHA256 if boosted else LAZY_CALL_UI_DAILY_POLICY_SHA256 if lazy
               else PRE_LAZY_DAILY_POLICY_SHA256 if dial
               else PRE_DIAL_DAILY_POLICY_SHA256 if live
               else PRE_SPLIT_DAILY_POLICY_SHA256 if daily else POLICY_SHA256)
    else:
        pin = PREVIOUS_DAILY_POLICY_SHA256 if daily else PREVIOUS_POLICY_SHA256 if standby else LEGACY_POLICY_SHA256
    require(sha(json.dumps(policy.manifest(), sort_keys=True).encode()) == pin,
            'wrong PR1.3 board policy files')
    for path in MOUNTPOINTS:
        expected.directory(prefix+path)
    for path, data in upstart.setup_files('configured').items():
        expected.file(prefix+path, data)
    expected.file(prefix+MACHINE_ID, (sha(run_id.encode())[:32]+'\n').encode())
    expected.file(prefix+desktop.MODEL, desktop.MODEL_VALUE)
    if compact:
        speaker = tree.resolve(prefix+pulse_service.SPEAKER)
        require(pulse_service.REFERENCE not in tree.rows and sha(speaker) == pulse_service.SPEAKER_SHA256,
                'wrong OverlayFS speaker profile')
        _pulse_files(expected, speaker, adapted=True)
    else:
        _pulse_files(expected, tree.resolve(pulse_service.REFERENCE))
    _credential_links(expected)
    # The ARM ABI and executable header are checked in upstart.verify_overlay.
    shim = prefix+'usr/bin/aegis-exec'
    require(shim in tree.rows and all(value.encode() in tree.rows[shim].data for value in (
        desktop.INFO_SOURCE, '/'+desktop.SYSINFO, dbus_subtractive.RETAIL_HELPER,
        Path(dbus_subtractive.SYSTEM_INFO_HELPER).name, 'DBUS_STARTER_BUS_TYPE=system',
        '/'+AEGIS_STATE, 'MALLOC_TRIM_THRESHOLD_', 'ulimit.stack_size')),
        'missing PR1.3 SystemInfo dispatch, retail fallback or session settings')
    expected.file(shim, tree.rows[shim].data, 0o755)
    actual = {name: row for name, row in tree.rows.items() if name == BOARD_DIR or name.startswith(prefix)}
    require(actual == expected.rows, 'unexpected PR1.3 board overrides')


def _layer_meta_path(source: Path) -> Path:
    return source.with_suffix(source.suffix + '.json')


def overlay_input(args):
    """Prefer explicitly selected inputs. Never write to the package or source directory."""
    source = getattr(args, 'pr13_layer', None) or os.environ.get('HARMATTAN_PR13_LAYER')
    if source:
        require(Path(source).is_file(), 'missing selected PR1.3 layer')
        return Path(source), None
    packaged = args.packages/NAME
    if os.path.lexists(packaged) or os.path.lexists(_layer_meta_path(packaged)):
        require(packaged.is_file(), 'incomplete packaged PR1.3 layer')
        return packaged, None
    base = getattr(args, 'compare_with', None) or args.out
    cache = Path(os.environ.get('HARMATTAN_PR13_CACHE') or base.resolve().parent/'.harmattan-pr13')
    if os.path.lexists(cache):
        host_work.private(cache, directory=True)
        source = cache/NAME
        descriptor = _layer_meta_path(source)
        if os.path.lexists(source) or os.path.lexists(descriptor):
            require(source.is_file() and not source.is_symlink() and
                    descriptor.is_file() and not descriptor.is_symlink(), 'incomplete cached PR1.3 layer')
            return source, None
    require(not cache.resolve().is_relative_to(args.out.resolve()) and
            not cache.resolve().is_relative_to(args.packages.resolve()) and
            host_resources.volume(cache).stat().st_dev == host_resources.volume(args.out).stat().st_dev,
            'use a private PR1.3 cache outside the output and packages on the output volume')
    return None, cache


def cache_trim(cache, published, prepared):
    """Share the sealed, verified image-store object. Keep the trim descriptor beside it."""
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    host_work.private(cache, directory=True)
    descriptor = _layer_meta_path(cache/NAME)
    os.link(_layer_meta_path(prepared), descriptor)
    try:
        os.link(published, cache/NAME)
    except BaseException:
        descriptor.unlink()
        raise


def pack_layer(rootfs: Path, out: Path, *, full: bool) -> dict:
    companion = _layer_meta_path(out)
    require(not os.path.lexists(out) and not os.path.lexists(companion),
            'expected a fresh layer and descriptor path')
    # A private clone and a cleaned sparse image may each need up to 4 GiB.
    scratch = 0 if full else 2 * retail_layer.SIZE / host_resources.GIB
    with host_resources.reserve_space(out, SPACE_GIB + scratch, retained=SPACE_GIB):
        if full:
            return retail_layer.pack(rootfs, out, PIN, size=retail_layer.SIZE) | dict(retail_sha256=PIN)
        with host_work.session(out.parent) as work:
            pending = work/NAME
            info = retail_layer.pack_trimmed(rootfs, pending, PIN, exclude=GAME_DIRS)
            _check_trimmed(info)
            descriptor = work/'layer.json'
            descriptor.write_text(json.dumps(info, indent=2, sort_keys=True) + '\n')
            descriptor.chmod(0o600)
            os.link(descriptor, companion)
            try:
                os.link(pending, out)
            except BaseException:
                companion.unlink()
                raise
            return info


def _check_trimmed(info, *, existing=False):
    """Only an existing image may match the pre-timestamp-repair lock."""
    locks = (TRIMMED, LEGACY_TRIMMED) if existing else (TRIMMED,)
    for lock in locks:
        expected = lock | dict(retail_sha256=PIN, excluded_games=sorted(GAME_DIRS),
                               page_count=lock['raw_bytes'] // retail_layer.PAGE)
        if isinstance(info, dict) and all(type(info.get(k)) is type(v) and info[k] == v
                                          for k, v in expected.items()):
            return lock
    raise ValueError('unexpected PR1.3 trim identity or exclusions. Rebuild with e2fsprogs 1.47.4 or --full')


def _inspect_layer(source: Path, *, lock: dict | None, observe=None):
    with source.open('rb') as stream:
        if lock is None:
            return retail_layer.inspect(stream, PIN, size=retail_layer.SIZE, observe=observe)
        require(lock is TRIMMED or lock is LEGACY_TRIMMED, 'untrusted PR1.3 trim lock')
        plan, info = retail_layer.inspect(stream, PIN, size=lock['raw_bytes'],
                                          expected_raw_sha256=lock['trimmed_sha256'], observe=observe)
        return plan, info | lock | dict(excluded_games=sorted(GAME_DIRS))


def stage(source, folder, tree, *, meta_path: Path | None = None, observe=None):
    target = folder/NAME
    require(source.is_file() and 0 < source.stat().st_size <= retail_layer.WIRE_LIMIT, 'wrong retail input')
    descriptor = None
    lock = None
    companion = meta_path or _layer_meta_path(source)
    if meta_path is not None or os.path.lexists(companion):
        require(companion.is_file() and companion.stat().st_size < 4096, 'invalid retail layer descriptor')
        descriptor = json.loads(companion.read_bytes())
        require(isinstance(descriptor, dict), 'invalid retail layer descriptor')
        if 'trimmed_sha256' in descriptor:
            lock = _check_trimmed(descriptor)
        else:
            # --full prints a page count. Older full manifests omit it.
            require(descriptor.get('retail_sha256') == PIN and descriptor.get('raw_bytes') == retail_layer.SIZE and
                    descriptor.pop('page_count', retail_layer.MAX_PAGES) == retail_layer.MAX_PAGES,
                    'invalid full retail layer descriptor')
    import image_store
    # Inspect a private copy. Publish only after transport and plan agree.
    with host_work.session(folder) as work:
        pending = work/NAME
        if not image_store.clone_private(source, pending):
            with source.open('rb') as stream, pending.open('xb') as output:
                os.fchmod(output.fileno(), 0o600)
                shutil.copyfileobj(stream, output)
        plan, info = _inspect_layer(pending, lock=lock, observe=observe)
        require(descriptor is None or descriptor == info, 'PR1.3 layer descriptor does not match transport')
        tree.file(PLAN, plan, 0o400)
        os.link(pending, target)
        return info


def stage_overlay(source, folder, tree, retail, *, overlay_module: Path, offline: bool = True, observe=None):
    """Stage a subtractive OverlayFS RAM root over the trimmed (or full) PR1.3 layer."""
    import desktop
    import moduleinfo
    import packages
    import pulse_service
    require(type(offline) is bool and (offline or {'bin/mobile', 'usr/lib/libfajita-uim.so',
            'usr/lib/libfajita-ssc.so'} <= tree.rows.keys()), 'expected offline RAM or daily radio adapters')
    ko_bytes = packages.overlay_module(overlay_module)
    ko_info = moduleinfo.validate(OVERLAY_MODULE, ko_bytes, linux739.RELEASE)
    require(not ko_info.depends, f'overlay.ko must have no dependencies, found {ko_info.depends}')
    tree.file(OVERLAY_MODULE, ko_bytes, 0o644)

    layer_info = stage(source, folder, tree, observe=observe)
    import resident
    factory = resident.PROGRAM in tree.rows
    whiteouts = _whiteouts(resident=factory)
    tree.file(WHITEOUTS, whiteouts, 0o400)
    require(not factory or not offline, 'resident overlay requires the daily adapters')
    overrides = _policy_files(retail, daily=not offline, factory=factory)
    tree.directory(BOARD_DIR, 0o755)
    for rel, content in sorted(overrides.items()):
        tree.file(f'{BOARD_DIR}/{rel}', content, _policy_mode(rel))
    _check_offline_mce(tree, compact=True, factory=factory)
    _pulse_files(tree, retail.read(f'cat "/{pulse_service.REFERENCE}"').encode())
    _credential_links(tree)
    tree.file(f'{BOARD_DIR}/{MACHINE_ID}', tree.resolve(MACHINE_ID))
    # The retail SystemInfo process reads this one public key in its own
    # /var. Neither the N9 CAL partition nor the board's /var is mounted.
    require(desktop.MODEL in tree.rows and tree.rows[desktop.MODEL].mode == 0o100644 and
            tree.resolve(desktop.MODEL) == desktop.MODEL_VALUE, 'wrong 6T SystemInfo cache')
    tree.file(f'{BOARD_DIR}/{desktop.MODEL}', tree.resolve(desktop.MODEL))

    # Ensure standard runtime mountpoints exist inside the board lowerdir.
    for d in MOUNTPOINTS:
        tree.directory(f'{BOARD_DIR}/{d}', 0o755)

    overlay_meta = {
        'boot_files': 1,
        'lifecycle': 1,
        'overlay_module_sha256': sha(ko_bytes),
        'whiteouts': whiteouts.count(b'\n'),
        'whiteouts_sha256': sha(whiteouts),
        'dbus_translated': sum(1 for k in overrides if k.startswith(('etc/dbus-1/system.d/', 'etc/dbus-1/session.d/'))),
        'dbus_overrides': sum(path.startswith('etc/dbus-1/') for path in overrides),
        'upstart_overrides': len(overlay_jobs.INPUTS if offline else overlay_jobs.DAILY_INPUTS),
        'excluded_games': layer_info.get('excluded_games', []),
        'offline': offline,
    }
    return layer_info, overlay_meta


def bindings(tree, retail, probe):
    import media_pack
    from core.pr13.media_actions import ALIAS
    paths = media_pack.paths(retail, lambda p: p in retail.origins or p in tree.rows, probe=probe)
    for path in paths:
        require(path not in tree.rows, 'unexpected media collision')
    require(ALIAS not in tree.rows, 'unexpected magic database link')
    tree.directory('usr/share/file')
    tree.directory('usr/share/misc')
    return list(paths)


def lifecycle(meta):
    """The projected launcher and synchronous session stop were introduced together."""
    overlay = meta['pr13_overlay']
    if 'lifecycle' not in overlay:
        return False
    require(type(overlay['lifecycle']) is int and overlay['lifecycle'] == 1 and
            type(overlay.get('boot_files')) is int and overlay['boot_files'] == 1,
            'invalid PR1.3 OverlayFS lifecycle')
    return True


def _validated_layer(meta):
    layer = meta['pr13_layer']
    hw = meta.get('hardware') or {}
    from core.pr13.media_actions import mounts
    probe = meta.get('probe') == 'media'
    overlay = meta.get('pr13_overlay')
    daily = hw.get('wcn739') == 'daily'
    if 'pr13_overlay' in meta:
        import upstart
        upstart.check_mode(meta)
        require(isinstance(overlay, dict) and not probe, 'invalid PR1.3 OverlayFS session')
    else:
        require(not daily and meta.get('mode') == ('ui-check' if probe else 'panel') and
                (probe or 'probe' not in meta), 'invalid read-only layer session')
    require('pr13_media' not in meta and isinstance(layer, dict) and (not probe or 'media' in layer) and
            ('media' not in layer or layer['media'] == list(mounts(probe))) and
            meta.get('kernel_release') == linux739.RELEASE and
            meta.get('retail_sha256') == PIN and hw.get('desktop') and hw.get('mcompositor') and
            hw.get('wifi') is False and (daily or set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'}) and
            not any(key in meta for key in ('companion', 'live_session', 'hot_time',
                                            'maintenance', 'rescue_copy', 'performance', 'camera')) and
            layer.get('retail_sha256') == PIN and
            layer.get('page_bytes') == retail_layer.PAGE and
            type(layer.get('raw_bytes')) is int and
            0 < layer['raw_bytes'] <= retail_layer.SIZE and
            layer['raw_bytes'] % retail_layer.PAGE == 0 and
            type(layer.get('nonempty_page_bytes')) is int and
            0 < layer['nonempty_page_bytes'] <= layer['raw_bytes'] and
            layer['nonempty_page_bytes'] % retail_layer.PAGE == 0 and
            type(layer.get('bytes')) is int and 0 < layer['bytes'] <= retail_layer.WIRE_LIMIT and
            all(re.fullmatch('[0-9a-f]{64}', layer.get(k, '')) for k in ('sha256', 'plan_sha256')),
            'expected a paired PR1.3 RAM desktop')
    lock = None
    if 'trimmed_sha256' in layer:
        lock = _check_trimmed(layer, existing=True)
    else:
        require(layer['raw_bytes'] == retail_layer.SIZE and
                not {'page_count', 'excluded_games', 'excluded_files', 'excluded_bytes'}.intersection(layer),
                'unexpected PR1.3 full layer metadata')
    desc = hw.get('rom', {})
    if hw.get('resident'):
        import rom
        require(daily and overlay is not None and lifecycle(meta) and lock == TRIMMED and
                layer['bytes'] <= rom.OVERLAY_SIZE - rom.BANK_SIZE and
                (layer['bytes'], layer['sha256']) == (desc.get('layer_bytes'), desc.get('layer_sha256')),
                'resident ROM requires a matching trimmed retail layer')
    else:
        require('layer_bytes' not in desc and 'layer_sha256' not in desc, 'unexpected ROM lower')
    if overlay is not None:
        import packages
        counts = overlay_counts(daily=daily, lifecycle=lifecycle(meta), resident=hw.get('resident', False),
                                legacy_resident=legacy_resident_masks(meta))
        slim = 'boot_files' in overlay
        # Earlier overlay images paired only a radio-free panel. The five UI
        # scripts and the daily panel require the current outer file layout.
        require(set(overlay) <= set(counts) | {'overlay_module_sha256', 'offline', 'excluded_games'} |
                ({'boot_files', 'references', 'board_inputs', 'lifecycle'} if slim else set()) and
                (slim or (not daily and meta['mode'] == 'panel')) and
                (not slim or (type(overlay['boot_files']) is int and overlay['boot_files'] == 1 and
                              not {'angry_birds', 'meego_terminal'}.intersection(meta))) and
                all(type(overlay.get(k)) is type(v) and overlay[k] == v for k, v in counts.items()) and
                overlay.get('overlay_module_sha256') == packages.OVERLAY_SHA256 and
                overlay.get('offline') is (not daily) and
                overlay.get('excluded_games') == layer.get('excluded_games', []),
                'invalid PR1.3 OverlayFS metadata')
    return layer, lock


def check_mode(meta):
    return _validated_layer(meta)[0]


def verify(folder, tree, meta):
    present = 'pr13_layer' in meta
    overlay = 'pr13_overlay' in meta
    require((PLAN in tree.rows) == present and
            ('bin/load-pack' in tree.rows and b'/etc/pr13.pages' in tree.resolve('bin/load-pack')) == present,
            'inconsistent PR1.3 layer loader')
    require((not overlay or present) and (WHITEOUTS in tree.rows) == overlay and
            (BOARD_DIR in tree.rows) == overlay and (OVERLAY_MODULE in tree.rows) == overlay,
            'inconsistent PR1.3 OverlayFS artifacts')
    require(present or meta.get('probe') != 'media' or meta.get('pr13_media') is True,
            'media replay needs the original actions')
    if present:
        layer, lock = _validated_layer(meta)
        if overlay and meta['pr13_overlay'].get('boot_files') == 1:
            import overlay_references as refs
            expected = refs.pins(motion=meta.get('motion_check'), desktop=meta.get('desktop_check'),
                                 lifecycle=lifecycle(meta))
            reader = refs.Read(meta['pr13_overlay'].get('references'), expected, layer['raw_bytes'])
            plan, info = _inspect_layer(folder/NAME, lock=lock, observe=reader.page)
        else:
            reader = None
            plan, info = _inspect_layer(folder/NAME, lock=lock)
        if 'media' in layer:
            from core.pr13.media_actions import ALIAS
            loader = tree.resolve('bin/load-pack')
            require(ALIAS not in tree.rows and ('/'+ALIAS+'\0').encode() in loader and
                    b'../file/magic.mgc\0' in loader, 'wrong libmagic path')
            info['media'] = layer['media']
            for path in info['media']:
                require(path not in tree.rows and ('/'+path+'\0').encode() in loader,
                        'missing or conflicting retail mount '+path)
        require((b'/usr/share/applications/galleryserviceaction.desktop' in tree.resolve('bin/load-pack'))
                == ('media' in layer), 'unexpected media mount table')
        require(info == layer and tree.resolve(PLAN) == plan and tree.rows[PLAN].mode == 0o100400,
                'PR1.3 layer plan or transport changed')
    if overlay:
        ov = meta['pr13_overlay']
        legacy_resident = legacy_resident_masks(meta)
        import upstart
        prestart = tree.resolve(f'{BOARD_DIR}/{upstart.PRESTART}') if f'{BOARD_DIR}/{upstart.PRESTART}' in tree.rows else b''
        require(not (legacy_resident and CALL_UI_ENTRY in prestart), 'mixed resident CallUi whiteout and prestart')
        require(sha(tree.resolve(OVERLAY_MODULE)) == ov['overlay_module_sha256'] and
                tree.rows[WHITEOUTS].mode == 0o100400 and
                tree.resolve(WHITEOUTS) == _whiteouts(resident=meta['hardware'].get('resident', False),
                                                      legacy_resident=legacy_resident) and
                b'/usr/lib/csd/csd.sh\0' in tree.resolve('init') and
                b'PR13 overlay=1 ' in tree.resolve('bin/load-pack'),
                'PR1.3 OverlayFS files or loader mismatch')
        _check_board(tree, meta['run_id'], standby=ov.get('boot_files') == 1, daily=not ov['offline'],
                     compact=ov.get('boot_files') == 1, current=lifecycle(meta),
                     power=meta['chinese'] if meta['hardware'].get('resident') else None)

        if reader:
            return reader.finish()


class Sender:
    """One sequential stream, released only after the paired pack was accepted."""
    def __init__(self, stream, meta):
        info = check_mode(meta)
        self.length = info['bytes']
        stream.seek(0)
        require(os.fstat(stream.fileno()).st_size == self.length and
                hashlib.file_digest(stream, 'sha256').hexdigest() == info['sha256'],
                'changed retail transport')
        self.stream = stream
        self.sent = 0

    def pending(self, report):
        return (self.sent < self.length and report.count(b'\nPACK ready\n') == 1 and
                report.count(b'\nPR13 request=1\n') == 1 and
                report.index(b'\nPACK ready\n') < report.index(b'\nPR13 request=1\n') and
                b'\nPACK result=' not in report and b'\nEarly return:' not in report)

    def write(self, fd):
        data = os.pread(self.stream.fileno(), min(65536, self.length-self.sent), self.sent)
        written = os.write(fd, data)
        require(written > 0, 'stalled retail transfer')
        self.sent += written


def receipt(text, meta):
    rows = re.findall(r'^PR13 (.*)$', text, re.M)
    if 'pr13_layer' not in meta:
        require(not rows and (meta.get('probe') != 'media' or meta.get('pr13_media') is True),
                'unexpected retail layer')
        return
    info = check_mode(meta)
    expected_pages = info['raw_bytes'] // retail_layer.PAGE
    overlay = meta.get('pr13_overlay')
    expected = ['mounted='+str(len(info['media']))] if 'media' in info else []

    def position(marker):
        # Only quote the fixed marker in errors, never a supplied report line.
        token = '\n'+marker
        first = text.find(token)
        require(first >= 0, 'missing PR1.3 receipt marker '+marker.rstrip())
        require(text.find(token, first+1) < 0, 'duplicate PR1.3 receipt marker '+marker.rstrip())
        return first

    finished = position('PACK result=0\n')
    sequence = ['PACK ready\n', 'PR13 request=1\n', 'PR13 loader_kib=', 'PR13 ext4=ro ']
    if overlay is not None:
        sequence.extend(('PR13 overlay=1 ', 'SESSION_BUS=PASS\n'))
    if expected:
        sequence.append('PR13 mounted=')
    sequence.append('MODE desktop=ready\n')
    previous = -1
    for marker in sequence:
        current = position(marker)
        require(current > previous, 'out-of-order PR1.3 receipt marker '+marker.rstrip())
        previous = current

    require(len(rows) > 1 and re.fullmatch(r'loader_kib=[1-9]\d*', rows[1]), 'invalid loader memory reading')
    rows.pop(1)
    if overlay is not None:
        require(len(rows) == 3 and rows[0] == 'request=1', 'incomplete PR1.3 overlay receipt')
        ov_match = re.fullmatch(r'overlay=1 pages=(\d+) whiteouts=(\d+) merged=1 ms=(\d+) first_us=(\d+)', rows[2])
        require(ov_match and int(ov_match[1]) == expected_pages and int(ov_match[2]) == overlay['whiteouts'],
                'invalid PR1.3 overlay mount receipt')
    else:
        require(len(rows) >= 2 and rows[0] == 'request=1' and rows[2:] == expected, 'incomplete PR1.3 mount receipt')
    match = re.fullmatch(r'ext4=ro pages=(\d+) wire=(\d+) allocated=(\d+) ms=(\d+) first_us=(\d+)', rows[1])
    require(match and int(match[1]) == expected_pages and int(match[2]) == info['bytes'] and
            0 < int(match[3]) <= info['nonempty_page_bytes'] and 0 < int(match[4]) <= SECONDS*1000,
            'unverified PR1.3 RAM filesystem')
    if overlay is not None:
        require(ov_match.groups()[2:] == match.groups()[3:] and
                position('PR13 request=1\n') < finished < position('SESSION_BUS=PASS\n'),
                'inconsistent PR1.3 OverlayFS timing or pack result')
    return int(match[4])


def gallery_dispatch(text, *, traced):
    """Separate cold requests from an ownership change or death before registration."""
    import launcher
    slot = launcher.ALL_APPS.index('usr/bin/gallery')+1
    apps = re.findall(rf'^BOOST app={slot} pid=(\d+)$', text, re.M)
    owners = re.findall(r'^OWNER Gallery pid=(\d+) uid=1000 gid=1000$', text, re.M)
    invokes = re.findall(r'^GALLERY invoke=(\d+) peer=(\d+) code=(\d+) ms=(\d+)$', text, re.M)
    names = re.findall(r'^GALLERY name=(\d+) peer=(\d+) code=(\d+) ms=(\d+)$', text, re.M)
    deaths = re.findall(r'^GALLERY (reap|signal)=(\d+) peer=(\d+) code=(\d+) ms=(\d+)$', text, re.M)
    if len(apps) > 1:
        first = apps[0]
        status = [int(code) if kind == 'reap' else -int(code)
                  for kind, pid, _, code, _ in deaths if pid == first]
        gains = [int(name) for pid, name, event, _ in names if pid == first and event in ('1', '3')]
        raise ValueError(f'Gallery dispatched {len(apps)} times, first exit {status or "unobserved"}, '
                         f'first names {gains or "unobserved"}')
    require(len(apps) == 1 and apps == owners, 'wrong Gallery cold launch or owner')
    if not traced:
        return
    gallery, = apps
    stamps = re.findall(r'^GALLERY (watch|trigger|done)=(\d+) ms=(\d+)$', text, re.M)
    require(len(stamps) == 4 and stamps[0][0] == 'watch' and int(stamps[0][1]) > 1 and
            [(tag, code) for tag, code, _ in stamps[1:]] == [('trigger', '0'), ('trigger', '1'), ('done', '1')] and
            re.findall(r'^EXIT GalleryWatch=(.*)$', text, re.M) == ['0'] and
            len(re.findall(r'^GALLERY ', text, re.M)) == 4+len(invokes)+len(names)+len(deaths),
            'missing or unexpected Gallery observations')
    watch, cold, warm, done = [int(at) for _, _, at in stamps]
    require(len(invokes) == 1 and invokes[0][0] == gallery and invokes[0][2] == '1' and
            re.findall(r'^BOOST invoker=(\d+) pid='+gallery+'$', text, re.M) == [invokes[0][1]],
            'wrong Gallery activation route')
    launcher = re.findall(r'^LAUNCHER pid=(\d+) ready=1$', text, re.M)
    require(len(launcher) == 1 and all(peer == launcher[0] and pid != gallery for _, pid, peer, _, _ in deaths),
            'Gallery exited or wrong launcher parent')
    require([(pid, name, event) for pid, name, event, _ in names] == [(gallery, '2', '1'), (gallery, '1', '1')],
            'Gallery names changed, missing or owned by another process')
    invoked = int(invokes[0][3])
    app, interface = [int(at) for _, _, _, at in names]
    require(0 < watch <= cold <= invoked <= app <= interface < warm <= done,
            'Gallery activated before trigger or during reuse')
    order = ('MEDIA action=0', 'GALLERY watch=', '[OK] Media default rc=0', 'GALLERY trigger=0 ',
             '[OK] Media open rc=0', 'GALLERY invoke=', 'GALLERY name=', 'WM media=photo ',
             'MEDIA action=1', 'GALLERY trigger=1 ', 'EXIT GalleryWatch=0', 'GALLERY done=1 ',
             'WM media=next_photo ', 'MEDIA action=2')
    points = [text.find(key) for key in order]
    require(min(points) >= 0 and points == sorted(points), 'out of order Gallery trace')
    return dict(invoker_ms=invoked-cold, application_ms=app-cold, interface_ms=interface-cold)


def gallery_windows(text, events):
    """Join both image readbacks and swipe origins to one mapped Gallery window."""
    shots = re.findall(r'^UI_TEST image=\d+ label=(photo|next_photo) front=gallery window=([0-9a-f]+) ', text, re.M)
    leaves = re.findall(r'^WM leave=gallery id=([0-9a-f]+) mapped=1$', text, re.M)
    require(len(leaves) == 2 and leaves[0] == leaves[1] and
            shots == [('photo', leaves[0]), ('next_photo', leaves[0])], 'Gallery window changed between photos')
    window = int(leaves[0], 16)
    # ui_check.h and windows.h number MEDIA and GALLERY_APP in this replay.
    actions = [e for e in events if e['kind'] == 'step' and e['action'] == 11]
    require(len(actions) == 5 and window, 'missing media trigger trace')
    photo = [e for e in events if actions[0]['seq'] < e['seq'] < actions[2]['seq']]
    changes = [e for e in photo if e['kind'] in ('map', 'unmap', 'destroy') and e['window'] == window]
    require([e['kind'] for e in changes] == ['map'], 'Gallery window was replaced or unmapped')
    require(changes[0]['seq'] < actions[1]['seq'], 'late Gallery map')
    times = []
    for trigger, following in zip(actions[:2], actions[1:3], strict=True):
        interval = [e for e in photo if trigger['seq'] < e['seq'] < following['seq']]
        front = [e for e in interval if e['kind'] == 'front' and e['role'] == 8]
        steps = [e for e in interval if e['kind'] == 'step']
        require(len(front) == 1 and front[0]['window'] == window and steps and
                steps[0]['action'] == 0 and steps[0]['window'] == window and front[0]['seq'] < steps[0]['seq'],
                'wrong Gallery foreground transition')
        times.append(front[0]['us']-trigger['us'])
    return times


def check_actions(text):
    """Tie every lca-tool result to the service owner, window and stock renderer."""
    require(re.findall(r'^MEDIA action=(.*)$', text, re.M) == ['0', '1', '2', '3', '4'],
            'incomplete media dispatch')
    groups = re.split(r'^MEDIA action=\d+\n', text, flags=re.M)[1:]
    expected = [('Gallery', 'galleryserviceaction', ['photo']),
                ('Gallery', 'galleryserviceaction', ['next_photo']),
                ('Music', 'musicsuiteinterface', ['audio']),
                ('Music', 'musicsuiteplaylistinterface', ['list_first', 'list_second']),
                ('Music', 'musicsuiteinterface', ['audio_again'])]
    owners = {}
    for role in ('Gallery', 'Music', 'MediaPlayer', 'Parser'):
        matches = re.findall(rf'^OWNER {role} pid=([1-9]\d+) uid=1000 gid=1000$', text, re.M)
        require(len(matches) == 1, 'missing media process '+role)
        owners[role] = matches[0]
    require(owners['Parser'] == owners['MediaPlayer'] and len(set(owners.values())) == 3,
            'wrong media service ownership')
    for group, (role, target, labels) in zip(groups, expected, strict=True):
        require(re.findall(r'^\[\w+\] Media (default|open|owner) rc=.*$', group, re.M) ==
                ['default', 'open', 'owner'] and
                f'[OK] Media default rc=0\n{target}\n' in group and '[OK] Media open rc=0\n' in group and
                f"[OK] Media owner rc=0\n{owners[role]}\n" in group, 'wrong retail dispatcher '+target)
        windows = re.findall(r'^WM media=(\w+) pid=(\d+)$', group, re.M)
        require(windows == [(label, owners[role]) for label in labels], 'wrong foreground owner '+target)
    evidence = re.findall(r'^(?:MEDIA track=|WM media=)(.*)$', text, re.M)
    events = []
    for _, _, labels in expected:
        for label in labels:
            track = {'audio': 1, 'list_first': 3, 'list_second': 4, 'audio_again': 1}.get(label)
            if track:
                events.append(f"{track} renderer={owners['MediaPlayer']}")
            events.append(f"{label} pid={owners['Music' if track else 'Gallery']}")
    require(evidence == events and 'MEDIA playlist=' not in text, 'wrong local playback order')
    listing = re.findall(r'^\[OK\] Media files rc=0\nResults:\n((?:  file:[^\n]+\n)+)', groups[3], re.M)
    require(len(listing) == 1 and sorted(listing[0].splitlines()) ==
            ['  file:///home/user/MyDocs/Music/'+line for line in
             ('MediaTest.m3u, audio/x-mpegurl', 'tone3.mp3, audio/mpeg', 'tone4.mp3, audio/mpeg')],
            'wrong Tracker audio or playlist identification')
    return dict(handlers=3, calls=len(groups), playlist=[3, 4], owners=owners)


def check_frame(key, rgb):
    """Compare full gallery content and the player metadata outside the moving scrubber."""
    from desktop_replay import crop
    from image import sha
    pictures = dict(photo='31b7bbc02ac8acf96931094bb920b3556651c94156b7a327bb4e35935f8b3ec8',
                    next_photo='9a26e4af4b39fc57b8229a2b83cc7db04a8a948180f8bbf0a618fad4c1971ad8')
    if key in pictures:
        require(sha(rgb) == pictures[key], 'wrong selected image '+key)
    else:
        # The player keeps a different control strip after leaving the playlist.
        # Verify the full, fixed region for each state, including pause and skip.
        expected = {
            'audio': '6074a7b621904d2b9a26d8d4930023cb5b4880d3ca0bfe4da14de51edaf76d10',
            'list_first': '5e6f9875f3988f5913b37cf42ed8d8bb3f41329e48a343ed8f9e840c21440db1',
            'list_second': 'dba5882e559da7f0da0acf701f9359b7e0aad90db349e211f4c940836bc5c349',
            'audio_again': 'baa31adb057ff3ebcc1bac9407432b562d1597848385a3ff9cbd971361c730be',
        }
        require(sha(crop(rgb, 0, 558, 480, 748)) == expected.get(key), 'wrong song details '+key)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--trim-games', action='store_true', default=True,
                      help='prune the 3 optional /opt game directories on a cloned ext4 (default)')
    mode.add_argument('--full', action='store_true',
                      help='keep the full 4 GiB locked retail ext4 including the 3 /opt games')
    args = parser.parse_args()
    os.umask(0o077)
    info = pack_layer(args.rootfs, args.out, full=args.full)
    print(json.dumps(info, indent=2, sort_keys=True))
