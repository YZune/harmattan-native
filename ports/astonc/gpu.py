#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Cross-link and check the Ace 3 FD740 worker offline. Never build or boot a phone image."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from adapters.graphics import bridge, mesa
from tools.host import apk, cross, host_resources, host_work
from tools.host.checks import require, sha

PROFILE = bridge.Renderer.FD740
WORKER_SHA256 = '0c99daafccbd4bbf20e3fdddacdcaf01a33d569e075fd22d562134cc51541b10'


GALLIUM = 'lib/libgallium-25.2.7.so'
DRIVERS = mesa.DRIVERS | {'xl/'+GALLIUM: (12604528, '163e17d975a25688cc4cbecdd2b456d927b7f7b4746ad4c96ba339e3794109fe')}


def round_texcoords(source):
    # For a 1:1 blit, triangle interpolation can land just below the
    # texel centre. Truncation then blends in the preceding texel.
    old = '.texcoordroundmode = COORD_TRUNCATE,'
    require(sha(source.encode()) == 'f47ace34f87c46fdfd62e34a1a4921911002d29a49fea1ce2c28318e3fc9dd69'
            and source.count(old) == 1, 'unexpected Freedreno sampler setup')
    return source.replace(old, '.texcoordroundmode = CHIP == A7XX ? COORD_ROUND_NEAREST_EVEN : COORD_TRUNCATE,')


def build(inputs, llvm, work, output):
    host_work.durable(output)
    require(not output.exists(), 'choose a new FD740 output directory')
    host_resources.check_space(work, 3)
    root = work/'mesa'
    root.mkdir()
    mesa.prepare(inputs, root, llvm.resolve())
    emit = root/mesa.MESA/'src/gallium/drivers/freedreno/a6xx/fd6_emit.cc'
    emit.write_text(round_texcoords(emit.read_text()))
    mesa.compile_driver(root, host_resources.detect().jobs(cap=8))
    files = mesa.read_driver_set(root/'install/usr', DRIVERS)
    output.mkdir(mode=0o700, parents=True)
    for name, data in files.items():
        dst = output/name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)


def assets(inputs, prefix, *, link_only=False):
    # A link test can still use the 6T libraries. Never put them in a GPU image.
    drivers = DRIVERS
    if link_only and sha((prefix/GALLIUM).read_bytes()) == mesa.DRIVERS['xl/'+GALLIUM][1]:
        drivers = mesa.DRIVERS
    result = mesa.read_driver_set(prefix, drivers)
    require(PROFILE.label.encode() + b'\0' in result[GALLIUM],
            'missing FD740 device name in the pinned Gallium build')
    # Resolve SONAME symlinks inside the verified archives, never on the host.
    missing = set(mesa.RUNTIME)
    for package, digest in mesa.PACKAGES.items():
        if '-dev-' in package:
            continue
        with apk.payload(inputs/package, {'sha256': digest}) as archive:
            for name in missing.intersection(archive.getnames()):
                blob = archive.extractfile(name).read()
                require(sha(blob) == mesa.RUNTIME[name], 'unexpected runtime library '+name)
                result['sysroot/'+name] = blob
                missing.remove(name)
    require(not missing, 'incomplete musl runtime')
    return result


def check_worker(inputs, prefix, llvm, rustc, work):
    cross.check_tools(llvm)
    require(subprocess.check_output([rustc, '--version'], text=True).startswith('rustc 1.100.1 '),
            'expected Rust 1.100.1 with the AArch64 musl target')
    bridge.prepare_worker(work, inputs, assets(inputs, prefix, link_only=True))
    env = os.environ | host_work.environment(work)
    binary = bridge.worker(work, llvm, rustc, env, PROFILE)
    require(sha(binary) == WORKER_SHA256, 'different FD740 worker')
    return sha(binary)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--mesa', type=Path, help='verified Freedreno prefix for a link test')
    action.add_argument('--build-mesa', type=Path, help='create a new pinned A7xx prefix for the RAM desktop')
    parser.add_argument('--inputs', type=Path, default=Path('extracted/quickstart/inputs/mesa'))
    parser.add_argument('--llvm', type=Path, default=Path('extracted/quickstart/tools/llvm'))
    parser.add_argument('--rustc', type=Path, default=Path('local/rust-1.100.1/bin/rustc'))
    args = parser.parse_args()
    os.umask(0o077)
    with host_work.session() as work:
        if args.build_mesa:
            build(args.inputs, args.llvm, work, args.build_mesa)
        digest = check_worker(args.inputs, args.build_mesa or args.mesa, args.llvm.resolve()/'bin', args.rustc.resolve(), work)
    print('Checked AArch64 FD740 GBM worker offline, SHA-256', digest)
    print('No firmware, render node or device tested.')


if __name__ == '__main__':
    main()
