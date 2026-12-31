#!/usr/bin/env python3
"""Compare a locked PR1.3 filesystem with verified 6T desktop images. Host only."""
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import csv
from dataclasses import dataclass
from itertools import batched
import io
import json
from pathlib import Path
import posixpath
import re
import stat
import struct
import xml.etree.ElementTree as ET
import zlib

import hardware
import image
import pr13_layer
import resident_xz
import verify
import wcn739
from core.pr13.retail import Retail, read_originals
from core.pr13 import action_routes, exclusions, local_actions as local, media_actions as media, session_services
from core.pr13 import upstart as original
from tools.host.checks import require, sha
from tools.host.elf import elf_reports

GAME_PREFIXES = tuple(game+'/' for game in pr13_layer.GAME_DIRS)


# Review queues for this port. These are not Upstart instructions or runtime
# results. Names within each group are relative to the respective job directory.
SYSTEM = {
    'session': 'dbus dsme gconfd mce ohmd pulseaudio sensord',
    'events': 'group-console group-dbus group-dsme group-hal group-mce group-system group-x '
              'rc-default runlevel-switch stserver stserver-normal sysconfig-early sysconfig-middle '
              'sysconfig-late timeconfig tracker-init xsession',
    'identity': 'aegis aegis-session aegisfs',
    'platform': 'bme no-bme csd dsme-thermal hal infoserver pvrsrv-watch select-usb-module sgx '
                'sscd udev udevtrigger xomap',
    'maintenance': 'boot-watchdog check_malf check_wipe enable-swap flash-check mount-home reboot '
                   'reboot-failsafe shutdown shutdown-failsafe',
    'diagnostics': 'dnsmasq group-local-test-mode klogd rich-core-dumps rich-core-pattern '
                   'sim-snitch ssh syslogd testserver ttyS0 ttyUSB0',
}
SESSION = {
    'session': 'applauncherd clipboard commhistoryd contactsd dbus feedengine immvibed mcompositor '
               'meego-im-uiserver mfeedbackd mpi-animation mprogressindicator mthemedaemon mthome '
               'ngfd ohm-session-agent policy-cfd qmkeyd smartsearch sysuid timed tracker-miner',
    'events': 'base-boot-done disable-notifications fifo-to-initctl group-desktop group-ext-apps '
              'group-load-launcher group-networks group-nw-apps init-done signal-applauncherd tracker-stop',
    'onboarding': 'celluid cherryui devicelockd disclaimer-lng-set mstartup mwelcome operator-startup '
                  'spinner swipe-tutorial ui-startup/start-celluid ui-startup/start-cherry '
                  'ui-startup/start-desktop ui-startup/start-devlock ui-startup/start-operator ui-startup/start-suw',
    'profile': 'icd2 conndlgs mission-control wlancond',
    'platform': 'act-dead-charging-indicator bluetoothd extra-modules group-actd-daemons immvbsd '
                'mxt-configure usb_moded wl1271-cal',
    'local': 'applifed calendar-icon-update dlna-profiler mdecorator nped tonegend tracker-reindex usetimed',
    'accounts': 'active-syncd messageserver mfacebookd msyncd mtwitter ombengine presenced '
                'signond-launch webupload-recovery',
    'messaging': 'gprs-provisioning ota-settings-spool ota-settings-wappush simatkuid wappushd',
    'maintenance': 'backup-framework pkgm-timed-checks',
    'diagnostics': 'bugreporter crash-reporter-daemon',
}


def review_queues():
    result = {}
    for prefix, groups in (('etc/init/', SYSTEM), ('etc/init/xsession/', SESSION)):
        for label, jobs in groups.items():
            for name in jobs.split():
                path = prefix+name+'.conf'
                require(path not in result, 'duplicate job: '+path)
                result[path] = label
    return result


@dataclass(frozen=True)
class OverlayJobSnapshot:
    """One complete initctl list, independent of command and readiness results."""
    phase: str
    rc: int
    jobs: dict[str, str]


_LIST_PHASES = frozenset(('before', 'system', 'buses', 'x', 'dsme', 'devices', 'session', 'final', 'stopped',
                          'missing', 'stalled'))
_OTHER_CONTROLS = frozenset(('level', 'request', 'panel', 'mode', 'samples', 'ohm', 'desktop', 'player',
                             'welcome', 'stop', 'shutdown', 'power'))
_PROCESS = r'(?:pre-start|post-start|pre-stop|post-stop)'
_JOB_STATE = re.compile(
    rf'(?:start|stop|respawn)/(?:waiting|starting|spawned|running|stopping|killed|{_PROCESS})'
    rf'(?:, (?:\({_PROCESS}\) )?process [1-9][0-9]*)?')


def _overlay_job_states(lines, expected):
    jobs = {}
    previous = None
    for line in lines:
        # Retail initctl can print a second process below its main row.
        if line.startswith('\t'):
            require(previous and ', process ' in jobs[previous] and
                    re.fullmatch(rf'\t{_PROCESS} process [1-9][0-9]*\n', line),
                    'invalid initctl child process')
            jobs[previous] += '\n'+line[:-1]
            previous = None
            continue
        name, _, state = line.partition(' ')
        require(name in expected, 'unexpected PR1.3 overlay job')
        require(name not in jobs, 'duplicate PR1.3 overlay job')
        require(state.endswith('\n') and _JOB_STATE.fullmatch(state[:-1]), 'invalid initctl job row')
        jobs[name] = state[:-1]
        previous = name
    require(jobs.keys() == expected, 'incomplete PR1.3 overlay job list')
    return jobs


def overlay_job_snapshots(text):
    """Audit list structure only. Callers decide which phases and states are required.

    scan() checks the retail job inventory against review_queues(). Retain
    every diagnostic list in order, including repeated missing snapshots.
    """
    included, excluded = exclusions.partition_jobs(set(review_queues()))
    require({p for p in exclusions.whiteout_paths() if descriptor(p) == 'upstart'} == excluded.keys(),
            'inconsistent PR1.3 job whiteouts')
    expected = {p.removeprefix(original.PREFIX).removesuffix('.conf') for p in included}
    snapshots = []
    phase = None
    for line in text.splitlines(keepends=True):
        if line.startswith('UP control='):
            header = re.fullmatch(r'UP control=([a-z-]+) rc=(0|[1-9][0-9]{0,2})\n', line)
            require(phase is None and header and int(header[2]) <= 255, 'invalid initctl control header')
            phase, rc = header[1], int(header[2])
            require(phase in _LIST_PHASES or phase in _OTHER_CONTROLS, 'unexpected initctl control phase')
            lines = []
        elif line.startswith('UP end='):
            require(phase and line == 'UP end='+phase+'\n', 'mismatched initctl control boundary')
            if phase in _LIST_PHASES:
                snapshots.append(OverlayJobSnapshot(phase, rc, _overlay_job_states(lines, expected)))
            else:
                require(len(lines) <= 1, 'unexpected list in non-list control')
            phase = None
        elif phase:
            lines.append(line)
    require(phase is None, 'truncated initctl control block')
    require(snapshots, 'missing PR1.3 overlay job list')
    return snapshots


@dataclass
class File:
    mode: int
    size: int = 0
    digest: str = ''
    link: str = ''
    uid: int = 0
    gid: int = 0
    inode: int = 0

    @property
    def kind(self):
        return stat.filemode(self.mode)[0]


def walk(fs):
    """Use inode numbers exclusively, including directories with shell metacharacters."""
    queue = [(2, '')]
    visited = set()
    while queue:
        layer, queue = queue, []
        fs.prefetch(f'ls -p <{ino}>' for ino, _ in layer)
        for ino, prefix in layer:
            require(ino not in visited, 'repeated directory inode')
            visited.add(ino)
            lines = fs.read(f'ls -p <{ino}>').splitlines()
            require(lines and lines[0].startswith(f'/{ino}/') and '/.//' in lines[0], 'missing directory')
            for line in lines:
                if not line:
                    continue
                start, number, mode, uid, gid, name, size, end = line.split('/')
                require(not start and not end, 'bad directory entry')
                if name in ('.', '..') or number == '0':
                    continue
                require(name and int(number) > 0, 'invalid directory member')
                path = prefix + name
                entry = File(int(mode, 8), int(size or 0), uid=int(uid), gid=int(gid), inode=int(number))
                yield path, int(number), entry
                if stat.S_ISDIR(entry.mode):
                    queue.append((int(number), path+'/'))


def archive_links(fs, links):
    fs.prefetch(f'stat <{ino}>' for ino in links)
    slow = []
    for ino, file in links.items():
        found = re.search(r'^Fast link dest: "(.*)"$', fs.read(f'stat <{ino}>'), re.M)
        if found:
            file.link = found[1]
        else:
            slow.append((ino, file.size))
    if slow:
        for (ino, _), data in zip(slow, read_originals(fs.fs, slow), strict=True):
            links[ino].link = data.decode()
    for file in links.values():
        require(file.link and len(file.link.encode()) == file.size, 'incorrect link length')
        file.digest = sha(file.link.encode())


