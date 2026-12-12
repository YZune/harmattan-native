#!/usr/bin/env python3
"""Restore only the pinned original PR1.3 filesystem for the phone builder."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from image import require
import original_media as media

SRC = Path(__file__).resolve().parent


def restore(firmware, library, folder):
    digest = json.loads((SRC/'inputs.json').read_text())['retail_rootfs']
    require(media.MEDIA['retail_rootfs']['sha256'] == digest, 'input locks disagree')
    require(not folder.exists() and not folder.is_symlink(), 'output must be a fresh directory')
    media.verify(firmware, media.MEDIA['firmware'])
    library = library.resolve(strict=True)
    require(library.is_file(), 'missing liblzo2')
    folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        work = Path(scratch)
        payload = work/'rootfs.payload'
        media.extract_slice(firmware, payload, media.MEDIA['firmware']['rootfs_payload'])
        retail = work/'retail-rootfs.ext4'
        media.decompress_rootfs(payload, work/'rootfs.stream', retail, library)
        # Link only the verified file and never replace an existing destination.
        os.link(retail,folder/retail.name)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware', required=True, type=Path)
    parser.add_argument('--lzo-library', required=True, type=Path, help='trusted local liblzo2')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print('Verified PR1.3 rootfs', restore(args.firmware,args.lzo_library,args.out))


if __name__ == '__main__':
    main()
