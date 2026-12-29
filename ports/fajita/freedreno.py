#!/usr/bin/env python3
"""Offline, out-of-tree, ARM64 Freedreno build for the private GLES worker."""
import argparse
import os
from pathlib import Path

from shared import host_resources, host_work
from adapters.graphics import mesa
from adapters.graphics.mesa import MESA, PACKAGES, SOURCE_SHA256, prepare
from tools.host.checks import require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--keep-work', action='store_true', help='retain compiler work trees for inspection')
    parser.add_argument('--llvm', required=True, type=Path, help='upstream LLVM 22.1.8 root containing bin/')
    parser.add_argument('-j', type=int, help='default based on CPU and available RAM')
    args = parser.parse_args()
    if args.j is None:
        args.j = host_resources.detect().jobs()
    os.umask(0o077)
    with host_resources.reserve_space(args.out, 1), \
            host_work.compiler_tree(args.out, 'mesa', keep=args.keep_work) as target:
        build(args, target.resolve())
    print('Verified Mesa prefix', args.out/'install/usr')


def build(args, out):
    require(args.j > 0 and not out.exists(), 'choose a new output directory and a positive job count')
    out.mkdir(parents=True)
    prepare(args.inputs, out, args.llvm.resolve())
    mesa.compile_driver(out, args.j)
    mesa.read_freedreno(out/'install/usr')


if __name__ == '__main__':
    main()
