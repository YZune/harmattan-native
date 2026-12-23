#!/usr/bin/env python3
"""Supply a host UTC sample in a one-use copy of a verified RAM boot header."""
import argparse
import os
from pathlib import Path
import time

from image import CMDLINE, MAGIC, PAGE, require, sha
import host_work
import linux739


def stamp(data, utc):
    require(type(utc) is int and 1325376000 <= utc <= 2147480000, 'time outside PR1.3 time_t')
    require(len(data) >= PAGE and data[:8] == MAGIC and data[64:576] == CMDLINE.ljust(512, b'\0'),
            'incorrect or previously stamped header')
    line = CMDLINE + b' HARMATTAN_UTC=' + str(utc).encode('ascii')
    require(len(line) < 512, 'command line overflow')
    return data[:64] + line.ljust(512, b'\0') + data[576:]


def prepare(build, meta, out):
    require(meta.get('mode') != 'standalone', 'standalone clock uses the local UI')
    require(meta.get('system_ui'), 'clock sample requires a System UI build')
    data = (build/'boot.img').read_bytes()
    require(sha(data) == meta['sha256'], 'image changed')
    utc = int(time.time())
    final = stamp(data, utc)
    with out.open('xb') as f:
        f.write(final)
    # A single read proves byte-for-byte equality, including the UTC field,
    # independently of the digest recorded in the transfer receipt.
    require(out.read_bytes() == final, 'stamped image changed')
    return utc, sha(final)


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
    utc, digest = prepare(args.build, meta, args.out)
    print('UTC sample', utc, 'SHA-256', digest)


if __name__ == '__main__':
    main()
