#!/usr/bin/env python3
"""Verify or restore missing files of a retained build without issuing a new ticket."""
import argparse
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from shared import host_resources, host_work
from tools.host import artifacts
from image import require

DIRECTORY = '.harmattan-images'
RECEIPT = 'image-set.json'
BASIC = {'boot.img', 'manifest.json'}
PRODUCTS = ('boot.img', 'hardware.gz', 'system_b.img')


def default_store(run):
    """Share sealed images across both retained roots on the same volume."""
    run = run.resolve()
    base = artifacts.managed(run)
    if base:
        device = host_resources.volume(run).stat().st_dev
        for folder in (artifacts.root(), base):
            if host_resources.volume(folder/DIRECTORY).stat().st_dev == device:
                return folder/DIRECTORY
    return run.parent/DIRECTORY


def digest(path, *, sealed=True):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                not info.st_mode & (0o277 if sealed else 0o077) and
                (sealed or info.st_nlink == 1), 'unsafe image object')
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate(store, files):
    require(isinstance(files, dict) and set(files) in (BASIC | {'hardware.gz'}, BASIC | {'system_b.img'},
                                                       BASIC | {'hardware.gz', 'retail.z'},
                                                       BASIC | {'system_b.img', 'retail.z'}),
            'unexpected image files')
    for code in files.values():
        require(isinstance(code, str) and re.fullmatch('[0-9a-f]{64}', code)
                and digest(store/code) == code, 'corrupt image object')
    meta = json.loads((store/files['manifest.json']).read_bytes())
    hw = meta['hardware']
    require(meta['sha256'] == files['boot.img'], 'boot image differs from manifest')
    require(('retail.z' in files) == ('pr13_layer' in meta), 'missing or unexpected retail filesystem')
    if 'retail.z' in files:
        import pr13_layer
        require(pr13_layer.check_mode(meta)['sha256'] == files['retail.z'], 'changed retail filesystem')
    if 'system_b.img' in files:
        # Only generated envelopes belong here, never a raw partition backup.
        desc = hw['rom']
        if desc['source'] == 'usb':
            require(meta.get('power_check') or (meta.get('mode') == 'panel' and hw.get('resident')),
                    'expected a resident USB rehearsal')
        else:
            require(desc['source'] == 'partition' and meta.get('mode') == 'standalone'
                    and hw.get('resident') and not meta.get('power_check'), 'expected a resident candidate')
        require(desc['sha256'] == files['system_b.img'], 'system envelope differs from manifest')
    else:
        require('rom' not in hw and hw['sha256'] == files['hardware.gz'], 'hardware differs from manifest')


def clone_private(source, dest):
    """Create an independent inode or return False for streaming fallback."""
    base = source.lstat()
    require(stat.S_ISREG(base.st_mode), 'expected regular clone source')
    try:
        if sys.platform == 'darwin':
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.clonefile(os.fsencode(source), os.fsencode(dest), 0) != 0:
                number = ctypes.get_errno()
                raise OSError(number, os.strerror(number))
        elif sys.platform == 'linux':
            with source.open('rb') as reader, dest.open('xb') as writer:
                try:
                    fcntl.ioctl(writer, getattr(fcntl, 'FICLONE', 0x40049409), reader.fileno())
                except OSError:
                    dest.unlink()
                    raise
        else:
            return False
    except OSError as exc:
        if exc.errno not in (errno.ENOTSUP, errno.ENOTTY, errno.EINVAL, errno.ENOSYS, errno.EXDEV):
            raise
        return False
    fd = os.open(dest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                and not os.path.samestat(info, base), 'expected private clone')
        os.fchmod(stream.fileno(), 0o600)
    return True


def materialize(source, dest, code):
    # The sealed store and retained names share one allocation. A writable
    # transfer or comparison still needs a separate, independently checked inode.
    os.link(source, dest, follow_symlinks=False)
    require(digest(dest) == code, 'restored image changed')


def check_store(store, run, *, temporary=False):
    if temporary:
        require(store == host_work.require_active(run)/DIRECTORY, 'use the active temporary store only')
    else:
        host_work.durable(store, run)
    info = host_work.private(store, directory=True)
    require(info.st_dev == run.stat().st_dev and not store.resolve().is_relative_to(run.resolve()),
            'use a separate private image store on the run volume')


