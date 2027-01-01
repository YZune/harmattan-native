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
from core.pr13 import dbus_subtractive, exclusions, identities, overlay_jobs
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
RCS = 'etc/init.d/rcS'
RCS_SHA256 = '5a65b71f945ec9f6296525fbcae41453ab7996e3bc0e25ca1fad92f28d7b370a'
ACTD_INDICATOR = 'usr/bin/act-dead-charging-indicator'
ACTD_SHA256 = 'b3902e5a1d3073c13a5bd72665ca9aa207b637a0ef8a619644f84e666fb3599c'
AEGIS_STATE = 'var/run/aegis-session'
ACTD_MARKER = 'tmp/ACT_DEAD'
CSD_GPRS = 'etc/default/csd-gprs'
CSD_GPRS_SHA256 = '4aff01f5a75779aeac0b49cacef29fb2b22fe96812bfb905e400b8a708ebdc91'
BOARD_EVENTS = dict(session='fajita-session-requested', mode='fajita-mode-ready',
                    sensors='fajita-sensors-ready', panel='fajita-x-ready',
                    desktop='fajita-desktop-ready')
# A paired check may only have the private image. Pin paths, modes and
# contents of the deterministic output, including unchanged parent directories.
POLICY_SHA256 = '8df72bebf6efc5223f13455b1a23e3b0426773a875ff6136c863010a76bfc408'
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


def _offline_gprs(retail):
    """Use the launcher's own per-plugin switch. A later variant would override it."""
    entry = retail.lookup('/'+CSD_GPRS)
    require(CSD_GPRS in exclusions.SCRIPT_ADAPTATIONS and entry and entry[1] == 0o100644 and
            retail.lookup('/usr/lib/csd/variant-settings/csd-gprs') is None,
            'unexpected retail CSD GPRS defaults or variant')
    data = retail.read(f'cat "/{CSD_GPRS}"').encode()
    require(sha(data) == CSD_GPRS_SHA256 and data.count(b'\nENABLE=1\n') == 1,
            'changed retail CSD GPRS defaults')
    return data.replace(b'\nENABLE=1\n', b'\nENABLE=0\n', 1)


def _offline_mce(retail):
    import wcn_station
    config = wcn_station.RADIOS
    store = 'var/lib/mce'
    original = retail.lookup('/'+config)
    directory = retail.lookup('/'+store)
    require({config, store} == exclusions.MCE_ADAPTATIONS.keys() and
            original and original[1] == 0o100644 and directory and directory[1] == 0o40755 and
            not retail.listing('/'+store),
            'unexpected retail MCE defaults or state directory')
    return {config: wcn_station.ram_radios(retail.read(f'cat "/{config}"').encode())}


def _check_offline_mce(tree):
    import wcn_station
    expected = wcn_station.ram_radios(tree.resolve(wcn_station.ORIGINAL))
    for prefix in ('', BOARD_DIR+'/'):
        name = prefix+wcn_station.RADIOS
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
    for path, mode in (('/var/run', 0o40755), ('/var/tmp', 0o41777)):
        entry = retail.lookup(path)
        require(entry and entry[1] == mode, 'unsafe original session directory '+path)
    require(retail.lookup('/'+AEGIS_STATE) is None, 'preloaded retail session settings')
    entry = retail.lookup('/'+ACTD_INDICATOR)
    require(entry and entry[1] == 0o100755 and
            read_originals(retail.fs, [(entry[0], entry[2])], hashes=True) == [ACTD_SHA256],
            'unexpected original charging indicator')


def _check_job_guards(retail=None):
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
    targets = (upstart.OVERLAY_RUNTIME - mounts) | {dst for _, dst in upstart.overlay_bindings()}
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


