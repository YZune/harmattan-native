#!/usr/bin/env python3
"""Compare a locked PR1.3 filesystem with verified 6T desktop images. Host only."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from itertools import batched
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
import resident_xz
import verify
import wcn739
from core.pr13.retail import Retail, read_originals
from tools.host.checks import require, sha
from tools.host.elf import elf_reports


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
    return (descriptor(path) or (path.startswith('etc/board-jobs/') and path.endswith('.conf')) or
            path in ('usr/share/applications/defaults.list',
            'usr/share/applications/mimeinfo.cache', 'var/lib/dpkg/status') or
            (path.startswith('var/lib/dpkg/info/') and path.endswith('.list')))


def storage_group(path):
    if path.startswith(('opt/ea-mobile-nfsshift/', 'opt/gof2/', 'opt/realgolf2011/')):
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


def desktop(folder, rootfs):
    """Count the on-disk boot archive AND the records loaded by bin/load-pack."""
    meta, _, count = verify.check_retail_build(folder, rootfs, check_shader=True)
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
        if stat.S_ISREG(mode) and keep_text(path):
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
                 chinese=meta['chinese'], seconds=info['seconds'], extension=info.get('rom', {}).get('source', 'ram'),
                 resident=bool(info.get('resident')), boot_bytes=len(boot), wire_bytes=len(wire),
                 raw_bytes=len(raw), sources=count, boot_entries=len(tree.rows),
                 extension_entries=len(files)-len(tree.rows))
    for bus in ('session', 'system'):
        path = 'etc/dbus-1/'+bus+'.conf'
        text[path] = tree.resolve(path).decode()
    if 'pr13_layer' in meta:
        facts['layer'] = meta['pr13_layer']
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


def job(data):
    # Record literal declarations. Conditions, shell variables and event
    # ordering still require inspection of the original job.
    lines = [line.strip() for line in data.splitlines() if not line.lstrip().startswith('#')]
    script = '\n'.join(lines).replace('\\\n', ' ')
    emits = re.findall(r'\binitctl\s+emit\s+(?:--no-wait\s+)?([\w-]+)', script)
    starts = re.findall(r'(?:^|[;&|]\s*)(?:initctl\s+)?start\s+(?:--no-wait\s+)?(?!on\b)([\w./-]+)', script, re.M)
    for prefix, args in re.findall(r'/load-launcher\.sh\s+\d+\s+\d+\s+(\w+)[ \t]+(.+)', script):
        if all(re.fullmatch(r'[\w][\w-]*', token) for token in args.split()):
            starts.extend(prefix+'/'+token for token in args.split())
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


def effective_jobs(out, retail, texts, images):
    """Compare the mounted directory with the locked root, independent of job generation."""
    stock = {p.removeprefix('etc/init/'): p for p in texts if descriptor(p) == 'upstart'}
    rows, counts = [], {}
    for label, (files, _, data, facts) in images.items():
        board = {p.removeprefix('etc/board-jobs/'): p for p in files
                 if p.startswith('etc/board-jobs/') and p.endswith('.conf')}
        require(bool(board) == bool(facts.get('upstart')), 'job directory and supervisor disagree')
        counts[label] = Counter()
        for name in sorted(stock.keys() | board.keys()):
            source, path = stock.get(name), board.get(name)
            original = retail[source].digest if source else ''
            current = files[path].digest if path else ''
            if path:
                require(files[path].kind == '-' and path in data, 'invalid job file '+path)
            if not path:
                state = 'unmatched' if board else 'no-upstart'
            elif not source:
                state = 'board-only'
            else:
                state = 'identical' if original == current else 'adapted'
            counts[label][state] += 1
            rows.append([label, name[:-5], state, original, current,
                         *job(texts[source] if source else ''), *job(data[path] if path else '')])
    attributes = ('start_on', 'stop_on', 'emit', 'start', 'respawn')
    table(out, 'effective-jobs', ['profile', 'job', 'comparison', 'retail_sha256', 'board_sha256',
          *('retail_'+k for k in attributes), *('board_'+k for k in attributes)], rows)
    return counts


def activation_overrides(out, texts, images):
    from core.pr13.first_use import ACTIVATION
    import upstart
    rows = []
    for label, (files, _, data, _) in images.items():
        for path, override in ((upstart.BROWSER, upstart.BROWSER_RAM), (ACTIVATION, upstart.MISSION_RAM)):
            if override not in files:
                continue
            require(path in texts and path in data and override in data and
                    values(texts[path], 'Name') == values(data[override], 'Name'),
                    'unexpected activation replacement '+path)
            rows.append([label, path, override, join(values(texts[path], 'Name')),
                         join(values(texts[path], 'Exec')), join(values(data[override], 'Exec'))])
    table(out, 'activation-overrides', ['profile', 'path', 'override', 'name', 'retail_exec', 'effective_exec'], rows)
    return Counter(row[0] for row in rows)


def activation(out, texts, images):
    rows, counts = [], {}
    for bus in ('system', 'session'):
        stock = bus_names(texts, bus)
        records = {}
        counts[bus] = {}
        for label, (_, _, data, _) in images.items():
            services = bus_names(data, bus)
            policy = ET.fromstring(data['etc/dbus-1/'+bus+'.conf'])
            own = {node.get('own') for node in policy.iter('allow') if node.get('own')}
            records[label] = services, own
            counts[bus][label] = dict(declared=len(services), shared=len(stock.keys() & services.keys()),
                                      explicit=len(stock.keys() & own),
                                      declared_with_rule=len(services.keys() & own))
        for name in sorted(set(stock).union(*(s for s, _ in records.values()))):
            fields = [bus, name, join(stock.get(name, []))]
            for services, own in records.values():
                fields.extend((join(services.get(name, [])), 'yes' if name in own else ''))
            rows.append(fields)
    table(out, 'activation', ['bus', 'name', 'retail',
          *(k for label in images for k in (label, label+'_own'))], rows)
    return counts


def compare_startup(out, images, baseline):
    """Compare the packaged startup inputs without regenerating the jobs."""
    def selected(files):
        return {p: f for p, f in files.items() if
                p.startswith('etc/board-') or p in ('etc/dbus-1/system.conf', 'etc/dbus-1/session.conf') or
                descriptor(p) in ('system-bus', 'session-bus')}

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
        for key in ('upstart', 'pr13_setup', 'radio'):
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


def dependencies(out, retail, needed, images, originals):
    def lookup(fs, soname):
        for prefix in ('lib/', 'usr/lib/'):
            path = resolve(fs, prefix+soname)
            if path:
                return path
        return ''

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


def project_layer(retail, texts, needed, image):
    """Only bind-mounted files join the predicted desktop namespace."""
    from core.pr13 import media_actions as media
    files, sources, data, facts = image
    settings = facts.get('layer', {})
    bindings = settings.get('media', [])
    if not bindings:
        return
    paths = media.projection(texts, lambda p: resolve(files, p) is not None, probe='usr/bin/lca-tool' in bindings)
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
            require(any(resolve(files, d+name) for d in ('lib/', 'usr/lib/')), 'missing media library '+name)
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
    originals, destinations = {}, defaultdict(list)
    packed, groups, pkg_rows = [], [], []
    for label, (files, sources, _, facts) in images.items():
        project_layer(retail, texts, needed, images[label])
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
            if path in bound:
                return 'read-only-bind'
            if path in originals[label]:
                return 'existing-input'
            if path in files:
                return 'desktop-existing'
            return 'private-only'

        rows = [(path, storage_group(path), disposition(path), compare(entry, files.get(path)),
                 join(sorted(destinations.get((label, path), [])))) for path, entry in sorted(retail.items())]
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
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--rootfs', type=Path, required=True)
    ap.add_argument('--image', action='append', metavar='LABEL=DIR', required=True)
    ap.add_argument('--baseline', metavar='LABEL', help='reject new default association gaps against this image')
    ap.add_argument('--same-startup', action='store_true',
                    help='require the same startup files and profile as --baseline')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--measure-groups', action='store_true', help='measure zlib per unique regular inode')
    args = ap.parse_args()
    locations = {}
    for pair in args.image:
        label, sep, path = pair.partition('=')
        require(sep and path and re.fullmatch('[a-z][a-z0-9-]*', label) and label not in locations
                and label != 'retail', 'expected a distinct profile label followed by =DIR')
        locations[label] = Path(path)
    if args.baseline is not None:
        require(args.baseline in locations and len(locations) >= 2, 'baseline needs a named reference and a candidate')
    if args.same_startup and args.baseline is None:
        ap.error('--same-startup requires --baseline')
    args.out.mkdir(mode=0o700)
    images = {label: desktop(path, args.rootfs) for label, path in locations.items()}
    sizes = {} if args.measure_groups else None
    retail, texts, needed, unique = scan(args.rootfs, sizes)
    results = inventory(args.out, retail, texts, needed, unique, images)
    if args.baseline is not None:
        results['baseline'] = args.baseline
        results['defaults_delta'] = compare_defaults(args.out, texts, images, args.baseline)
        results['startup_delta'] = compare_startup(args.out, images, args.baseline)
    if sizes is not None:
        require(sum(r['bytes'] for r in sizes.values()) == results['inode_bytes'], 'incorrect storage groups')
        results['storage_groups'] = sizes
    results['retail_sha256'] = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
    (args.out/'summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True)+'\n')
    require(not results.get('defaults_delta', {}).get('new'), 'new default association gaps, see defaults-delta.tsv')
    require(not args.same_startup or not results['startup_delta'],
            'different startup configuration or files, see startup-delta.tsv')
    print('Compared', results['retail_entries'], 'retail paths with', ', '.join(images))


if __name__ == '__main__':
    main()