def write_product(path, data, *, store=None, reference=None):
    """Stage freshly assembled bytes. A mismatched comparison must keep its own output."""
    if reference is not None:
        source, expected = reference[path.name]
        if hashlib.sha256(data).hexdigest() == expected and clone_private(source, path):
            # Compare the independent copy against the actual new build, even
            # though the offline verifier also checks it against the manifest.
            view = memoryview(data)
            with path.open('rb') as copy:
                for offset in range(0, len(view), 1 << 20):
                    require(copy.read(1 << 20) == view[offset:offset+(1 << 20)], 'changed comparison copy')
                require(not copy.read(1), 'long comparison copy')
            return
    elif store is not None and path.name in PRODUCTS:
        # Only a sealed payload in this run's store can be staged read-only.
        # No chmod or write may follow on this inode, including on ext4.
        code = hashlib.sha256(data).hexdigest()
        source = store/code
        try:
            actual = digest(source)
        except FileNotFoundError:
            pass
        else:
            require(actual == code, 'corrupt image object')
            os.link(source, path, follow_symlinks=False)
            return
    with open(path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        output.write(data)


def publish(staged, run, store, names, *, temporary=False):
    """Only publish a new build. Never scan, relink or delete an older run."""
    require(set(names) <= {*PRODUCTS, 'manifest.json', 'retail.z'}, 'unexpected image files')
    if not temporary:
        host_work.durable(store, run)
        store.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_store(store, run, temporary=temporary)
    files = {}
    for name in names:
        source = staged/name
        if source.lstat().st_nlink > 1:
            code = digest(source)
            require(name in PRODUCTS and
                    os.path.samestat(source.lstat(), (store/code).lstat()), 'unexpected shared image')
            files[name] = code
            continue
        code = digest(source, sealed=False)
        source.chmod(0o400)
        try:
            os.link(source, store/code, follow_symlinks=False)
        except FileExistsError:
            pass
        files[name] = code
    validate(store, files)
    if not temporary:
        receipt = staged/'pending-image-set'
        with receipt.open('x') as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(files, output, sort_keys=True, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.link(receipt, run/RECEIPT)
        receipt.unlink()
    for name in names:
        materialize(store/files[name], run/name, files[name])


def recovery_store(run, files):
    """Locate the default, pre-migration or supervised desktop store by manifest."""
    run = run.resolve()
    candidates = [default_store(run), run.parent/DIRECTORY]
    if run.name == 'desktop':
        candidates.append(run.parent.parent/DIRECTORY)
        if run.parent.name == 'image':
            candidates.append(run.parent.parent.parent/DIRECTORY)
    code = files.get('manifest.json') if isinstance(files, dict) else None
    require(isinstance(code, str) and re.fullmatch('[0-9a-f]{64}', code), 'unexpected image manifest')
    for candidate in candidates:
        if (candidate/code).exists():
            return candidate
    raise ValueError('missing stored manifest, supply the matching --store DIR')


def recover(run, store=None, *, restore=False):
    host_work.durable(run, store)
    host_work.private(run, directory=True)
    host_work.private(run/RECEIPT, directory=False)
    files = json.loads((run/RECEIPT).read_bytes())
    store = store or recovery_store(run, files)
    if restore:
        check_store(store, run)
    else:
        host_work.durable(store)
        host_work.private(store, directory=True)
    validate(store, files)
    missing = []
    for name, code in files.items():
        try:
            require(digest(run/name) == code, 'refusing to overwrite changed '+name)
        except FileNotFoundError:
            require(restore, 'missing '+name)
            missing.append(name)
    for name in sorted(missing, key=lambda item: item == 'manifest.json'):
        materialize(store/files[name], run/name, files[name])
    return len(missing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'restore'))
    parser.add_argument('run', type=Path)
    parser.add_argument('--store', type=Path, help='private image object directory')
    args = parser.parse_args()
    count = recover(args.run, args.store, restore=args.action == 'restore')
    print('Verified image files. Restored:', count)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(str(error))
