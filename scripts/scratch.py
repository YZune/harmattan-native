#!/usr/bin/env python3
"""Run a foreground host command with disposable storage. No device operations."""
import argparse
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

REGISTRY = Path(__file__).resolve().parents[1]/'.harmattan-tmp'
CURRENT = ContextVar('scratch_lease', default=None)
MAKE = 'make-4.4.1'
SHADERS = 'glslang-11.0.0'
# The rest of each staged compiler tree is reproducible. Preserve diagnostics
# even if compilation stops partway through, including during crash recovery.
SAVE = {
    'debug': (),
    'tools': tuple((name, name) for name in (
        'llvm', MAKE+'/make', MAKE+'/COPYING', MAKE+'/config.log', SHADERS+'/LICENSE.txt',
        'glslang-build/StandAlone/glslangValidator', 'glslang-build/.ninja_log',
        'glslang-build/CMakeFiles/CMakeConfigureLog.yaml')),
    'kernel': (('build/build.log', 'build/build.log'), ('build/obj/.config', 'build/kernel.config'),
               ('build/bundle', 'build/bundle')),
    'desktop': (('mesa/cross.ini', 'mesa/cross.ini'), ('mesa/build/meson-logs', 'mesa/meson-logs'),
                ('mesa/build/.ninja_log', 'mesa/ninja.log'), ('mesa/compiler-rt', 'mesa/compiler-rt'),
                ('mesa/install', 'mesa/install'), ('retail/retail-rootfs.ext4', 'retail/retail-rootfs.ext4'),
                ('headers/usr', 'headers/usr')),
}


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
        work = Path(data['parent'])/('.harmattan-work-'+record.name)
        yield work, record, data['kind'], data.get('identity'), active, group


def running(group):
    if group > 0:
        try:
            os.killpg(group, 0)
            return True
        except ProcessLookupError:
            pass
    return False


def check_mounts(work):
    # Do not descend into a developer's mounted test disk. Linux bind mounts
    # can share their parent's device number, so check mountinfo as well.
    if sys.platform == 'linux':
        for line in Path('/proc/self/mountinfo').read_text(errors='surrogateescape').splitlines():
            target = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), line.split()[4])
            if Path(target).is_relative_to(work):
                raise ValueError('unmount the test volume before cleaning scratch storage')

    def stop(error):
        raise error
    for root, _, _ in os.walk(work, onerror=stop):
        if os.path.ismount(root):
            raise ValueError('unmount the test volume before cleaning scratch storage')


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
    check_mounts(work)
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
    check(clean=True)
    parent = (parent or REGISTRY.parent).resolve(strict=True)
    name = secrets.token_hex(16)
    record, work = REGISTRY/name, parent/('.harmattan-work-'+name)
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
        with subprocess.Popen(command, start_new_session=True, pass_fds=(lease,), **kwargs) as child:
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('run', help='run a foreground command with private temporary storage')
    run.add_argument('--parent', type=Path, help='existing parent on the intended volume')
    run.add_argument('command', nargs=argparse.REMAINDER)
    commands.add_parser('check', help='report abandoned temporary directories without writing')
    commands.add_parser('clean', help='recover abandoned scratch directories only')
    args = parser.parse_args(argv)
    if args.action != 'run':
        check(clean=args.action == 'clean')
        print('No abandoned scratch directories')
        return
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('run needs a foreground command')
    with session(args.parent) as work:
        return execute(command, env=os.environ | environment(work))


if __name__ == '__main__':
    os.umask(0o077)
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else 'Cannot run command or release scratch storage.')
