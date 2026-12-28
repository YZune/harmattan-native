#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the pinned Mesa software renderer offline. No boot or render node."""
import argparse
import os
from pathlib import Path
import shutil

import check
import compositor
import freedreno as mesa
from tools.host import host_resources, host_work
from tools.host.checks import require, sha

DRIVERS = {
    'libEGL.so.1': '5303cdacae0b1d682f334d47f10877658d497f73a59c191b8a291e2f642dbc70',
    'libGLESv2.so.2': '904333869d96e0e4206c0a7f17f163a84208b40281531c7c84a32a3c0389a6b6',
    'libgbm.so.1': '243ebcbde8cf50298312bb6592e0c9f08b801b123f6e86e367c575d7f93c280a',
    'libgallium-25.2.7.so': '59f650f0048fed6b1ece69c6a773f79bfd098d2ba16ae6b028bbfe603e45e488',
}
RUNTIME = {
    'lib/ld-musl-aarch64.so.1': '652a04bcb0326733f762eca799887bbc9e070df0a0d6668238769f6dfcdc77c2',
    'usr/lib/libdrm.so.2': 'd1e313a701dc97b766ea17f6110125347e03cc1c5cd4a91340420382d30e5d8a',
    'usr/lib/libexpat.so.1': 'da125f8cc6bfee8140352b3ba5b9a72dff9d91f8a88c6d9901a1a5f3aea8b5ad',
    'usr/lib/libgcc_s.so.1': 'fd240181fecbb70409aa70ccb76671a96ac22be540e6398fe66d6800a16b2b18',
    'usr/lib/libstdc++.so.6': 'bafcd4d332533ba4b30d09e8e59fd305818abb633742f68151a1efcdc24be213',
    'usr/lib/libz.so.1': '5f05cb927503c68316a56a1588611cb72b7d05c160b780d92bfa6b8cfccda762',
}


def runtime_path(name):
    return name if name.startswith('lib/') else 'xl/lib/'+Path(name).name


def read(prefix):
    """Pin both ends of the ABI, including every header used for the cross-link."""
    data = {}
    for folder, hashes in [('include', compositor.HEADERS), ('lib', DRIVERS), ('sysroot', RUNTIME)]:
        for name, expected in hashes.items():
            path = folder+'/'+name
            raw = (prefix/path).read_bytes()
            require(sha(raw) == expected, 'unexpected Mesa input '+path)
            data[path] = raw
    return data


def build(inputs, llvm, work, jobs):
    out = work/'mesa'
    out.mkdir()
    mesa.prepare(inputs, out, llvm.resolve())
    options = ['-Dgallium-drivers=softpipe' if s.startswith('-Dgallium-drivers=') else s
               for s in mesa.OPTIONS if not s.startswith('-Dfreedreno-kmds=')]
    require(options.count('-Dgallium-drivers=softpipe') == 1 and jobs > 0, 'wrong Mesa configuration')
    env = os.environ | host_work.environment(out) | {'PYTHONHASHSEED': '0'}
    for key in ('PKG_CONFIG_PATH', 'PKG_CONFIG_LIBDIR', 'PKG_CONFIG_SYSROOT_DIR', 'DESTDIR'):
        env.pop(key, None)
    for cmd in (['meson', 'setup', 'build', mesa.MESA, '--cross-file', 'cross.ini', '--prefix=/usr',
                 '--libdir=lib', '--wrap-mode=nodownload', *options],
                ['ninja', '-C', 'build', '-j', str(jobs)],
                ['meson', 'install', '--no-rebuild', '-C', 'build', '--destdir', str(out/'install')]):
        host_work.checked(cmd, cwd=out, env=env)
    prefix = out/'install/usr'
    for name in RUNTIME:
        dst = prefix/'sysroot'/name
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(out/'sysroot'/name, dst)
    return read(prefix)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--inputs', type=Path, default=Path('extracted/quickstart/inputs/mesa'))
    parser.add_argument('--llvm', type=Path, default=Path('extracted/quickstart/tools/llvm'))
    parser.add_argument('--out', type=Path, required=True, help='new private reusable prefix')
    args = parser.parse_args()
    os.umask(0o077)
    host_resources.check_space(args.out, 2)
    host_work.durable(args.out)
    require(not args.out.exists(), 'choose a new Mesa prefix')
    with host_work.session() as work:
        data = build(args.inputs, args.llvm, work, host_resources.detect().jobs(cap=8))
    args.out.mkdir(mode=0o700, parents=True)
    for key, blob in data.items():
        dst = args.out/key
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
    require(read(args.out) == data, 'changed Mesa prefix')
    print('Verified ARM64 Mesa softpipe libraries and headers.')


if __name__ == '__main__':
    main()