def descriptor(path):
    if path.startswith('etc/init/') and path.endswith('.conf'):
        return 'upstart'
    if path.startswith('etc/dbus-1/') and path.endswith('.conf'):
        return 'dbus-config'
    if path.startswith('usr/share/dbus-1/') and path.endswith('.service'):
        return 'system-bus' if '/system-services/' in path else 'session-bus'
    if path.endswith('.desktop'):
        if path.startswith('usr/share/applications/'):
            return 'application'
        return 'desktop-other'
    if path.startswith('usr/share/telepathy/') and path.endswith(('.client', '.manager')):
        return 'telepathy'
    if path.startswith('usr/lib/maemo-meegotouch-services/') and path.endswith('.xml'):
        return 'mservice'
    if path.endswith('.service'):
        return 'service-other'
    if path.endswith('.context'):
        return 'context'
    return ''


def keep_text(path):
    return (descriptor(path) or path in (pr13_layer.WHITEOUTS, 'etc/init.conf') or
            (path.startswith(('etc/init/', 'etc/board-jobs/')) and path.endswith(('.conf', '.sh'))) or
            path in ('usr/share/applications/defaults.list',
            'usr/share/applications/mimeinfo.cache', 'var/lib/dpkg/status') or
            (path.startswith('var/lib/dpkg/info/') and path.endswith('.list')))


def storage_group(path):
    if path.startswith(GAME_PREFIXES):
        return 'optional-games'
    if path.startswith(('usr/share/locale/', 'usr/share/l10n/', 'usr/share/mlocale/', 'usr/lib/locale/')):
        return 'locale'
    if path.startswith(('opt/', 'usr/share/applications/', 'usr/share/themes/', 'usr/share/backgrounds/',
                        'usr/share/sounds/', 'usr/share/fonts/', 'usr/share/userguide/')):
        return 'applications-and-assets'
    return 'base-and-other'


def scan(rootfs, sizes=None):
    pin = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
    fs = Retail(rootfs, pin)
    files, inodes, by_inode, texts, needed = {}, {}, {}, {}, {}
    for path, number, entry in walk(fs):
        require(path not in files, 'duplicate retail entry')
        files[path] = inodes.setdefault(number, entry)
        by_inode.setdefault(number, []).append(path)
    archive_links(fs, {n: f for n, f in inodes.items() if stat.S_ISLNK(f.mode)})
    regular = [(n, f.size) for n, f in sorted(inodes.items()) if stat.S_ISREG(f.mode)]
    for group in batched(regular, 512):
        elfs = {}
        for (number, _), data in zip(group, read_originals(fs.fs, group), strict=True):
            inodes[number].digest = sha(data)
            if sizes is not None:
                key = storage_group(min(by_inode[number]))
                row = sizes.setdefault(key, Counter())
                row['files'] += 1
                row['bytes'] += len(data)
                row['zlib_per_file'] += len(zlib.compress(data, 3))
            for path in by_inode[number]:
                if keep_text(path):
                    texts[path] = data.decode('utf-8', 'replace')
            if data.startswith(b'\x7fELF'):
                elfs[number] = data
        for number, text in zip(elfs, elf_reports(elfs.values(), '-dW'), strict=True):
            for path in by_inode[number]:
                needed[path] = re.findall(r'\(NEEDED\).*Shared library: \[([^\]]+)\]', text)
    jobs = {p for p in texts if descriptor(p) == 'upstart'}
    require(jobs == review_queues().keys(), 'update the 6T job review for the locked system')
    return files, texts, needed, len(inodes)


def unpack_extension(plan, raw, wire):
    header, *lines = plan.decode('ascii').splitlines()
    require(header == f'{sha(wire)} {len(wire)} {len(raw)}', 'extension header mismatch')
    offset = 0
    for line in lines:
        mode, size, path = line.split(' ', 2)
        end = offset + int(size)
        require(path.startswith('/') and image.valid_name(path[1:]) and offset <= end <= len(raw),
                'bad hardware record')
        yield path[1:], int(mode, 8) | stat.S_IFREG, raw[offset:end]
        offset = end
    require(offset == len(raw), 'unassigned hardware bytes')


SIGNAL_CLIENTS = {'session_started': 'usr/bin/timed', 'runlevel_switch_done': 'lib/dsme/state.so'}
SESSION_CLIENTS = {
    session_services.MAPPER: ('Mapper', 'lib/libcontentaction.so.0', '/tmp/mapper.log'),
    session_services.STORE: ('TrackerStore', 'usr/lib/tracker/tracker-miner-fs', '/tmp/store.log'),
}


def handoff_markers(init, screen):
    # PID 1 also needs the executable paths to check real owners. Only the
    # old launchers opened these log files. Keep this a binary clue, not a trace.
    return dict(screen_signals=[name for name in SIGNAL_CLIENTS if name.encode()+b'\0' in screen],
                manual_launch_markers=[log for _, _, log in SESSION_CLIENTS.values() if log.encode() in init])


def native_event_markers(init):
    """Literal strings in the outer supervisor. Only a capture can show an actual emission."""
    markers = {
        'runlevel': ('RUNLEVEL=2', 'PREVLEVEL=N'),
        'ohm-running': ('/run/up-ohm',),
        'fajita-session-requested': (), 'fajita-mode-ready': (), 'fajita-sensors-ready': (),
        'fajita-x-ready': (), 'fajita-desktop-ready': (),
    }
    return sorted(name for name, context in markers.items()
                  if all(token.encode()+b'\0' in init for token in (name, *context)))


def desktop(folder, rootfs):
    """Count the on-disk boot archive AND the records loaded by bin/load-pack."""
    manifest = sha((folder/'manifest.json').read_bytes())
    meta, _, count = verify.check_retail_build(folder, rootfs, check_shader=True)
    require(manifest == sha((folder/'manifest.json').read_bytes()), 'changed desktop manifest')
    info = meta['hardware']
    require(info.get('desktop') and info.get('mcompositor') and meta['kernel_release'].startswith('7.3.9-'),
            'expected a verified 7.3.9 desktop')
    boot = (folder/'boot.img').read_bytes()
    require(sha(boot) == meta['sha256'], 'boot image changed')
    size, = struct.unpack_from('<I', boot, 8)
    tree = image.verified_tree(boot, boot[image.PAGE:image.PAGE+size], meta['compression'])
    files, text = {}, {}

    def record(path, mode, data):
        require(path not in files, 'duplicate boot or extension entry: '+path)
        files[path] = File(mode, len(data), sha(data), data.decode() if stat.S_ISLNK(mode) else '')
        if stat.S_ISREG(mode) and keep_text(path.removeprefix(pr13_layer.BOARD_DIR+'/')):
            text[path] = data.decode('utf-8', 'replace')

    for path, entry in tree.rows.items():
        record(path, entry.mode, entry.data)
    wire = hardware.wire_bytes(folder, info)
    import upstart
    limit = hardware.raw_limit(info.get('wcn739'), True, meta.get('pr13_setup'),
                               meta.get('system_files'), upstart.feedback_pack(meta), live_icd=upstart.live_icd(meta))
    if upstart.daily_desktop(meta):
        raw = hardware.daily_pack(wire, limit, decode=True)
    elif wcn739.legacy_station(info):
        raw = resident_xz.decompress(wire, limit)
    else:
        stream = zlib.decompressobj(31)
        raw = stream.decompress(wire, limit+1)
        require(stream.eof and not stream.unused_data and len(raw) <= limit, 'bad hardware stream')
    for path, mode, data in unpack_extension(tree.resolve(hardware.BOOT), raw, wire):
        record(path, mode, data)
    sources = {key: row['source'].lstrip('/') for key, row in meta['sources'].items()}
    require(sources.keys() <= files.keys(), 'incomplete desktop')
    facts = dict(kernel=meta['kernel_release'], radio=info.get('wcn739', 'offline'),
                 mode=meta['mode'], upstart=meta.get('upstart'), pr13_setup=meta.get('pr13_setup'),
                 manifest=manifest, **handoff_markers(tree.resolve('init'), tree.resolve('bin/screen-service')),
                 chinese=meta['chinese'], seconds=info['seconds'], extension=info.get('rom', {}).get('source', 'ram'),
                 resident=bool(info.get('resident')), boot_bytes=len(boot), wire_bytes=len(wire),
                 raw_bytes=len(raw), sources=count, boot_entries=len(tree.rows),
                 extension_entries=len(files)-len(tree.rows))
    for bus in ('session', 'system'):
        path = 'etc/dbus-1/'+bus+'.conf'
        text[path] = tree.resolve(path).decode()
    if 'pr13_layer' in meta:
        facts['layer'] = meta['pr13_layer']
    if 'pr13_overlay' in meta:
        facts['overlay'] = meta['pr13_overlay']
        facts['native_event_markers'] = native_event_markers(tree.resolve('init'))
    for key in ('pr13_media', 'pr13_local_actions'):
        if key in meta:
            facts[key] = meta[key]
    if meta.get('probe') in ('media', 'local_actions'):
        facts['probe'] = meta['probe']
    return files, sources, text, facts


def resolve(files, path):
    """Resolve links in guest coordinates. Never fall through to the host."""
    seen = set()
    while path in files and files[path].link:
        if path in seen:
            return None
        seen.add(path)
        path = posixpath.normpath(posixpath.join('/', posixpath.dirname(path), files[path].link)).lstrip('/')
    return path if path in files and stat.S_ISREG(files[path].mode) else None