def _policy_files(retail):
    """Project the registered offline 6T overrides onto the retail layer."""
    _check_job_guards(retail)
    _session_inputs(retail)
    for path in exclusions.whiteout_paths():
        parent, name = path.rsplit('/', 1)
        require(name in retail.listing('/'+parent), 'missing retail exclusion '+path)
    import upstart
    names = (*overlay_jobs.INPUTS, 'etc/passwd', 'etc/group', CSD_SCRIPT)
    retail.prefetch(f'cat "/{path}"' for path in names)
    files = {path: retail.read(f'cat "/{path}"').encode() for path in names}
    # The merged root already has all retail modules in their original location.
    command = upstart.OVERLAY_PULSE_COMMAND
    jobs = overlay_jobs.project(files, pulse_command=command, **BOARD_EVENTS)
    accounts = identities.project_accounts(files['etc/passwd'], files['etc/group'])
    _system_info_inputs(retail)
    _touchsense_input(retail)
    bus = dbus_subtractive.project_dbus_tree(_read_dbus_tree(retail), jobs=jobs, system_info=True)
    require(dbus_subtractive.NETWORK_MANAGER_POLICY in bus and
            dbus_subtractive.NETWORK_MANAGER_POLICY in exclusions.DBUS_ADAPTATIONS,
            'missing offline ICD2 NetworkManager owner handoff')
    # Keep retail plugin discovery and every other plugin's defaults.
    scripts = {CSD_SCRIPT: upstart.csd_script(files[CSD_SCRIPT]), CSD_GPRS: _offline_gprs(retail),
               RCS: _offline_rcs(retail)}
    return jobs | accounts | bus | scripts | _offline_mce(retail)


def _whiteouts():
    return ('\n'.join(exclusions.whiteout_paths())+'\n').encode('ascii')


def verify_original(rootfs, meta):
    """Rebuild the file decisions from the locked ext4, independent of the boot archive."""
    from core.pr13.retail import Retail
    import upstart
    retail = Retail(rootfs, PIN)
    upstart.check_overlay_targets(retail)
    files = _policy_files(retail)
    entries = meta['entries']
    for path, data in files.items():
        require(entries.get(f'{BOARD_DIR}/{path}') ==
                dict(mode=oct(0o100000 | _policy_mode(path)), size=len(data), sha256=sha(data)),
                'unexpected PR1.3 board projection '+path)
    return len(files)


def _pulse_files(tree, reference):
    import pulse_service as pulse
    prefix = BOARD_DIR+'/'
    tree.file(prefix+pulse.PROFILE, pulse.profile(True))
    tree.file(prefix+pulse.SPEAKER, pulse.steps(reference))
    tree.link(prefix+pulse.ROUTE, '/'+prefix+pulse.SPEAKER, relative=True)


def _credential_links(tree):
    for path in ('/usr/bin/aegis-session', dbus_subtractive.SYSTEM_INFO_HELPER):
        tree.link(BOARD_DIR+path, '/'+BOARD_DIR+'/usr/bin/aegis-exec', relative=True)


def _check_board(tree, run_id):
    """Reject extra overrides, links, devices and unexpected directory modes."""
    import desktop
    import pulse_service
    import upstart
    _check_job_guards()
    require(ACTD_MARKER not in tree.rows and AEGIS_STATE not in tree.rows, 'preloaded PR1.3 session state')
    _check_offline_mce(tree)
    policy = Tree()
    expected = Tree()
    prefix = BOARD_DIR+'/'
    for name, entry in tree.rows.items():
        if entry.mode == 0o40755 or name.startswith(prefix+'etc/pulse/'):
            continue
        if name.startswith(prefix+'etc/') or name == prefix+CSD_SCRIPT:
            mode = _policy_mode(name[len(prefix):])
            require(entry.mode == 0o100000 | mode, 'invalid PR1.3 board policy type '+name)
            policy.file(name[len(prefix):], entry.data, mode)
            expected.file(name, entry.data, mode)
    require(sha(json.dumps(policy.manifest(), sort_keys=True).encode()) == POLICY_SHA256,
            'wrong PR1.3 board policy files')
    for path in MOUNTPOINTS:
        expected.directory(prefix+path)
    for path, data in upstart.setup_files('configured').items():
        expected.file(prefix+path, data)
    expected.file(prefix+MACHINE_ID, (sha(run_id.encode())[:32]+'\n').encode())
    expected.file(prefix+desktop.MODEL, desktop.MODEL_VALUE)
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


def _inspect_layer(source: Path, *, lock: dict | None):
    with source.open('rb') as stream:
        if lock is None:
            return retail_layer.inspect(stream, PIN, size=retail_layer.SIZE)
        require(lock is TRIMMED or lock is LEGACY_TRIMMED, 'untrusted PR1.3 trim lock')
        plan, info = retail_layer.inspect(stream, PIN, size=lock['raw_bytes'],
                                          expected_raw_sha256=lock['trimmed_sha256'])
        return plan, info | lock | dict(excluded_games=sorted(GAME_DIRS))


