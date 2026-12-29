#!/usr/bin/env python3
"""Supply a host UTC sample in a one-use copy of a verified RAM boot header."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import time

from image import CMDLINE, MAGIC, PAGE, require
from shared import host_resources, host_work
import image_store
import linux739


def stamp(data, utc):
    require(type(utc) is int and 1325376000 <= utc <= 2147480000, 'time outside PR1.3 time_t')
    require(len(data) >= PAGE and data[:8] == MAGIC and data[64:576] == CMDLINE.ljust(512, b'\0'),
            'incorrect or previously stamped header')
    line = CMDLINE + b' HARMATTAN_UTC=' + str(utc).encode('ascii')
    require(len(line) < 512, 'command line overflow')
    return data[:64] + line.ljust(512, b'\0') + data[576:]


def verify_copy(source, out, header, stamped, code):
    """Authenticate the base and compare every byte before issuing a USB receipt."""
    original = hashlib.sha256(header)
    final = hashlib.sha256(stamped)
    with out.open('rb') as copy:
        require(copy.read(PAGE) == stamped, 'stamped image changed')
        for block in iter(lambda: source.read(1 << 20), b''):
            require(copy.read(len(block)) == block, 'stamped image changed')
            original.update(block)
            final.update(block)
        require(not copy.read(1), 'stamped image changed')
    if original.hexdigest() != code:
        out.unlink()
        raise ValueError('image changed')
    return final.hexdigest()


def prepare(build, meta, out):
    require(meta.get('mode') != 'standalone', 'standalone clock uses the local UI')
    require(meta.get('system_ui'), 'clock sample requires a System UI build')
    path = build/'boot.img'
    with path.open('rb') as source:
        header = source.read(PAGE)
        utc = int(time.time())
        stamped = stamp(header, utc)
        if image_store.clone_private(path, out):
            with out.open('r+b') as copy:
                copy.seek(64)
                copy.write(stamped[64:576])
        else:
            with out.open('xb') as copy:
                copy.write(stamped)
                shutil.copyfileobj(source, copy, 1 << 20)
            source.seek(PAGE)
        return utc, verify_copy(source, out, header, stamped, meta['sha256'])


def main():
    from verify import check_build
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('build', type=Path)
    ap.add_argument('--out', type=Path, required=True, help='new .img inside an active scratch.py run')
    args = ap.parse_args()
    os.umask(0o077)
    meta = check_build(args.build)
    release = linux739.release_of(meta)
    require(release == linux739.RELEASE,
            f'retired {release} clock image entry; use a verified 7.3.9 build')
    host_work.require_active(args.out)
    with host_resources.reserve_space(args.out, 0.125):
        utc, digest = prepare(args.build, meta, args.out)
    print('UTC sample', utc, 'SHA-256', digest)


if __name__ == '__main__':
    main()