def compare(original, current):
    if original is None:
        return 'added' if current is not None else ''
    if current is None:
        return 'absent'
    if original.kind != current.kind:
        return 'type'
    if original.kind not in '-ld':
        return 'device'
    if original.kind != 'd' and original.digest != current.digest:
        return 'changed'
    if (original.mode, original.uid, original.gid) != (current.mode, current.uid, current.gid):
        return 'metadata'
    return 'same'


def packages(texts, retail):
    versions, members = {}, defaultdict(set)
    for block in texts['var/lib/dpkg/status'].split('\n\n'):
        fields = dict(re.findall(r'^(Package|Status|Version): (.+)$', block, re.M))
        if fields.get('Status', '').endswith(' ok installed'):
            versions[fields['Package']] = fields['Version']
    for path, data in texts.items():
        if path.startswith('var/lib/dpkg/info/') and path.endswith('.list'):
            name = posixpath.basename(path).removesuffix('.list')
            for line in data.splitlines():
                item = posixpath.normpath(line).lstrip('/')
                if item in retail and retail[item].kind != 'd':
                    members[name].add(item)
    return versions, members


def associations(data):
    rows = defaultdict(set)
    for line in data.splitlines():
        if '=' in line and not line.strip().startswith(('#', ';')):
            key, items = line.split('=', 1)
            rows[key.strip()].update(i.strip() for i in items.split(';') if i.strip())
    return rows


def values(data, key):
    result = []
    for line in data.splitlines():
        name, sep, value = line.partition('=')
        if sep and name.strip() == key and value.strip():
            result.append(value.strip())
    return result


def job_starts(lines):
    """Keep source order and separate the stock launcher's best-effort starts."""
    for line in lines:
        for m in re.finditer(r'(?:^|[;&|]\s*)(?:initctl\s+)?start\s+(?:--no-wait\s+)?(?!on\b)([\w./-]+)', line):
            tail = line[m.end():].split(';', 1)[0]
            yield m[1], 'optional-start' if re.search(r'\|\|\s*true\b', tail) else 'start'
        launch = re.search(r'/load-launcher\.sh\s+\d+\s+\d+\s+(\w+)\s+(.+)', line)
        if launch and all(re.fullmatch(r'[\w][\w-]*', token) for token in launch[2].split()):
            for token in launch[2].split():
                yield launch[1]+'/'+token, 'launcher'


def job(data):
    # Record literal declarations. Conditions, shell variables and event
    # ordering still require inspection of the original job.
    # lines() joins continuations, folds whitespace and removes comments.
    lines = list(original.lines(data))
    script = '\n'.join(lines)
    emits = re.findall(r'\binitctl\s+emit\s+(?:--no-wait\s+)?([\w-]+)', script)
    # Preserve the historical TSV's direct starts before load-launcher entries.
    calls = list(job_starts(lines))
    starts = (name for deferred in (False, True) for name, kind in calls if (kind == 'launcher') == deferred)
    return [join(re.findall('^'+name+r'\s+(.+)$', script, re.M)) for name in ('start on', 'stop on')] + [
        join(emits), join(starts), 'yes' if 'respawn' in lines else '']


def join(items):
    return '|'.join(dict.fromkeys(items))


def programs(data, retail):
    # Inventory executable references, including wrappers. Do not execute
    # commands or infer which side of an if statement runs.
    candidates = re.findall(r'(?<![\w/.-])/(?:opt/|(?:usr/)?(?:s?bin|lib)/)[\w+./-]+', data)
    return list(dict.fromkeys(p[1:] for p in candidates if p[1:] in retail and retail[p[1:]].mode & 0o111
                              and retail[p[1:]].kind in ('-', 'l')))


def table(out, name, header, rows):
    require(len(set(header)) == len(header), 'profile label collides with '+name+' column')
    with (out/(name+'.tsv')).open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(header)
        for row in rows:
            require(len(row) == len(header), 'invalid columns in '+name)
            writer.writerow(row)


def bus_names(texts, bus):
    names = defaultdict(list)
    for path, data in texts.items():
        if descriptor(path) == bus+'-bus':
            for name in values(data, 'Name'):
                names[name].append(path)
    return names


def overlay_job_gaps(files, texts, data):
    """Find direct lost edges only. External events and conditional branches can still exist."""
    def jobs(index):
        return {p[len(original.PREFIX):-5]: text for p, text in index.items() if descriptor(p) == 'upstart'}

    def producers(index):
        starts, emits = defaultdict(set), defaultdict(set)
        for name, body in index.items():
            trigger, _, events, targets, _ = job(body)
            if trigger:
                starts[name].add(name)
            for target in filter(None, targets.split('|')):
                starts[target].add(name)
            for event in filter(None, events.split('|')):
                emits[event].add(name)
        return starts, emits

    stock, current = jobs(texts), jobs(data)
    starts, emits = producers(stock)
    effective_starts, effective_emits = producers(current)
    for line in original.lines(data.get('etc/init.conf', '')):
        match = re.fullmatch(r'(mandatory(?:binary)?) /(\S+)', line)
        if match:
            path = resolve(files, match[2])
            if not path or (match[1] == 'mandatorybinary' and not files[path].mode & 0o111):
                yield 'etc/init.conf', match[1], match[2], match[2]
    if not any(job(body)[0] == 'startup' for body in current.values()):
        for name, body in sorted(stock.items()):
            if job(body)[0] == 'startup':
                yield 'startup', 'lost-listener', name, name
    for name, body in sorted(current.items()):
        trigger = job(body)[0]
        for condition in re.split(r'\s+(?:and|or)\s+', trigger):
            words = condition.strip('() ').split()
            if not words:
                continue
            relation = 'alternative' if ' or ' in trigger else 'trigger'
            if words[0] in ('started', 'starting', 'stopped', 'stopping') and len(words) > 1:
                target = words[1]
                if target not in current:
                    yield name, relation, condition, target
                elif starts[target] and not effective_starts[target]:
                    yield name, relation+'-lost-starter', condition, join(sorted(starts[target]))
            elif emits[words[0]] and not effective_emits[words[0]]:
                yield name, relation+'-lost-emitter', condition, join(sorted(emits[words[0]]))
        for target, relation in dict.fromkeys(job_starts(original.lines(body))):
            if target not in current:
                yield name, relation, target, target


def effective_jobs(out, retail, texts, images):
    """Compare the mounted directory with the locked root, independent of job generation."""
    stock = {p.removeprefix('etc/init/'): p for p in texts if descriptor(p) == 'upstart'}
    rows, counts, gaps = [], {}, []
    for label, (files, _, data, facts) in images.items():
        overlay = 'overlay' in facts
        root = original.PREFIX if overlay else 'etc/board-jobs/'
        board = {p.removeprefix(root): p for p in files if p.startswith(root) and p.endswith('.conf')}
        require(bool(board) == bool(facts.get('upstart')), 'job directory and supervisor disagree')
        if overlay:
            first = {}
            for consumer, relation, condition, missing in overlay_job_gaps(files, texts, data):
                marker = condition if condition in facts.get('native_event_markers', ()) else ''
                required = relation not in ('optional-start', 'launcher') and not relation.startswith('alternative')
                mark = required and consumer not in first
                if mark:
                    first[consumer] = dict(relation=relation, condition=condition, missing=missing, init_marker=marker)
                gaps.append([label, consumer, relation, condition, missing, marker, 'yes' if mark else ''])
            facts['first_job_gaps'] = first
        counts[label] = Counter()
        for name in sorted(stock.keys() | board.keys()):
            source, path = stock.get(name), board.get(name)
            expected = retail[source].digest if source else ''
            current = files[path].digest if path else ''
            if path:
                require(files[path].kind == '-' and path in data, 'invalid job file '+path)
            if not path and overlay and source in exclusions.EXCLUDED_JOBS:
                state = 'whiteout'
            elif not path:
                state = 'unmatched' if board else 'no-upstart'
            elif not source:
                state = 'board-only'
            else:
                state = 'identical' if expected == current else 'adapted'
            counts[label][state] += 1
            rows.append([label, name[:-5], state, expected, current,
                         *job(texts[source] if source else ''), *job(data[path] if path else '')])
    attributes = ('start_on', 'stop_on', 'emit', 'start', 'respawn')
    table(out, 'effective-jobs', ['profile', 'job', 'comparison', 'retail_sha256', 'board_sha256',
          *('retail_'+k for k in attributes), *('board_'+k for k in attributes)], rows)
    if any('overlay' in image[3] for image in images.values()):
        table(out, 'overlay-job-gaps', ['profile', 'consumer', 'relation', 'condition', 'missing_job_reference',
                                       'init_marker', 'first'], gaps)
    return counts


