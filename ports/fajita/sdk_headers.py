#!/usr/bin/env python3
"""Recover only build headers from a verified offline Qt SDK. No installer is run."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from image import file_sha, require, valid_name
import original_media as media

SRC = Path(__file__).resolve().parent

# Keep unrelated Qt modules, kernel headers with case collisions, sysroot
# binaries and host-side tools out of the private build directory.
HARDWARE_HEADERS = ('linux/errno.h', 'asm/errno.h', 'asm-generic/errno.h', 'asm-generic/errno-base.h',
                    'asm/socket.h', 'asm/sockios.h', 'linux/param.h', 'asm/param.h',
                    'asm-generic/param.h')
INCLUDES = ('bits/', 'sys/', 'gnu/', 'c++/4.4/', 'contextprovider/', 'contextsubscriber/',
            'qt4/QtCore/', 'qt4/QtGui/', 'qt4/QtDBus/', 'dbus-1.0/dbus/', 'glib-2.0/',
            'gconf/2/gconf/', 'mce/')
ARCH_HEADERS = {
    'usr/lib/dbus-1.0/include/dbus/dbus-arch-deps.h': 'dbus-1.0/dbus/dbus-arch-deps.h',
    'usr/lib/glib-2.0/include/glibconfig.h': 'glib-2.0/glibconfig.h',
}


def copy_headers(archive, target, digests):
    inc = target/'usr/include'
    alias = 'c++/4.4.1'
    found = False
    count = 0
    with tarfile.open(archive, 'r|gz') as tar:
        for item in tar:
            path = item.name.removeprefix('./')
            if path in ARCH_HEADERS:
                path = 'usr/include/' + ARCH_HEADERS[path]
            if not path.startswith('usr/include/') or item.isdir():
                continue
            name = path[len('usr/include/'):]
            require(valid_name(name), 'invalid header name')
            if name == alias:
                require(not found and item.issym() and item.linkname == '4.4',
                        'wrong C++ alias')
                found = True
                continue
            if not (name.startswith(INCLUDES) or name in digests or name == 'linux/limits.h' or
                    name in HARDWARE_HEADERS or
                    ('/' not in name and name.endswith('.h'))):
                continue
            require(item.isreg() and item.size <= 8 * 1024**2, 'unexpected header type or size')
            dest = inc/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, dest.open('xb') as out:
                shutil.copyfileobj(src, out)
            count += 1
    require(found and (inc/'c++/4.4').is_dir(), 'C++ headers missing')
    (inc/alias).symlink_to('4.4')
    for name, digest in digests.items():
        require(file_sha(inc/name) == digest, 'wrong SDK header '+name)
    return count


def restore(installer, folder, bsdtar):
    lock = json.loads((SRC/'inputs.json').read_bytes())['context_sdk']
    require(not folder.exists() and not folder.is_symlink(), 'output must be a fresh directory')
    media.verify(installer, media.MEDIA['sdk'])
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        component, archive = work/'sdk.7z', work/'sysroot.tar.gz'
        media.extract_slice(installer, component, lock['component'])
        with archive.open('xb') as out:
            subprocess.run([bsdtar, '-xOf', component, lock['member']],
                           stdout=out, timeout=240, check=True)
        media.verify(archive, {'bytes': lock['sysroot_bytes'], 'sha256': lock['sysroot_archive']})
        count = copy_headers(archive, work, lock['headers'] | lock['hardware_headers'] |
                             lock['retail_ui_headers'] | lock['web_headers'])
        (work/'usr').rename(folder/'usr')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-exe', type=Path, required=True)
    parser.add_argument('--bsdtar', default='bsdtar', help='libarchive tar with 7-Zip support')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    print('Verified SDK header files', restore(args.sdk_exe, args.out, args.bsdtar))


if __name__ == '__main__':
    main()