def stage(source, folder, tree, *, meta_path: Path | None = None):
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
        plan, info = _inspect_layer(pending, lock=lock)
        require(descriptor is None or descriptor == info, 'PR1.3 layer descriptor does not match transport')
        tree.file(PLAN, plan, 0o400)
        os.link(pending, target)
        return info


def stage_overlay(source, folder, tree, retail, *, overlay_module: Path, offline: bool = True):
    """Stage a subtractive OverlayFS RAM root over the trimmed (or full) PR1.3 layer."""
    import desktop
    import moduleinfo
    import packages
    import pulse_service
    require(offline is True, 'subtractive PR1.3 requires offline RAM')
    ko_bytes = packages.overlay_module(overlay_module)
    ko_info = moduleinfo.validate(OVERLAY_MODULE, ko_bytes, linux739.RELEASE)
    require(not ko_info.depends, f'overlay.ko must have no dependencies, found {ko_info.depends}')
    tree.file(OVERLAY_MODULE, ko_bytes, 0o644)

    layer_info = stage(source, folder, tree)
    whiteouts = _whiteouts()
    tree.file(WHITEOUTS, whiteouts, 0o400)

    overrides = _policy_files(retail)
    tree.directory(BOARD_DIR, 0o755)
    for rel, content in sorted(overrides.items()):
        tree.file(f'{BOARD_DIR}/{rel}', content, _policy_mode(rel))
    _check_offline_mce(tree)
    _pulse_files(tree, tree.resolve(pulse_service.REFERENCE))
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
        'overlay_module_sha256': sha(ko_bytes),
        'whiteouts': whiteouts.count(b'\n'),
        'whiteouts_sha256': sha(whiteouts),
        'dbus_translated': sum(1 for k in overrides if k.startswith(('etc/dbus-1/system.d/', 'etc/dbus-1/session.d/'))),
        'dbus_overrides': sum(path.startswith('etc/dbus-1/') for path in overrides),
        'upstart_overrides': len(overlay_jobs.INPUTS),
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


def _validated_layer(meta):
    layer = meta['pr13_layer']
    hw = meta.get('hardware') or {}
    from core.pr13.media_actions import mounts
    probe = meta.get('probe') == 'media'
    overlay = meta.get('pr13_overlay')
    require('pr13_media' not in meta and isinstance(layer, dict) and (not probe or 'media' in layer) and
            ('media' not in layer or layer['media'] == list(mounts(probe))) and
            (overlay is None or (isinstance(overlay, dict) and 'media' not in layer)) and
            meta.get('mode') == ('ui-check' if probe else 'panel') and
            (probe or 'probe' not in meta) and meta.get('kernel_release') == linux739.RELEASE and
            meta.get('retail_sha256') == PIN and hw.get('desktop') and hw.get('mcompositor') and
            hw.get('wifi') is False and set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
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
            'expected an isolated offline PR1.3 RAM desktop')
    lock = None
    if 'trimmed_sha256' in layer:
        lock = _check_trimmed(layer, existing=True)
    else:
        require(layer['raw_bytes'] == retail_layer.SIZE and
                not {'page_count', 'excluded_games', 'excluded_files', 'excluded_bytes'}.intersection(layer),
                'unexpected PR1.3 full layer metadata')
    if overlay is not None:
        import packages
        require(type(overlay.get('whiteouts')) is int and overlay['whiteouts'] == len(exclusions.whiteout_paths()) and
                overlay.get('whiteouts_sha256') == sha(_whiteouts()) and
                overlay.get('overlay_module_sha256') == packages.OVERLAY_SHA256 and
                type(overlay.get('upstart_overrides')) is int and overlay['upstart_overrides'] == len(overlay_jobs.INPUTS) and
                type(overlay.get('dbus_translated')) is int and overlay['dbus_translated'] == DBUS_TRANSLATED and
                type(overlay.get('dbus_overrides')) is int and overlay['dbus_overrides'] == DBUS_TRANSLATED+4 and
                overlay.get('offline') is True and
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
        require(sha(tree.resolve(OVERLAY_MODULE)) == ov['overlay_module_sha256'] and
                tree.rows[WHITEOUTS].mode == 0o100400 and tree.resolve(WHITEOUTS) == _whiteouts() and
                b'/usr/lib/csd/csd.sh\0' in tree.resolve('init') and
                b'PR13 overlay=1 ' in tree.resolve('bin/load-pack'),
                'PR1.3 OverlayFS files or loader mismatch')
        _check_board(tree, meta['run_id'])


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

    position('PACK result=0\n')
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