def activation_overrides(out, texts, images):
    from core.pr13.first_use import ACTIVATION
    import upstart
    rows = []
    for label, (files, _, data, facts) in images.items():
        if 'overlay' in facts:
            for path, text in sorted(data.items()):
                if descriptor(path).endswith('-bus') and texts.get(path) != text:
                    rows.append([label, path, pr13_layer.BOARD_DIR+'/'+path, join(values(text, 'Name')),
                                 join(values(texts.get(path, ''), 'Exec')), join(values(text, 'Exec'))])
            continue
        require((upstart.MESSAGING_RAM in files) == (facts.get('pr13_local_actions') is True),
                'wrong Messaging override profile')
        for path, override in ((upstart.BROWSER, upstart.BROWSER_RAM), (ACTIVATION, upstart.MISSION_RAM),
                               (local.MESSAGING_SERVICE, upstart.MESSAGING_RAM)):
            if override not in files:
                continue
            require(path in texts and path in data and override in data and
                    values(texts[path], 'Name') == values(data[override], 'Name'),
                    'unexpected activation replacement '+path)
            if override == upstart.MESSAGING_RAM:
                require(texts[path] == data[path] and
                        upstart.messaging_activation(texts[path].encode()) == data[override].encode(),
                        'wrong effective Messaging activation')
            rows.append([label, path, override, join(values(texts[path], 'Name')),
                         join(values(texts[path], 'Exec')), join(values(data[override], 'Exec'))])
    table(out, 'activation-overrides', ['profile', 'path', 'override', 'name', 'retail_exec', 'effective_exec'], rows)
    return Counter(row[0] for row in rows)


def bus_config(data, bus):
    """Collect declarations from the actual includes, without simulating D-Bus rule precedence."""
    directory = 'etc/dbus-1/'
    root = ET.fromstring(data[directory+bus+'.conf'])
    for child in list(root):
        if child.tag not in ('include', 'includedir') or child.get('if_selinux_enabled') == 'yes':
            continue
        path = posixpath.normpath(posixpath.join('/', directory, child.text)).lstrip('/')
        if child.tag == 'includedir':
            paths = sorted(p for p in data if posixpath.dirname(p) == path and p.endswith('.conf'))
        elif path not in data and child.get('ignore_missing') == 'yes':
            continue
        else:
            paths = [path]
        for included in paths:
            require(included in data, 'missing D-Bus include '+included)
            fragment = ET.fromstring(data[included])
            require(fragment.tag == 'busconfig' and not any(e.tag in ('include', 'includedir') for e in fragment),
                    'unexpected nested D-Bus configuration '+included)
            root.extend(fragment)
    return root


def session_directory(config, overlay):
    return ((overlay and config.find('standard_session_servicedirs') is not None) or
            [e.text for e in config.findall('servicedir')] == ['/'+media.BUS.rstrip('/')])


def declares_owner(config, name):
    return any(rule.get('own') in ('*', name) for rule in config.iter('allow'))


def declares_signal(config, member):
    """Check the relevant broadcast declarations, including the retail default allow."""
    target = dict(send_type='signal', send_interface='com.nokia.startup.signal',
                  send_path='/com/nokia/startup/signal', send_member=member)
    allowed = False
    for scope in ("context='default'", "user='root'", "context='mandatory'"):
        for policy in config.findall('policy[@'+scope+']'):
            for rule in policy:
                if rule.attrib and all(k in target and value in (target[k], '*')
                                       for k, value in rule.attrib.items()):
                    allowed = rule.tag == 'allow'
    return allowed


def retail_publisher(texts, data, name):
    """Validate the original post-start sequence independently of the other publisher."""
    def source(job):
        path = original.PREFIX+job+'.conf'
        return data.get(path, '') if job+'.conf' == name else texts[path]

    try:
        original.startup_publications(source)
    except ValueError:
        return False
    return True


def retail_session_daemon(commands):
    """The original session daemon owns both output FDs and stops with xsession."""
    daemon = ['script', 'exec 5>/tmp/dbus-info-address 6>/tmp/dbus-info-pid',
              'exec /usr/bin/aegis-exec -u user -l "exec dbus-daemon --session --nofork '
              '--print-address=5 --print-pid=6"', 'end script']
    stops = [s for s in commands if s.startswith('stop on ')]
    return (commands.count('script') == 1 and
            stops in (['stop on stopped xsession'], ['stop on stopped xsession or core_shutdown']) and
            any(commands[i:i+len(daemon)] == daemon for i in range(len(commands))))


def activation(out, texts, images):
    rows, counts = [], {}
    for bus in ('system', 'session'):
        stock = bus_names(texts, bus)
        records = {}
        counts[bus] = {}
        for label, (_, _, data, _) in images.items():
            services = bus_names(data, bus)
            policy = bus_config(data, bus)
            own = {node.get('own') for node in policy.iter('allow') if node.get('own')}
            records[label] = services, own
            counts[bus][label] = dict(declared=len(services), shared=len(stock.keys() & services.keys()),
                                      explicit=len(stock.keys() & own),
                                      wildcard_own='*' in own,
                                      declared_with_rule=len(services.keys() & own))
        for name in sorted(set(stock).union(*(s for s, _ in records.values()))):
            fields = [bus, name, join(stock.get(name, []))]
            for services, own in records.values():
                fields.extend((join(services.get(name, [])), 'yes' if name in own else ''))
            rows.append(fields)
    table(out, 'activation', ['bus', 'name', 'retail',
          *(k for label in images for k in (label, label+'_own'))], rows)
    return counts


def signal_policy(bus, member):
    """Check the projected subset of D-Bus policy, including rule order."""
    target = dict(send_type='signal', send_interface='com.nokia.startup.signal',
                  send_path='/com/nokia/startup/signal', send_member=member)
    default, root = [], []
    for policy in bus.findall('policy'):
        for rule in policy:
            if any(key in rule.attrib for key in target) and all(
                    rule.get(key, '*') in ('*', value) for key, value in target.items()):
                if policy.get('user') == 'root':
                    root.append((rule.tag, rule.attrib))
                elif policy.get('context') == 'default':
                    default.append((rule.tag, rule.attrib))
                elif rule.tag == 'allow':
                    return False
    return (bus.find("policy[@context='default']/allow[@user='root']") is not None and
            default[-1:] == [('deny', dict(send_type='signal', send_interface=target['send_interface']))] and
            root == [('deny', dict(send_type='signal')), ('allow', target)])


def session_policy(session, name, *, local_message=False):
    """Match the 6T's narrow session policy, not arbitrary D-Bus configurations."""
    default = session.find("policy[@context='default']")
    if (default is None or default.find("allow[@user='user']") is None or
            default.find("allow[@send_destination='*']") is None or
            len(session.findall(f"policy[@context='default']/allow[@own='{name}']")) != 1 or
            session.find(".//allow[@own='*']") is not None or
            any(rule.get('own') in (name, '*') for rule in session.iter('deny'))):
        return False
    if local_message:
        # The two services have one executable. A destination-only deny
        # would also interfere with the application's ordinary interface.
        interface, _, member = local.ACTIONS[local.MESSAGE][1].rpartition('.')
        call = dict(send_destination=name, send_type='method_call')
        scope = call | dict(send_interface=interface)
        rules = [(policy is default, rule.tag, rule.attrib) for policy in session.findall('policy')
                 for rule in policy if any(k.startswith('send_') for k in rule.attrib)]
        # applifed sends a lowercase ping to / without an interface.
        return rules == [(True, 'allow', dict(send_destination='*')), (True, 'deny', scope),
                         (True, 'allow', scope | dict(send_path='/', send_member=member)),
                         (True, 'allow', call | dict(send_path='/', send_member='ping'))]
    return not any(rule.get('send_destination') in (name, '*') for rule in session.iter('deny'))


