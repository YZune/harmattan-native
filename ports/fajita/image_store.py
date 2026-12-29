#!/usr/bin/env python3
"""Verify or restore missing files of a retained replay without issuing a new ticket."""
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

from shared import host_work
from image import require

DIRECTORY = '.harmattan-images'
RECEIPT = 'image-set.json'
BASIC = {'boot.img', 'manifest.json'}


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
                                                       BASIC | {'hardware.gz', 'retail.z'}),
            'unexpected replay files')
    for code in files.values():
        require(isinstance(code, str) and re.fullmatch('[0-9a-f]{64}', code)
                and digest(store/code) == code, 'corrupt replay object')
    meta = json.loads((store/files['manifest.json']).read_bytes())
    hw = meta['hardware']
    require(meta['sha256'] == files['boot.img'], 'boot image differs from manifest')
    require(('retail.z' in files) == ('pr13_layer' in meta), 'missing or unexpected retail filesystem')
    if 'retail.z' in files:
        import pr13_layer
        require(pr13_layer.check_mode(meta)['sha256'] == files['retail.z'], 'changed retail filesystem')
    if 'system_b.img' in files:
        require(meta.get('power_check') and hw['rom']['source'] == 'usb'
                and hw['rom']['sha256'] == files['system_b.img'], 'expected a Power USB envelope')
    else:
        require('rom' not in hw and hw['sha256'] == files['hardware.gz'], 'hardware differs from manifest')


def clone_private(source, dest, *, sealed=False):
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
        os.fchmod(stream.fileno(), 0o400 if sealed else 0o600)
    return True


def materialize(source, dest, code):
    # Only sealed evidence may share an inode on a volume without reflinks.
    if not clone_private(source, dest, sealed=True):
        os.link(source, dest, follow_symlinks=False)
    require(digest(dest) == code, 'restored image changed')


def check_store(store, run):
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
    elif store is not None and path.name in ('hardware.gz', 'system_b.img'):
        # Only a sealed payload in this run's store can be staged read-only.
        # No chmod or write may follow on this inode, including on ext4.
        code = hashlib.sha256(data).hexdigest()
        source = store/code
        try:
            actual = digest(source)
        except FileNotFoundError:
            pass
        else:
            require(actual == code, 'corrupt replay object')
            os.link(source, path, follow_symlinks=False)
            return
    with open(path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        output.write(data)


def publish(staged, run, store, names):
    """Only publish a new build. Never scan, relink or delete an older run."""
    host_work.durable(store, run)
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_store(store, run)
    files = {}
    for name in names:
        source = staged/name
        if source.lstat().st_nlink > 1:
            code = digest(source)
            require(name in ('hardware.gz', 'system_b.img') and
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


def recover(run, store, *, restore=False):
    host_work.durable(run, store)
    host_work.private(run, directory=True)
    host_work.private(store, directory=True)
    host_work.private(run/RECEIPT, directory=False)
    files = json.loads((run/RECEIPT).read_bytes())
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
    parser.add_argument('--store', type=Path, help='private replay object directory')
    args = parser.parse_args()
    count = recover(args.run, args.store or args.run.parent/DIRECTORY, restore=args.action == 'restore')
    print('Verified replay files. Restored:', count)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(str(error))
