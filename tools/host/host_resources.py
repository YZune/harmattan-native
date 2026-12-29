"""Conservative defaults for the build host. Never query the handset."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

from tools.host import artifacts, host_work

GIB = artifacts.GIB
PARENT = 'HARMATTAN_SPACE_LEASE'
# Peaks for the selected LLVM files plus locally staged archives,
# excluding the separate digest cache. These are estimates, not allocations.
TOOLS = 4 if sys.platform == 'darwin' else 5
KERNEL = 4
DESKTOP = 6
REPEAT = 1
RESERVE = 1


def cache_mib(*, comparison=False):
    """Keep the batch estimate and the compiler's hard limit in sync."""
    raw = os.environ.get('HARMATTAN_CACHE_MIB', '1024')
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 8:
        raise ValueError('HARMATTAN_CACHE_MIB must be a nonnegative MiB count')
    # A cold comparison needs the original XZ recipe but can never reuse
    # anything it publishes. Do not reserve a second cache volume for it.
    return 0 if comparison else int(raw)


@dataclass(frozen=True)
class Host:
    cpus: int
    available: int

    def jobs(self, cap=8):
        # Budget two GiB for the rest of the host and two per compiler.
        return max(1, min(self.cpus, cap, (self.available - 2*GIB) // (2*GIB)))


def read(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return ''


def linux_host(cpus, meminfo, root, groups):
    match = re.search(r'^MemAvailable:\s+(\d+) kB', meminfo, re.M)
    available = int(match[1])*1024 if match else 0
    # The visible cgroup mount may start at the container's own root.
    unified = next((s[4:] for s in groups.splitlines() if s.startswith('0::/')), '')
    levels = [root]
    if '..' not in Path(unified).parts:
        for name in Path(unified.lstrip('/')).parts:
            levels.append(levels[-1]/name)
    for directory in levels:
        limit = read(directory/'memory.max')
        used = read(directory/'memory.current')
        if limit.isdecimal() and used.isdecimal():
            available = min(available, max(0, int(limit) - int(used)))
        quota = read(directory/'cpu.max').split()
        if len(quota) == 2 and all(v.isdecimal() for v in quota) and int(quota[1]):
            cpus = min(cpus, max(1, int(quota[0]) // int(quota[1])))
    return Host(cpus, available)


def detect():
    cpus = os.cpu_count() or 1
    if sys.platform == 'linux':
        try:
            cpus = min(cpus, len(os.sched_getaffinity(0)))
        except (AttributeError, OSError):
            pass
        return linux_host(cpus, read(Path('/proc/meminfo')), Path('/sys/fs/cgroup'),
                          read(Path('/proc/self/cgroup')))
    if sys.platform == 'darwin':
        try:
            stats = subprocess.check_output(['/usr/bin/vm_stat'], text=True, timeout=3,
                                            stderr=subprocess.DEVNULL)
            page = re.search(r'page size of (\d+) bytes', stats)
            if page:
                pages = re.findall(r'^Pages (?:free|inactive):\s+(\d+)', stats, re.M)
                return Host(cpus, int(page[1])*sum(map(int, pages)))
        except (OSError, subprocess.SubprocessError):
            pass
    return Host(cpus, 0)


def volume(path):
    path = path.resolve()
    while not path.exists():
        if path == path.parent:
            raise ValueError('cannot determine output volume')
        path = path.parent
    return path


def _reservations(*, clean=False):
    """Called under the checkout lock. Unlocked records no longer reserve space."""
    folder = artifacts.state()
    result = {}
    if folder.exists():
        for path in folder.iterdir():
            if not re.fullmatch('space-[0-9a-f]{32}', path.name):
                continue
            host_work.private(path, directory=False)
            with path.open('rb') as stream:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    result[path.name] = json.load(stream)
                else:
                    if clean:
                        path.unlink()
    return result


def clean_reservations():
    """Remove expired reservations without touching retained data or active leases."""
    with host_work.registry():
        _reservations(clean=True)
        folder = artifacts.state()
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()


def _pending(records, rows, *, measure=()):
    """Charge a supervisor or its concurrent children, whichever needs more."""
    children = {}
    for key, entry in records.items():
        parent = entry['parent']
        children.setdefault(parent if parent in records else None, []).append(key)

    def group(parent):
        total = Counter()
        for key in children.get(parent, ()):
            entry = records[key]
            claim = Counter(entry['bytes'])
            # Fresh outputs under artifacts have already consumed part of the
            # estimate. Existing caches and unrelated files earn no credit.
            if entry['fresh']:
                path = Path(entry['path'])
                device = entry['device']
                if rows and path.is_relative_to(artifacts.root()):
                    prefix = path.relative_to(artifacts.root()).as_posix()+'/'
                    written = sum(v[2] for k, v in rows.items() if k.startswith(prefix))
                    credit = min(written, entry['output'])
                    claim['artifacts'] -= credit
                    claim[device] -= credit
                elif device in measure and path.is_dir():
                    # Outside artifacts only scan a fresh output if the original
                    # estimate would now reject a build on this volume.
                    written = artifacts.used(artifacts.inventory(base=path, device=int(device)))
                    claim[device] -= min(written, entry['output'])
            total += claim | group(key)
        return total

    return group(None)


def _admit(out, gib, cache, extra, *, store=None, clean=False):
    """Combine allocations per filesystem and check the retained artifact total."""
    records = _reservations(clean=clean)
    amounts = Counter()
    volumes = {}
    out = out.resolve()
    for name, path, budget in [('output', out, gib), ('cache', cache, extra)]:
        if path is None or not budget:
            continue
        path = path.resolve()
        parent = volume(path)
        device = str(parent.stat().st_dev)
        free = shutil.disk_usage(parent).free
        if device in volumes:
            name, free = 'output and cache', min(volumes[device][1], free)
        volumes[device] = name, free
        amount = math.ceil(budget*GIB)
        if amount < 0:
            raise ValueError('negative space estimate')
        amounts[device] += amount
        if path.is_relative_to(artifacts.root()) or (
                path == out and store is not None and store.resolve().is_relative_to(artifacts.root())):
            amounts['artifacts'] += amount
    token = os.environ.get(PARENT)
    if token not in records or not out.is_relative_to(records[token]['path']):
        token = None
    entry = dict(path=str(out), parent=token, bytes=amounts, fresh=not out.exists(),
                 device=str(volume(out).stat().st_dev), output=math.ceil(gib*GIB))
    rows = artifacts.inventory() if amounts['artifacts'] else {}
    records['request'] = entry
    pending = _pending(records, rows)
    tight = {dev for dev, (_, free) in volumes.items() if free < pending[dev] + RESERVE*GIB}
    if tight:
        pending = _pending(records, rows, measure=tight)
    for device, (name, free) in volumes.items():
        if free < pending[device] + RESERVE*GIB:
            raise ValueError(f'low space for {name}: {free/GIB:.2f} GiB free, allow '
                             f'{pending[device]/GIB:.2f} GiB including other builds '
                             f'plus {RESERVE} GiB reserve. Choose a larger volume or reuse verified inputs.')
    if amounts['artifacts']:
        limit, _ = artifacts.read_catalog()
        artifacts.check_limit(artifacts.used(rows), limit, pending['artifacts'])
    return entry


def check_space(out, gib, cache=None, extra=0):
    """Read-only estimate, including reservations already held by builders."""
    with host_work.registry():
        _admit(out, gib, cache, extra)


@contextmanager
def reserve_space(out, gib, cache=None, extra=0, *, store=None):
    """Atomically admit a build. Pass the yielded environment to supervised children."""
    with host_work.registry():
        entry = _admit(out, gib, cache, extra, store=store, clean=True)
        path = artifacts.state(create=True)/('space-'+secrets.token_hex(16))
        stream = open(path, 'x', opener=lambda name, flags: os.open(name, flags, 0o600))
        try:
            fcntl.flock(stream, fcntl.LOCK_EX)
            json.dump(entry, stream)
            stream.flush()
        except BaseException:
            stream.close()
            path.unlink()
            raise
    with stream:
        token = host_work.RESERVATIONS.set((*host_work.RESERVATIONS.get(), stream.fileno()))
        try:
            yield {PARENT: path.name}
        finally:
            host_work.RESERVATIONS.reset(token)
            with host_work.registry():
                path.unlink()
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()


def report(out, cache=None):
    host = detect()
    target = volume(out)
    free = shutil.disk_usage(target).free
    print(f'CPU limit: {host.cpus}, estimated available memory: {host.available/GIB:.1f} GiB, '
          f'compiler jobs: {host.jobs()}')
    print(f'Workspace free: {free/GIB:.1f} GiB. Keep {RESERVE} GiB in reserve per volume.')
    with host_work.registry():
        rows = artifacts.inventory()
        pending = _pending(_reservations(), rows)
        limit, _ = artifacts.read_catalog()
    print(f'Workspace reserved: {pending[str(target.stat().st_dev)]/GIB:.2f} GiB. '
          f'artifacts: {artifacts.used(rows)/GIB:.2f} GiB retained + '
          f'{pending["artifacts"]/GIB:.2f} GiB reserved, limit {limit} GiB.')
    if cache is not None:
        source = volume(cache)
        where = 'same volume' if source.stat().st_dev == target.stat().st_dev else 'separate volume'
        print(f'Cache free: {shutil.disk_usage(source).free/GIB:.1f} GiB ({where})')
    print('Additional space per step, in GiB (estimates, excluding original downloads):')
    print(f'  tools {TOOLS}, prepare 1, kernel {KERNEL}, desktop {DESKTOP}')
    print(f'  repeat desktop with --reuse-from {REPEAT}, extra cold cache up to 3')