def static_handoffs(retail, texts, desktop):
    """Inspect packaged inputs, independent of the generated jobs and any capture."""
    import upstart
    files, _, data, facts = desktop
    overlay = 'overlay' in facts
    root = original.PREFIX if overlay else upstart.ROOT
    board = {p.removeprefix(root): list(original.lines(text)) for p, text in data.items() if p.startswith(root)}
    system = bus_config(data, 'system')
    session = bus_config(data, 'session')
    setup = facts.get('pr13_setup')
    rows = {}

    def executable(path, source=None, *, library=False):
        source = source or path
        return (path in files and source in retail and files[path].kind == '-' and
                files[path].mode & (0o444 if library else 0o111) and files[path].digest == retail[source].digest)

    def record(key, bus, declaration, trigger, provider, client, policy, stop, manual, marker, checks):
        source = 'usr/lib/libcontentaction.so.0.0.0' if client == 'lib/libcontentaction.so.0' else client
        if overlay and client == 'lib/libcontentaction.so.0':
            client = lookup(files, 'libcontentaction.so.0')
        checks.update(policy=policy, manual=not manual,
                      client_input=executable(client, source, library=overlay and '.so' in source))
        if not overlay:
            checks['marker'] = marker in board
        gaps = join(name for name, ok in checks.items() if not ok)
        if overlay:
            # A visible policy fragment or stock command does not establish a
            # bus owner, a successful signal or the 6T's instrumented handoff.
            state = 'gap' if gaps else 'declared'
        elif not setup:
            state = 'isolated' if not facts.get('upstart') else 'partial-upstart'
        elif marker not in board and manual:
            state = 'legacy'
        else:
            state = 'gap' if gaps else 'projected'
        rows[key] = dict(setup=setup or '', bus=bus, declaration=declaration, trigger=trigger, provider=provider,
                         client_input=client, policy=('declared' if overlay else 'matched') if policy else 'gap',
                         stop_contract=stop, manual=join(manual), gaps=gaps, state=state)

    bus_send, level = original.startup_publications(lambda name: texts[original.PREFIX+name+'.conf'])
    monitor = upstart.STARTUP_MONITOR
    observer = ('start on starting xsession/dbus' in board.get(monitor+'.conf', []) and
                'expect stop' in board[monitor+'.conf'] and
                board.get(monitor+'.sh') == ['exec /bin/bus-check startup-signals'])
    bus_job = board.get('xsession/dbus.conf', [])
    if overlay:
        daemon = retail_session_daemon(bus_job) and executable('usr/bin/dbus-daemon')
    else:
        daemon = ('exec /init /bin/dbus-daemon' in bus_job and 'stop on stopped xsession' in bus_job and
                  executable('bin/dbus-daemon', 'usr/bin/dbus-daemon'))
    for key, client in SIGNAL_CLIENTS.items():
        name = original.STARTUP_SIGNALS[key]+'.conf'
        commands = board.get(name, [])
        if key == 'session_started':
            expected = ['echo "export DBUS_SESSION_BUS_ADDRESS=$address" > /tmp/session_bus_address.user', bus_send]
            start = 'fajita-session-requested'
        else:
            expected = list(level)
            start = 'started xomap and stopped tracker-init RESULT=ok and fajita-desktop-ready'
        senders = [p for p, lines in board.items() for line in lines
                   if 'dbus-send' in line and 'com.nokia.startup.signal.'+key in line]
        body = '\n'.join(commands).partition('post-start script\n')[2].partition('\nend script')[0].splitlines()
        trigger = job(data.get(root+name, ''))[0]
        manual = ['bin/screen-service'] if key in facts['screen_signals'] else []
        checks = dict(publisher=senders == [name], sender=executable('usr/bin/dbus-send'))
        if overlay:
            policy = declares_signal(system, key)
            checks['command'] = retail_publisher(texts, data, name)
            if key == 'session_started':
                checks['session'] = daemon
            if not trigger:
                trigger = join(p for p, lines in board.items()
                               if any(target+'.conf' == name for target, _ in job_starts(lines)))
            checks['trigger'] = bool(trigger) and name[:-5] not in facts.get('first_job_gaps', {})
        else:
            policy = signal_policy(system, key)
            checks.update(trigger=trigger == start, observer=observer,
                          command=any(body[i:i+len(expected)] == expected for i in range(len(body))))
        record(key, 'system', original.PREFIX+name, trigger, '|'.join(senders), client, policy,
               '', manual, monitor+'.conf', checks)

    stock, current = (bus_names(index, 'session') for index in (texts, data))
    opposite = bus_names(data, 'system')
    end = original.TRACKER_STOP
    control = 'exec /'+original.TRACKER_CONTROL+' -t > /dev/null'
    retail_stop = list(original.lines(texts[original.PREFIX+end+'.conf']))
    require('start on stopped xsession' in retail_stop and
            control.replace('exec ', 'exec /usr/bin/aegis-exec -s -u user ') in retail_stop,
            'unexpected retail Tracker stop')
    for name, (source, target) in session_services.SERVICES.items():
        role, client, log = SESSION_CLIENTS[target]
        command = '/'+target
        require(stock[name] == [source] and values(texts[source], 'Exec') == [command],
                'unexpected retail activation '+name)
        paths = current.get(name, [])
        providers = [value for p in paths for value in values(data[p], 'Exec')]
        policy = declares_owner(session, name) if overlay else session_policy(session, name)
        manual = ['init:'+log] if log in facts['manual_launch_markers'] else []
        binary = re.compile(r'(?<![\w.-])'+re.escape(posixpath.basename(command))+r'(?![\w.-])')
        destination = re.compile(r'(?<![\w.-])'+re.escape(name)+r'(?![\w.-])')
        manual += [p for p, lines in board.items() if any(binary.search(line) or
                   ('StartServiceByName' in line and destination.search(line)) for line in lines)]
        checks = dict(declaration=paths == [source] and not opposite.get(name) and
                      providers == [command] and data.get(source) == texts[source],
                      target=executable(target),
                      directory=session_directory(session, overlay),
                      session=daemon)
        stop = 'session bus exit'
        if role == 'TrackerStore':
            if overlay:
                checks['stop'] = board.get(end+'.conf') == retail_stop and executable(original.TRACKER_CONTROL)
            else:
                checks.update(stop=board.get(end+'.conf') == retail_stop[:-1]+['exec /init --launch'] and
                              board.get(end+'.sh') == [control] and executable(original.TRACKER_CONTROL),
                              receipt='start on stopped '+end in board.get(upstart.TRACKER_RESULT+'.conf', []))
            stop = end+' on stopped xsession'
        record(role, 'session', source, name, '|'.join(providers), client, policy, stop, manual, end+'.conf', checks)
    return rows


def observed_handoffs(ui, rows):
    """Only the verifier's publisher and activation receipts count as observations."""
    signals = ui.get('upstart', {}).get('startup_signals', {})
    services = ui.get('buses', {}).get('activation', {})
    observed = {}
    for key, row in rows.items():
        if row['state'] != 'projected':
            observed[key] = 'unobserved'
        elif key in SIGNAL_CLIENTS:
            require(signals.get(key) == original.STARTUP_SIGNALS[key], 'wrong startup publisher')
            observed[key] = 'published'
        else:
            service = services[key]
            if service['state'] == 'idle':
                require(key == 'Mapper' and not service['ready'] and service['pid'] == 0 and service['exited'] is False,
                        'unexpected idle owner')
                observed[key] = 'idle'
            else:
                require(service['state'] == 'active' and service['pid'] > 1 and service['exited'] is True,
                        'missing service exit')
                observed[key] = 'ready+exited' if service['ready'] else 'later+exited'
            if key == 'TrackerStore':
                require(service['ready'] and services['tracker_stop'] == 'ok', 'missing Tracker stop')
                observed[key] += '+stop'
            elif services['resolved']:
                require(service['state'] == 'active', 'unexpected result without Mapper')
                observed[key] += '+resolved'
    return observed


def capture_handoffs(folder, status, rootfs, facts, rows):
    """Reject foreign evidence before attributing any check to this image."""
    state = 'rejected'
    try:
        manifest = (folder/'manifest.json').read_bytes()
        require(sha(manifest) == facts['manifest'], 'changed image')
        meta = json.loads(manifest)
        require(meta['mode'] in ('panel', 'ui-check'), 'not a paired desktop')
        mode = hardware.launch_mode(meta)
        if mode is None and 'pr13_layer' in meta:
            mode = 'pr13'
        if meta.get('feedback_test'):
            mode = 'feedback'
        if mode in (*wcn739.LAUNCHES, 'ui-check', 'driver-desk', 'pr13', 'feedback'):
            require((folder/(mode+'-requested')).read_text() == meta['sha256']+'\n', 'wrong one-use ticket')
        verify.check_paired_return(meta, folder, status)
        argv = [str(folder), '--rootfs', str(rootfs), '--capture', str(status), '--check-shader', '--require-hardware']
        if meta.get('probe'):
            argv.extend(['--probe', meta['probe']])
        state = 'failed'
        with redirect_stdout(io.StringIO()):
            result = verify.main(argv)
        state = 'rejected'
        require((folder/'manifest.json').read_bytes() == manifest and result['paired_return']['slots_unchanged'],
                'changed image or failed return')
        state = 'failed'
        return 'verified', observed_handoffs(result['retail_ui'], rows)
    except FileNotFoundError:
        return 'missing', {}
    except (ValueError, OSError, KeyError, TypeError, SystemExit):
        return state, {}


def handoffs(out, retail, texts, images, locations, captures, rootfs):
    fields = ['setup', 'bus', 'declaration', 'trigger', 'provider', 'client_input', 'policy', 'stop_contract',
              'manual', 'gaps', 'state', 'capture', 'runtime']
    profiles, records = {}, []
    for label, image in images.items():
        rows = static_handoffs(retail, texts, image)
        state, evidence = 'not-requested', {}
        if label in captures:
            state, evidence = capture_handoffs(locations[label], captures[label], rootfs, image[3], rows)
        for key, row in rows.items():
            row.update(capture=state, runtime=evidence.get(key, 'unobserved'))
            records.append([label, key, *(row[field] for field in fields)])
        profiles[label] = rows
    table(out, 'handoffs', ['profile', 'item', *fields], records)
    return profiles


def compare_startup(out, images, baseline):
    """Compare the packaged startup inputs without regenerating the jobs."""
    def selected(files):
        return {p: f for p, f in files.items() if
                p.startswith(('etc/board-', 'etc/init/')) or p == 'etc/init.conf' or
                descriptor(p) in ('system-bus', 'session-bus', 'dbus-config')}

    def describe(entry):
        if entry is None:
            return ''
        return f'{entry.mode:o} {entry.uid} {entry.gid} {entry.digest}'.rstrip()

    files, _, _, facts = images[baseline]
    reference = selected(files)
    rows = []
    for label, (files, _, _, profile) in images.items():
        if label == baseline:
            continue
        for key in ('upstart', 'pr13_setup', 'radio', 'screen_signals', 'manual_launch_markers'):
            if facts.get(key) != profile.get(key):
                rows.append([label, key, 'configuration', facts.get(key), profile.get(key)])
        current = selected(files)
        for path in sorted(reference.keys() | current.keys()):
            old, new = reference.get(path), current.get(path)
            change = compare(old, new)
            if change != 'same':
                rows.append([label, path, change, describe(old), describe(new)])
    table(out, 'startup-delta', ['profile', 'path', 'change', 'baseline', 'candidate'], rows)
    return Counter(row[0] for row in rows)


