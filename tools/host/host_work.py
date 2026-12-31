"""Private host work leases and retention rules for builds, diagnostics and evidence."""
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import threading

REGISTRY = Path(__file__).resolve().parents[2]/'.harmattan-tmp'
RESERVATIONS = ContextVar('space_leases', default=())
CURRENT = ContextVar('scratch_lease', default=None)
PREFIX = '.harmattan-work-'
# Keep evidence from incomplete transfers too. A boot image on its own can
# be an offline reproduction, and is disposable only inside a leased tree.
EVIDENCE = frozenset(('request.json', 'return.json', 'departure.json', 'receipt.json',
                      'frames.json', 'timeline.jsonl', 'report.txt', 'trace.bin', 'performance.txt',
                      'image-set.json'))
PROTECTED = frozenset(('profile.json', 'boot.gpt', 'boot_a.img', 'system_b.img', 'digests.json',
                       'one-use.key', 'companion.key', 'desktop.json', '.harmattan-keep'))
MAKE = 'make-4.4.1'
SHADERS = 'glslang-11.0.0'
# The rest of each staged compiler tree is reproducible. Preserve diagnostics
# even if compilation stops partway through, including during crash recovery.
SAVE = {
    'debug': (),
    'batch': (),
    'image': (),
    'assembly': (),
    'comparison': (('image', 'unmatched'),),
    'tools': tuple((name, name) for name in (
        'llvm', MAKE+'/make', MAKE+'/COPYING', MAKE+'/config.log', SHADERS+'/LICENSE.txt',
        'glslang-build/StandAlone/glslangValidator', 'glslang-build/.ninja_log',
        'glslang-build/CMakeFiles/CMakeConfigureLog.yaml')),
    'kernel': (('build/build.log', 'build/build.log'), ('build/obj/.config', 'build/kernel.config'),
               ('build/bundle', 'build/bundle'), ('build/camera', 'build/camera'),
               ('build/bluetooth', 'build/bluetooth'), ('build/rmnet.ko', 'build/rmnet.ko'),
               ('build/overlay.ko', 'build/overlay.ko')),
    'desktop': (('mesa/cross.ini', 'mesa/cross.ini'), ('mesa/build/meson-logs', 'mesa/meson-logs'),
                ('mesa/build/.ninja_log', 'mesa/ninja.log'), ('mesa/compiler-rt', 'mesa/compiler-rt'),
                ('mesa/install', 'mesa/install'), ('retail/retail-rootfs.ext4', 'retail/retail-rootfs.ext4'),
                ('headers/usr', 'headers/usr')),
}
# Direct builders have the same retained products one directory higher.
for key, source, prefix in (('manual-kernel', 'kernel', 'build/'), ('manual-mesa', 'desktop', 'mesa/')):
    SAVE[key] = tuple((src, dst.removeprefix(prefix)) for src, dst in SAVE[source] if src.startswith(prefix))


def temporary(path):
    # Check both spellings, including links through an existing ancestor
    # of a capture directory that has not yet been created.
    return any(part.casefold().startswith(PREFIX) or part.casefold() in ('.harmattan-tmp', '.harmattan-cache')
               for candidate in (Path(path).absolute(), Path(path).resolve()) for part in candidate.parts)


def durable(*paths):
    """Reject disposable locations before taking a ticket or talking to the phone."""
    for path in paths:
        if path is not None and temporary(path):
            raise ValueError('keep device builds, evidence and recovery files outside scratch and cache storage')


def private(path, *, directory):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('unexpected scratch owner, mode or link')
    return info


def save(work, kind):
    """Publish only known products on the same volume. Never replace a saved result."""
    for source, dest in SAVE[kind]:
        src, dst = work/source, work.parent/dest
        if src.resolve() != src or dst.resolve() != dst:
            raise ValueError('unexpected link in staged build')
        if src.exists():
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if dst.exists():
                raise ValueError('refusing to replace a retained build result')
            src.rename(dst)


@contextmanager
def registry(*, release=False):
    # Serialize registration and recovery across processes, never the commands.
    fd = os.open(REGISTRY.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if REGISTRY.exists() or REGISTRY.is_symlink():
            private(REGISTRY, directory=True)
        yield
        if release and REGISTRY.is_dir() and not any(REGISTRY.iterdir()):
            REGISTRY.rmdir()
    finally:
        os.close(fd)


def registrations():
    if not REGISTRY.exists():
        return
    for record in REGISTRY.iterdir():
        if not re.fullmatch(r'[0-9a-f]{32}', record.name):
            raise ValueError('unexpected scratch registration, inspect it manually')
        meta = private(record, directory=False)
        fd = os.open(record, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as handle:
            if not os.path.samestat(meta, os.fstat(fd)) or meta.st_size > 32768:
                raise ValueError('scratch registration changed')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                active = False
            except BlockingIOError:
                active = True
            group = int(handle.read(12))
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get('kind'), str) or data['kind'] not in SAVE or \
                not isinstance(data.get('parent'), str) or not Path(data['parent']).is_absolute():
            raise ValueError('invalid scratch registration')
        work = Path(data['parent'])/(PREFIX+record.name)
        yield work, record, data['kind'], data.get('identity'), active, group


def running(group):
    if group > 0:
        try:
            os.killpg(group, 0)
            return True
        except ProcessLookupError:
            pass
    return False


def check_disposable(work, kind):
    # Do not descend into a developer's mounted test disk. Linux bind mounts
    # can share their parent's device number, so check mountinfo as well.
    if sys.platform == 'linux':
        for line in Path('/proc/self/mountinfo').read_text(errors='surrogateescape').splitlines():
            target = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), line.split()[4])
            if Path(target).is_relative_to(work):
                raise ValueError('unmount the test volume before cleaning scratch storage')

    def stop(error):
        raise error
    for root, _, files in os.walk(work, onerror=stop):
        if os.path.ismount(root):
            raise ValueError('unmount the test volume before cleaning scratch storage')
        for filename in files:
            name = filename.casefold()
            # The Power rehearsal generates a new USB envelope here. A real
            # partition backup can never target this private staging path.
            if kind in ('image', 'comparison', 'assembly') and Path(root) == work/'image' and filename == 'system_b.img':
                continue
            if name in EVIDENCE or name in PROTECTED or name.endswith('-requested'):
                raise ValueError(f'protected material in {work.name}, move the complete run to durable '
                                 'storage and verify it before retrying cleanup')


