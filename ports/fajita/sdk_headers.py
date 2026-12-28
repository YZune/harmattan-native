#!/usr/bin/env python3
"""Recover only build headers from a verified offline Qt SDK. No installer is run."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tarfile

import host_io
from shared import host_work
from image import file_sha, require, sha, valid_name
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


def pins(lock):
    return lock['headers'] | lock['hardware_headers'] | lock['retail_ui_headers'] | lock['web_headers']


def verify_headers(folder):
    """Pin the complete compiler search tree, including directories and the C++ alias."""
    lock = json.loads((SRC/'inputs.json').read_bytes())['context_sdk']
    require(stat.S_ISDIR(folder.lstat().st_mode), 'expected a real SDK header directory')
    entries = {}
    files = 0
    pending = [folder]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(folder).as_posix()
            info = path.lstat()
            require(len(entries) < 4096, 'too many SDK header entries')
            if stat.S_ISLNK(info.st_mode):
                require(name == 'usr/include/c++/4.4.1' and os.readlink(path) == '4.4', 'wrong SDK alias')
                entries[name] = ['L', '4.4']
            elif stat.S_ISDIR(info.st_mode):
                pending.append(path)
                entries[name] = ['D']
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 8 << 20,
                        'unexpected SDK header type or size')
                entries[name] = ['F', file_sha(path)]
                files += 1
    for name, code in pins(lock).items():
        key = 'usr/include/'+name.replace('c++/4.4.1/', 'c++/4.4/')
        require(entries.get(key) == ['F', code], 'wrong SDK header '+name)
    tree = json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()
    require(sha(tree) == lock['header_tree'], 'unexpected SDK header tree')
    return files


def restore(installer, folder, bsdtar):
    lock = json.loads((SRC/'inputs.json').read_bytes())['context_sdk']
    require(not folder.exists() and not folder.is_symlink(), 'output must be a fresh directory')
    media.verify(installer, media.MEDIA['sdk'])
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with host_work.session(folder) as work:
        component, archive = work/'sdk.7z', work/'sysroot.tar.gz'
        media.extract_slice(installer, component, lock['component'])
        with archive.open('xb') as out:
            subprocess.run([bsdtar, '-xOf', component, lock['member']],
                           stdout=out, timeout=240, check=True)
        media.verify(archive, {'bytes': lock['sysroot_bytes'], 'sha256': lock['sysroot_archive']})
        tree = work/'headers'
        count = copy_headers(archive, tree, pins(lock))
        require(verify_headers(tree) == count, 'incomplete SDK header extraction')
        (tree/'usr').rename(folder/'usr')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--sdk-exe', type=Path)
    source.add_argument('--check', type=Path, help='verify a complete extracted header directory in place')
    parser.add_argument('--bsdtar', default='bsdtar', help='libarchive tar with 7-Zip support')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if bool(args.sdk_exe) != bool(args.out):
        parser.error('--out is required only for extraction with --sdk-exe')
    with host_io.measure('headers-check' if args.check else 'headers-extract'):
        count = verify_headers(args.check) if args.check else restore(args.sdk_exe, args.out, args.bsdtar)
    print('Verified SDK header files', count)


if __name__ == '__main__':
    main()