def compare_defaults(out, texts, images, baseline):
    """An unrelated new handler must never hide a lost key in a count."""
    base = 'usr/share/applications/'
    path = base+'defaults.list'
    stock = associations(texts[path])

    def gaps(label):
        files, _, data, _ = images[label]
        actual = associations(data.get(path, ''))
        return {(key, target, 'missing') for key, targets in stock.items() for target in targets
                if not resolve(files, base+target)} | {
                    (key, target, reason) for key in stock.keys() | actual.keys()
                    for reason, diff in (('removed', stock.get(key, set()) - actual.get(key, set())),
                                         ('added', actual.get(key, set()) - stock.get(key, set())))
                    for target in diff}

    previous = gaps(baseline)
    rows = []
    for label in images:
        if label == baseline:
            continue
        current = gaps(label)
        for kind, changes in (('new', current-previous), ('resolved', previous-current)):
            rows.extend((label, kind, *row) for row in sorted(changes))
    table(out, 'defaults-delta', ['profile', 'change', 'key', 'target', 'gap'], rows)
    return Counter(row[1] for row in rows)


def index_components(out, retail, texts, images, status):
    catalog, jobs, handlers, links = [], [], [], []
    queues = review_queues()
    categories = defaultdict(Counter)
    for path in sorted(texts):
        data, kind = texts[path], descriptor(path)
        if not kind:
            continue
        states = status(path)
        categories[kind].update(['retail'])
        categories[kind].update(label for label, state in zip(images, states, strict=True) if state != 'absent')
        name = join(values(data, 'Name')[:1]) if kind.endswith('-bus') else ''
        if kind == 'mservice':
            name = join(re.findall(r'<name>([^<>]+)</name>', data)[:1])
        method = join(values(data, 'X-Maemo-Method'))
        refs = programs(data if kind == 'upstart' else '\n'.join(values(data, 'Exec')), retail)
        visibility = join(values(data, 'NotShowIn') + values(data, 'NoDisplay'))
        catalog.append([kind, path, name, method, visibility, join(refs), *states])
        if kind == 'upstart':
            jobs.append([path, queues[path], *job(data), join(refs), *states])
        for ref in refs:
            links.append([path, ref, *[resolve(value[0], ref) or '' for value in images.values()]])
    table(out, 'components', ['kind', 'path', 'service', 'method', 'visibility_flags', 'program_refs', *images], catalog)
    table(out, 'jobs', ['path', 'queue', 'start_on', 'stop_on', 'emit', 'start', 'respawn', 'program_refs', *images], jobs)
    table(out, 'programs', ['descriptor', 'reference', *images], links)
    base = 'usr/share/applications/'
    counts, changes = {}, []
    for name in ('defaults.list', 'mimeinfo.cache'):
        rows = associations(texts[base+name])
        counts[name] = dict(keys=len(rows), targets=len(set.union(*rows.values())))
        for label, (files, _, data, _) in images.items():
            actual = associations(data.get(base+name, ''))
            missing = {t for targets in rows.values() for t in targets if not resolve(files, base+t)}
            changed = {k for k in rows.keys() | actual.keys() if actual.get(k) != rows.get(k)}
            unresolved = sorted(k for k, v in rows.items() if v and v <= missing)
            counts[name][label] = dict(absent=sorted(missing), no_target=len(unresolved),
                                       missing_keys=unresolved, changed_keys=len(changed))
            for key in sorted(changed):
                changes.append([label, name, key, join(sorted(rows.get(key, ()))),
                                join(sorted(actual.get(key, ())))])
        for key, targets in sorted(rows.items()):
            for item in sorted(targets):
                path = base+item
                handlers.append([name, key, path, descriptor(path) if path in retail else '', *status(path)])
    table(out, 'actions', ['table', 'key', 'target', 'retail_kind', *images], handlers)
    table(out, 'association-changes', ['profile', 'table', 'key', 'retail', 'packaged'], changes)
    return dict(components=categories, associations=counts, job_queues=Counter(queues.values()),
                effective_jobs=effective_jobs(out, retail, texts, images),
                activation_overrides=activation_overrides(out, texts, images),
                activation=activation(out, texts, images))


def lookup(fs, soname):
    return resolve(fs, 'lib/'+soname) or resolve(fs, 'usr/lib/'+soname) or ''


def session_access(entry, *, execute=False):
    """Mode of the resolved file for the 1000:1000 client with no supplementary groups."""
    shift = 6 if entry.uid == 1000 else 3 if entry.gid == 1000 else 0
    required = 5 if execute else 4
    return (entry.mode >> shift) & required == required


def default_routes(out, retail, texts, needed, images):
    """Trace the original declarations even when a missing desktop file hides the next gap."""
    import message_bus

    def triggers(table):
        keys = defaultdict(list)
        for key, targets in sorted(table.items()):
            for target in targets:
                keys[target].append(key)
        return keys

    defaults, cache = associations(texts[media.DEFAULTS]), associations(texts[media.CACHE])
    keys, mimes = triggers(defaults), triggers(cache)
    routes = dict(action_routes.declarations(texts, keys))
    stock = bus_names(texts, 'session')
    profiles = {}
    for label, (files, sources, data, facts) in images.items():
        overlay = 'overlay' in facts
        actual = associations(data.get(media.DEFAULTS, ''))
        actual_cache = associations(data.get(media.CACHE, ''))
        session = bus_config(data, 'session')
        current, opposite = bus_names(data, 'session'), bus_names(data, 'system')
        providers = action_routes.plugins(data)
        bound = facts.get('layer', {}).get('media', ())
        profiles[label] = {}
        for target, route in routes.items():
            path = media.APPS+target
            gaps = ['trigger:'+key for key in keys[target] if defaults[key] != actual.get(key)]
            unknown, programs, clients = [], [], []
            rule = ''

            def check_file(kind, source, *, dest=None, executable=False):
                ref = resolve(retail, source)
                found = resolve(files, source if dest is None else dest)
                if not ref:
                    unknown.append(source)
                elif (not found or files[found].digest != retail[ref].digest or
                      (ref in texts and data.get(found) != texts[ref])):
                    gaps.append(kind+':'+source)
                elif not session_access(files[found], execute=executable):
                    gaps.append('mode:'+source)
                else:
                    for lib in needed.get(ref, ()):
                        provider = lookup(files, lib)
                        if not provider or not session_access(files[provider]):
                            gaps.append('needed:'+ref+':'+lib)

            def command_paths(source, command):
                paths = action_routes.executables(command)
                if not paths:
                    unknown.append('exec:'+source)
                for program in paths:
                    if program not in programs:
                        programs.append(program)
                        check_file('program', program, executable=True)

            def client(soname):
                clients.append(soname)
                check_file('client', 'usr/lib/'+soname, dest=lookup(files, soname))

            def activation(name):
                paths = stock.get(name, [])
                if len(paths) != 1:
                    unknown.append(name)
                    return
                source, = paths
                if current.get(name) != paths or opposite.get(name):
                    gaps.append('activation:'+name)
                check_file('activation', source)
                if not session_directory(session, overlay):
                    gaps.append('directory:'+name)
                limited = name == local.MESSAGING and facts.get('radio', 'offline') == 'offline'
                if not session_policy(session, name, local_message=limited):
                    if overlay and not limited and declares_owner(session, name):
                        # The full retail policy is outside the narrow board
                        # checker. A wildcard or a translated allow is only a declaration.
                        unknown.append('policy:'+name)
                    else:
                        gaps.append('policy:'+name)
                if limited:
                    remote = set(message_bus.SMS_NAMES) - {name}
                    if ((message_bus.SMS.keys() - {source}) & files.keys() or current.keys() & remote or
                            any(rule.get('own') in remote for rule in session.iter('allow'))):
                        gaps.append('transport:'+name)
                commands = values(texts[source], 'Exec')
                if len(commands) != 1:
                    unknown.append('exec:'+source)
                else:
                    command_paths(source, commands[0])

            check_file('target', path)
            if route.match in ('unknown', 'ambiguous'):
                unknown.append(route.match)
            if target in media.ACTIONS:
                name, method, count = media.ACTIONS[target]
                if (route.service, route.method, len(keys[target])) != (name, method, count) or not route.xml:
                    unknown.append('media-declaration')
            if target in local.ACTIONS:
                name, method, expected_keys, expected_mimes = local.ACTIONS[target]
                interface = method.rpartition('.')[0]
                program, service = local.SERVICES[name]
                xml, plugin = (local.XML, local.PLUGIN) if target == local.CONTACT else ('', '')
                if ((route.service, route.method, route.xml, route.plugin) != (name, method, xml, plugin) or
                        set(keys[target]) != expected_keys or set(mimes[target]) != expected_mimes or
                        stock.get(name) != [service] or values(texts[service], 'Interface') != [interface]):
                    unknown.append('local-declaration')
                gaps.extend('mime:'+key for key in mimes[target] if cache[key] != actual_cache.get(key))
                registered = [p for p, text in data.items() if descriptor(p) == 'session-bus'
                              and interface in values(text, 'Interface')]
                if registered != [service]:
                    gaps.append('interface:'+interface)
                matches = [p for p, (owner, _, names) in providers.items() if owner == name or interface in names]
                if matches != ([xml] if xml else []):
                    gaps.append('provider:'+interface)
                rule = local.HIGHLIGHT if target == local.CONTACT else local.TRACKER
                check_file('rule', rule)
            if target in media.ACTIONS or target in local.ACTIONS:
                for table_path in (media.DEFAULTS, media.CACHE, 'usr/share/mime/mime.cache'):
                    check_file('table', table_path)
                client('libcontentaction.so.0')
                if facts.get('probe') in ('media', 'local_actions'):
                    check_file('client', media.TOOL, executable=True)
            if route.xml or target in local.ACTIONS:
                activation('com.nokia.MServiceFw')
            if route.xml:
                check_file('xml', route.xml)
                check_file('plugin', route.plugin)
            if route.service:
                activation(route.service)
            if target in local.ACTIONS:
                # The UI entry uses the same executable and a different bus name.
                # It cannot stand in for the hidden content action.
                activation(local.APP_NAMES[target])
                check_file('application', media.APPS+posixpath.basename(program)+'.desktop')
                if target == local.CONTACT:
                    client('libmaemomeegotouchcontactsinterface.so.1')
                else:
                    client('libmessagingif0.so.0')
                    client('libcommhistory.so.0')
                    activation('org.freedesktop.Tracker1')
            if route.command is not None:
                # PR1.3 libcontentaction checks X-Maemo-Service before Exec.
                # For a plain service launch the program comes from activation().
                entry = media.properties(texts[path])
                service_launch = (route.match == 'explicit' and entry.get('Type') == 'Application' and
                                  'X-Maemo-Method' not in entry and 'X-Osso-Service' not in entry)
                if not service_launch:
                    command_paths(path, route.command)
            if target == 'musicsuiteplaylistinterface.desktop':
                for source in sorted(media.RUNTIME):
                    check_file('runtime', source)
                if (media.ALIAS not in retail or media.ALIAS not in files or
                        files[media.ALIAS].link != retail[media.ALIAS].link or
                        resolve(files, media.ALIAS) != media.MAGIC):
                    gaps.append('link:'+media.ALIAS)
            source = 'read-only-bind' if path in bound else 'packaged' if path in files else 'absent'
            if overlay and path in files:
                source = 'retail-lower' if path in sources else 'board-override'
            profiles[label][target] = dict(
                keys=join(keys[target]), mime_keys=join(mimes[target]), resolved=resolve(files, path) or '',
                app_service=local.APP_NAMES.get(target, ''), rule=rule, clients=join(clients),
                source=source,
                method=route.method, match=route.match, service=route.service, candidates=join(route.candidates),
                xml=route.xml, plugin=route.plugin, activation=join(stock.get(route.service, ())),
                desktop_exec=route.command or '', programs=join(programs), retail_unresolved=join(unknown),
                first_gap=gaps[0] if gaps else '', gaps=join(gaps),
                state='gap' if gaps else 'unresolved' if unknown else 'projected')
    fields = ['keys', 'resolved', 'source', 'method', 'match', 'service', 'candidates', 'xml', 'plugin',
              'activation', 'programs', 'retail_unresolved', 'first_gap', 'gaps', 'state',
              'mime_keys', 'app_service', 'rule', 'clients', 'desktop_exec']
    table(out, 'action-routes', ['profile', 'target', *fields],
          ([label, target, *(row[f] for f in fields)] for label, profile in profiles.items()
           for target, row in profile.items()))
    return profiles