def finish(work, record, kind, identity):
    info = private(work, directory=True)
    if [info.st_dev, info.st_ino] != identity or work.resolve() != work:
        raise ValueError('scratch directory changed, inspect it manually')
    for other, _, _, _, _, group in registrations():
        if other == work:
            if running(group):
                raise ValueError('scratch command still has running processes')
        elif other.is_relative_to(work):
            raise ValueError('nested scratch directory still in use or awaiting cleanup')
    check_disposable(work, kind)
    save(work, kind)
    shutil.rmtree(work)
    record.unlink()


def check(*, clean=False):
    """Read-only by default. Only recover abandoned, privately registered directories."""
    with registry(release=clean):
        entries = sorted(registrations(), key=lambda item: len(item[0].parts), reverse=True)
        for work, record, kind, identity, active, group in entries:
            if active or running(group):
                continue
            if not clean:
                raise ValueError('abandoned temporary files, run python3.12 -B scripts/scratch.py clean')
            finish(work, record, kind, identity)
            print('Recovered abandoned scratch directory', record.name)


def require_active(path):
    """A matching name or environment variable alone is not a lease."""
    resolved = path.resolve()
    with registry():
        entries = sorted(registrations(), key=lambda item: len(item[0].parts), reverse=True)
        for work, _, kind, identity, active, _ in entries:
            if active and kind in ('debug', 'batch') and resolved.is_relative_to(work):
                info = private(work, directory=True)
                if work == work.resolve() and [info.st_dev, info.st_ino] == identity:
                    return work
    raise ValueError('write the temporary image inside an active scripts/scratch.py run directory')


@contextmanager
def signals(handler):
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[sig] = signal.signal(sig, handler)
    try:
        yield
    finally:
        for sig, old in previous.items():
            signal.signal(sig, old)


def interrupt(number, frame):
    raise SystemExit(128 + number)


@contextmanager
def session(parent=None, kind='debug'):
    """Keep the lease outside the disposable directory and on disk until cleanup succeeds."""
    if kind not in SAVE:
        raise ValueError('unknown scratch storage policy')
    check(clean=True)
    parent = (parent or REGISTRY.parent).resolve(strict=True)
    name = secrets.token_hex(16)
    record, work = REGISTRY/name, parent/(PREFIX+name)
    with registry():
        REGISTRY.mkdir(mode=0o700, exist_ok=True)
        lease = open(record, 'xb', buffering=0, opener=lambda p, flags: os.open(p, flags, 0o600))
        created = False
        try:
            fcntl.flock(lease, fcntl.LOCK_EX)
            work.mkdir(mode=0o700)
            created = True
            info = private(work, directory=True)
            identity = [info.st_dev, info.st_ino]
            payload = json.dumps(dict(kind=kind, parent=str(parent), identity=identity)).encode()
            contents = b'000000000000'+payload
            if lease.write(contents) != len(contents):
                raise OSError('incomplete scratch registration')
            os.fsync(lease.fileno())
        except BaseException:
            lease.close()
            if created:
                work.rmdir()
            record.unlink()
            raise
    with lease:
        token = CURRENT.set(lease.fileno())
        try:
            with signals(interrupt):
                yield work
        finally:
            CURRENT.reset(token)
            with registry(release=True):
                finish(work, record, kind, identity)


def execute(command, **kwargs):
    """Forward terminal signals and wait for the foreground process before cleanup."""
    lease = CURRENT.get()
    if lease is None:
        if RESERVATIONS.get():
            return subprocess.call(command, pass_fds=RESERVATIONS.get(), **kwargs)
        return subprocess.call(command, **kwargs)
    received = []
    child = None

    def forward(number, frame):
        received.append(number)
        if child is not None:
            try:
                os.killpg(child.pid, number)
            except ProcessLookupError:
                pass

    with signals(forward):
        with subprocess.Popen(command, start_new_session=True, pass_fds=(lease, *RESERVATIONS.get()), **kwargs) as child:
            # Leave the last process group in the lease. A killed supervisor
            # must not make a still-running child or compiler eligible for removal.
            os.pwrite(lease, f'{child.pid:012d}'.encode(), 0)
            if received:
                forward(received[0], None)
            status = child.wait()
            if received:
                return 128 + received[0]
            return 128 - status if status < 0 else status


def environment(work):
    return dict.fromkeys(('TMPDIR', 'TMP', 'TEMP', 'HARMATTAN_SCRATCH'), str(work))


@contextmanager
def compiler_tree(out, kind, *, keep):
    """Keep the public output layout stable for direct and supervised builds."""
    if keep:
        yield out
        return
    out.mkdir(mode=0o700, parents=True)
    with session(out, 'manual-'+kind) as work:
        yield work/('build' if kind == 'kernel' else 'mesa')


def checked(command, **kwargs):
    status = execute(command, **kwargs)
    if status:
        raise subprocess.CalledProcessError(status, command)
