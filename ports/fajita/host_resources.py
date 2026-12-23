"""Conservative defaults for the build host. Never query the handset."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

GIB = 1 << 30
# Peaks for this port's selected LLVM files plus locally staged archives,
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


def check_space(out, gib, cache=None, extra=0):
    """Combine allocations sharing a filesystem, count the reserve just once."""
    allocations = {}
    for name, path, budget in [('output', out, gib), ('cache', cache, extra)]:
        if path is not None and budget:
            parent = volume(path)
            device = parent.stat().st_dev
            free = shutil.disk_usage(parent).free
            if device in allocations:
                _, available, previous = allocations[device]
                name, free, budget = 'output and cache', min(free, available), previous + budget
            allocations[device] = name, free, budget
    for name, free, budget in allocations.values():
        if free < (budget + RESERVE)*GIB:
            raise ValueError(f'low space for {name}: {free/GIB:.1f} GiB free, allow {budget} GiB '
                             f'plus {RESERVE} GiB reserve. Choose a larger volume or reuse verified inputs.')


def report(out, cache=None):
    host = detect()
    target = volume(out)
    free = shutil.disk_usage(target).free
    print(f'CPU limit: {host.cpus}, estimated available memory: {host.available/GIB:.1f} GiB, '
          f'compiler jobs: {host.jobs()}')
    print(f'Workspace free: {free/GIB:.1f} GiB. Keep {RESERVE} GiB in reserve per volume.')
    if cache is not None:
        source = volume(cache)
        where = 'same volume' if source.stat().st_dev == target.stat().st_dev else 'separate volume'
        print(f'Cache free: {shutil.disk_usage(source).free/GIB:.1f} GiB ({where})')
    print('Additional space per step, in GiB (estimates, excluding original downloads):')
    print(f'  tools {TOOLS}, prepare 1, kernel {KERNEL}, desktop {DESKTOP}')
    print(f'  repeat desktop with --reuse-from {REPEAT}, extra cold cache up to 3')