def dependencies(out, retail, needed, images, originals):
    # This is a name inventory on the two standard PR1.3 paths, not a
    # dynamic linker. A private search path or a preloaded ABI can differ.
    all_sets = [retail, *(files for files, *_ in images.values())]
    providers = {lib: [lookup(fs, lib) for fs in all_sets] for lib in set().union(*needed.values())}
    selected_missing = {label: sorted({lib for path in paths & needed.keys() for lib in needed[path]
                                       if not providers[lib][i]})
                        for i, (label, paths) in enumerate(originals.items(), start=1)}
    table(out, 'needed', ['retail_elf', 'needed', 'retail', *images],
          ([name, lib, *providers[lib]] for name, deps in sorted(needed.items()) for lib in deps))
    return dict(elf=len(needed), edges=sum(map(len, needed.values())), names=len(providers),
                unresolved_selected=selected_missing,
                unresolved={label: sum(not paths[i] for paths in providers.values())
                            for i, label in enumerate(('retail', *images))})


def removed_games(retail, games):
    prefixes = tuple(game+'/' for game in games)
    return {p for p in retail if p in games or p.startswith(prefixes)}


def project_overlay(retail, texts, image):
    """Replace the outer archive view with the merged root before transient mounts."""
    files, sources, data, facts = image
    overlay = facts['overlay']
    games = facts['layer'].get('excluded_games', [])
    require('media' not in facts['layer'] and overlay['excluded_games'] == games and
            (not games or games == sorted(pr13_layer.GAME_DIRS)),
            'unexpected OverlayFS game selection or media bindings')
    removed = removed_games(retail, games)
    whiteouts = exclusions.whiteout_paths(set(retail))
    require(data.get(pr13_layer.WHITEOUTS) == '\n'.join(whiteouts)+'\n' and
            len(whiteouts) == overlay['whiteouts'], 'packaged whiteouts differ from reviewed exclusions')
    placement = dict.fromkeys(retail, 'retail-lower')
    placement.update(dict.fromkeys(removed, 'pruned-game'))
    placement.update(dict.fromkeys(whiteouts, 'whiteout'))
    merged = {path: entry for path, entry in retail.items() if placement[path] == 'retail-lower'}
    content = {path: text for path, text in texts.items() if path in merged}
    prefix = pr13_layer.BOARD_DIR+'/'
    for path, entry in files.items():
        if not path.startswith(prefix):
            continue
        dest = path.removeprefix(prefix)
        require(dest not in removed and dest not in whiteouts, 'board overrides excluded path '+dest)
        placement[dest] = 'board-override' if dest in retail else 'board-added'
        merged[dest] = entry
        content.pop(dest, None)
        if keep_text(dest) and entry.kind == '-':
            require(path in data, 'unreadable board declaration '+dest)
            content[dest] = data[path]
    files.clear()
    files.update(merged)
    data.clear()
    data.update(content)
    sources.clear()
    sources.update((p, p) for p, entry in files.items() if entry.kind == '-' and placement[p] == 'retail-lower')
    return placement


def project_layer(retail, texts, needed, image):
    """Select the guest view. Legacy read-only experiments bind individual media files."""
    files, sources, data, facts = image
    if 'overlay' in facts:
        return project_overlay(retail, texts, image)
    settings = facts.get('layer', {})
    bindings = settings.get('media', [])
    if not bindings:
        return
    paths = media.projection(texts, lambda p: resolve(files, p) is not None, probe=media.TOOL in bindings)
    require(tuple(bindings) == paths, 'incomplete media mounts')
    policy = ET.fromstring(data['etc/dbus-1/session.conf'])
    owners = {node.get('own') for node in policy.iter('allow')}
    for name, (_, activation) in media.SERVICES.items():
        require(name in owners and data.get(media.BUS+activation) == texts[media.BUS+activation],
                'missing media activation or ownership '+name)
    for name in (media.DEFAULTS, media.CACHE):
        require(data.get(name) == texts[name], 'changed association table '+name)

    # The original table is independently locked. Compare identities, even
    # when an unrelated entry has already been restored in the base pack.
    rows = associations(texts[media.DEFAULTS])
    approved = {(key, target) for key, targets in rows.items() for target in targets
                if target in media.ACTIONS}
    require(Counter(t for _, t in approved) == {k: spec[2] for k, spec in media.ACTIONS.items()},
            'unexpected retail media keys')

    def misses():
        return {(key, target) for key, targets in rows.items() for target in targets
                if not resolve(files, media.APPS+target)}

    def totals(missing):
        return len({t for _, t in missing}), sum(bool(v) and all((k, t) in missing for t in v)
                                                 for k, v in rows.items())

    before = misses()
    for path in paths:
        require(path not in files and path in retail and retail[path].kind == '-', 'missing or masked '+path)
        files[path] = retail[path]
        sources[path] = path
        if path in texts:
            data[path] = texts[path]
    require(media.ALIAS not in files and media.ALIAS in retail and
            retail[media.ALIAS].link == '../file/magic.mgc', 'missing libmagic lookup path')
    files[media.ALIAS] = retail[media.ALIAS]
    require(resolve(files, media.ALIAS) == media.MAGIC, 'wrong libmagic target')
    for path in paths:
        for name in needed.get(path, ()):
            require(lookup(files, name), 'missing media library '+name)
    after = misses()
    require(before - after == approved and not after - before, 'unexpected default association delta')
    facts['media_projection'] = dict(before=totals(before), after=totals(after), mounts=len(paths))


