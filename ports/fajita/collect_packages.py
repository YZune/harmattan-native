#!/usr/bin/env python3
"""List the package lock or copy matching local APKs into a fresh build cache."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from image import require, sha, valid_name


def sources(packages):
    for name, entry in sorted(packages.items()):
        origin = entry['source']
        require(valid_name(name) and valid_name(origin) and
                origin.startswith(('alpine/', 'postmarketOS/')) and
                name.endswith('.apk') and origin.endswith('.apk'), 'invalid package path')
        yield name, Path(origin), entry['sha256']


def selection(lock, hardware):
    if hardware:
        return lock['hardware']['packages']
    # The old 6.16.7 kernel.apk pin stays in the input lock for read-only
    # history. Normal 7.3.9 builds use kernel.tar from the linux-739 bundle.
    return {name: entry for name, entry in lock['packages'].items() if name != 'kernel.apk'}


def locate(source, origin, name):
    options = (source/origin, source/origin.name, source/name)
    return next((f for f in options if f.is_file()), None)


def collect(packages, source, folder):
    require(source.is_dir(), 'package source is not a directory')
    require(not folder.exists() and not folder.is_symlink(), 'output must be a fresh directory')
    rows = list(sources(packages))
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        prepared = Path(tmp)/'cache'
        prepared.mkdir(mode=0o700)
        for name, origin, digest in rows:
            found = locate(source, origin, name)
            require(found, 'missing '+str(origin))
            require(0 < found.stat().st_size < 64*1024**2, 'unexpected size '+str(origin))
            data = found.read_bytes()
            require(sha(data) == digest, 'wrong SHA-256 '+str(origin))
            target = prepared/name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as dst:
                dst.write(data)
        require(not folder.exists() and not folder.is_symlink(), 'output appeared during copy')
        prepared.rename(folder)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='mirror root, flat download folder or build cache')
    parser.add_argument('--out', type=Path, help='new private directory for --packages')
    parser.add_argument('--hardware', action='store_true', help='use the separate 6T hardware package lock')
    args = parser.parse_args()
    os.umask(0o077)
    lock = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
    packages = selection(lock, args.hardware)
    if not args.source and not args.out:
        for _, origin, digest in sources(packages):
            print(digest, origin.as_posix(), sep='  ')
    elif args.source and args.out:
        print('Verified local packages', collect(packages, args.source, args.out))
    else:
        parser.error('supply both --source and --out, or neither to list inputs')


if __name__ == '__main__':
    main()