def inventory(out, retail, texts, needed, unique, images):
    all_paths = set(retail)
    versions, members = packages(texts, retail)
    owners = defaultdict(list)
    for package, paths in members.items():
        for path in paths:
            owners[path].append(package)
    results = dict(retail_entries=len(retail), retail_inodes=unique,
                   retail_kinds=Counter(row.kind for row in retail.values()),
                   regular_bytes=sum(r.size for r in retail.values() if r.kind == '-'),
                   inode_bytes=sum({r.inode: r.size for r in retail.values() if r.kind == '-'}.values()),
                   installed=len(versions), profiles={})
    originals, destinations, placements = {}, defaultdict(list), {}
    packed, groups, pkg_rows = [], [], []
    for label, (files, sources, _, facts) in images.items():
        placements[label] = project_layer(retail, texts, needed, images[label])
        all_paths.update(files)
        selected = set()
        for path, origin in sources.items():
            require(origin in retail and retail[origin].kind == '-' and
                    files[path].digest == retail[origin].digest, 'original mismatch: '+path)
            destinations[label, origin].append(path)
            selected.add(origin)
        originals[label] = selected
        for path, item in sorted(files.items()):
            packed.append([label, path, item.kind, oct(item.mode), item.size, item.link, sources.get(path, ''),
                           compare(retail.get(path), item)])
        stats = Counter(compare(retail.get(p), files.get(p)) for p in retail.keys() | files.keys())
        regular = Counter(compare(row, files.get(p)) for p, row in retail.items() if row.kind == '-')
        absent = {p for p in selected if p not in files}
        results['profiles'][label] = facts | dict(paths=stats, regular=regular, selected=len(selected),
            selected_off_path=len(absent), selected_elf=len(selected & needed.keys()),
            guest_kinds=Counter(x.kind for x in files.values()))
    results['common_sources'] = len(set.intersection(*originals.values()))
    results['union_sources'] = len(set.union(*originals.values()))

    for label, (files, _, _, facts) in images.items():
        if 'layer' not in facts:
            continue
        bound = set(facts['layer'].get('media', ()))

        def disposition(path):
            if 'overlay' in facts:
                return placements[label][path]
            if path in bound:
                return 'read-only-bind'
            if path in originals[label]:
                return 'existing-input'
            if path in files:
                return 'desktop-existing'
            return 'private-only'

        rows = [(path, storage_group(path), disposition(path), compare(retail.get(path), files.get(path)),
                 join(sorted(destinations.get((label, path), [])))) for path in sorted(placements[label] or retail)]
        table(out, 'coverage-'+label, ['path', 'group', 'placement', 'desktop', 'targets'], rows)
        results['profiles'][label]['placement'] = Counter(row[2] for row in rows)

    def status(path):
        return [compare(retail.get(path), files.get(path)) for files, *_ in images.values()]

    def rows():
        for path in sorted(all_paths):
            f = retail.get(path)
            details = [f.kind, oct(f.mode), f.uid, f.gid, f.size, f.digest, f.link,
                       f.inode, 'yes' if path in needed else ''] if f else ['']*9
            yield [path, *details, join(sorted(owners.get(path, []))), *status(path),
                   *(join(sorted(destinations.get((label, path), []))) for label in images)]

    table(out, 'files', ['path', 'kind', 'mode', 'uid', 'gid', 'bytes', 'sha256', 'link', 'inode', 'elf', 'packages',
                         *images, *(label+'_dest' for label in images)], rows())
    table(out, 'packed', ['profile', 'path', 'kind', 'mode', 'bytes', 'link', 'source', 'status'], packed)
    for name in sorted(versions.keys() | members.keys()):
        paths = members[name]
        regular = {p for p in paths if retail[p].kind == '-'}
        pkg_rows.append([name, versions.get(name, ''), len(paths), len(regular),
                         *(len(regular & selected) for selected in originals.values())])
    table(out, 'packages', ['package', 'installed_version', 'members', 'regular', *images], pkg_rows)
    for i, label in enumerate(images, 4):
        results['profiles'][label]['packages'] = Counter(
            'empty' if not row[3] else 'all' if row[i] == row[3] else 'partial' if row[i] else 'none'
            for row in pkg_rows if row[1])
    by_dir = defaultdict(set)
    for path, entry in retail.items():
        if entry.kind == '-':
            by_dir[posixpath.dirname(path)].add(path)
    for name, paths in sorted(by_dir.items()):
        groups.append([name, len(paths), len(paths & needed.keys()), sum(retail[p].size for p in paths),
                       *(len(paths & selected) for selected in originals.values())])
    table(out, 'directories', ['directory', 'regular', 'elf', 'bytes', *images], groups)
    results.update(index_components(out, retail, texts, images, status))
    results['dependencies'] = dependencies(out, retail, needed, images, originals)
    results['action_routes'] = default_routes(out, retail, texts, needed, images)
    return results


def overlay_coverage(retail, facts):
    """Summarize effective subtractive PR1.3 coverage for an OverlayFS image."""
    overlay = facts.get('overlay')
    if not overlay:
        return None
    in_games = removed_games(retail, overlay.get('excluded_games', []))
    masked = (retail.keys() & exclusions.whiteout_paths()) - in_games
    return {
        'retail_paths': len(retail),
        'excluded_game_paths': len(in_games),
        'whiteout_paths': len(masked),
        'effective_paths': len(retail) - len(in_games) - len(masked),
        'exclusions': exclusions.summary(),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--rootfs', type=Path, required=True)
    ap.add_argument('--image', action='append', metavar='LABEL=DIR', required=True)
    ap.add_argument('--capture', action='append', metavar='LABEL=DIR', default=[],
                    help='recheck a paired capture against its verified desktop and one-use request')
    ap.add_argument('--require-handoffs', action='store_true',
                    help='require both projected startup signals and both session services outside the baseline')
    ap.add_argument('--require-media', action='store_true',
                    help='require all three static media routes outside the baseline')
    ap.add_argument('--require-local-actions', action='store_true',
                    help='require both static phone-number and message routes outside the baseline')
    ap.add_argument('--baseline', metavar='LABEL', help='reject new default association gaps against this image')
    ap.add_argument('--same-startup', action='store_true',
                    help='require the same startup files and profile as --baseline')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--measure-groups', action='store_true', help='measure zlib per unique regular inode')
    args = ap.parse_args(argv)
    locations = {}
    for pair in args.image:
        label, sep, path = pair.partition('=')
        require(sep and path and re.fullmatch('[a-z][a-z0-9-]*', label) and label not in locations
                and label != 'retail', 'expected a distinct profile label followed by =DIR')
        locations[label] = Path(path)
    captures = {}
    for pair in args.capture:
        label, sep, path = pair.partition('=')
        require(sep and path and label in locations and label not in captures, 'expected one capture per known label')
        captures[label] = Path(path)
    if args.baseline is not None:
        require(args.baseline in locations and len(locations) >= 2, 'baseline needs a named reference and a candidate')
    if args.same_startup and args.baseline is None:
        ap.error('--same-startup requires --baseline')
    args.out.mkdir(mode=0o700)
    images = {label: desktop(path, args.rootfs) for label, path in locations.items()}
    sizes = {} if args.measure_groups else None
    retail, texts, needed, unique = scan(args.rootfs, sizes)
    results = inventory(args.out, retail, texts, needed, unique, images)
    results['handoffs'] = handoffs(args.out, retail, texts, images, locations, captures, args.rootfs)
    if args.baseline is not None:
        results['baseline'] = args.baseline
        results['defaults_delta'] = compare_defaults(args.out, texts, images, args.baseline)
        results['startup_delta'] = compare_startup(args.out, images, args.baseline)
        routes = results['action_routes']
        projected = {target for target, row in routes[args.baseline].items() if row['state'] == 'projected'}
        results['action_regressions'] = {
            label: sorted(target for target in projected if profile.get(target, {}).get('state') != 'projected')
            for label, profile in routes.items() if label != args.baseline}
    if sizes is not None:
        require(sum(r['bytes'] for r in sizes.values()) == results['inode_bytes'], 'incorrect storage groups')
        results['storage_groups'] = sizes
    results['retail_sha256'] = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
    overlay_cov = {label: overlay_coverage(retail, facts) | dict(
                       placement=results['profiles'][label]['placement'], first_job_gaps=facts['first_job_gaps'],
                       scope='static-upstart-declarations', native_event_markers=facts.get('native_event_markers', []))
                   for label, (_, _, _, facts) in images.items() if 'overlay' in facts}
    if overlay_cov:
        results['overlay_coverage'] = overlay_cov
    (args.out/'summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True)+'\n')
    for label, rows in results['handoffs'].items():
        if images[label][3].get('pr13_media') or (args.require_media and label != args.baseline):
            routes = results['action_routes'][label]
            require(all(routes.get(name, {}).get('state') == 'projected' for name in media.ACTIONS),
                    'incomplete media routes for '+label+', see action-routes.tsv')
        if images[label][3].get('pr13_local_actions') or (args.require_local_actions and label != args.baseline):
            routes = results['action_routes'][label]
            require(all(routes.get(name, {}).get('state') == 'projected' for name in local.ACTIONS),
                    'incomplete local action routes for '+label+', see action-routes.tsv')
        if label in captures:
            require(all(row['capture'] == 'verified' for row in rows.values()),
                    'capture not verified for '+label+', see handoffs.tsv')
        if args.require_handoffs and label != args.baseline:
            require(all(row['state'] == 'projected' for row in rows.values()),
                    'incomplete handoffs for '+label+', see handoffs.tsv')
    require(not results.get('defaults_delta', {}).get('new'), 'new default association gaps, see defaults-delta.tsv')
    require(not any(results.get('action_regressions', {}).values()),
            'default action regression, see action-routes.tsv')
    require(not args.same_startup or not results['startup_delta'],
            'different startup configuration or files, see startup-delta.tsv')
    print('Compared', results['retail_entries'], 'retail paths with', ', '.join(images))


if __name__ == '__main__':
    main()
