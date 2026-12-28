#!/usr/bin/env python3
"""List or verify local 6T build inputs. Never fetch or copy files."""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT/'ports/fajita'
sys.path[:0] = [str(ROOT), str(PORT)]
import build_dummy
import collect_packages
from tools.host import cross
import freedreno
import linux739
import llvm739
import wcn739


def inventory():
    guest = json.loads((ROOT/'docs/guest-media.json').read_bytes())
    lock = json.loads((PORT/'inputs.json').read_bytes())
    kernel = llvm739.current(lock['linux739'])
    groups = {
        'guest': {guest[k]['filename']: guest[k]['sha256'] for k in ('firmware', 'sdk')},
        'kernel': kernel['sources'],
        'board': {'fajita.config': kernel['config'], **kernel['board_sources']},
        'terminal': {lock['meego_terminal']['package']: lock['meego_terminal']['archive_sha256']},
        'decoder': {v['package']: v['archive_sha256'] for v in lock['startup_decoder'].values()},
        'mesa': {freedreno.MESA+'.tar.xz': freedreno.SOURCE_SHA256, cross.RUNTIME: cross.RUNTIME_SHA,
                 **freedreno.PACKAGES},
        'xorg': build_dummy.INPUTS,
    }
    if platform.system() == 'Darwin':
        groups['kernel'] = kernel['sources'] | {cross.MUSL: cross.MUSL_SHA}
    cache_names = {}
    for group in ('base', 'hardware'):
        groups[group] = {}
        for name, origin, digest in collect_packages.sources(collect_packages.selection(lock, group == 'hardware')):
            groups[group][origin.as_posix()] = digest
            cache_names[group, origin.as_posix()] = name
    for group, pins in [('offline', kernel), ('daily', wcn739.pins(kernel, settings=True)),
                        ('diagnostic', wcn739.pins(kernel))]:
        groups['bundle-'+group] = {name: pins['archive'] if name == 'kernel.tar' else pins['modules'][name]['sha256']
                                   for name in linux739.BUNDLE_FILES}
    return groups, cache_names


def check(folder, name, digest, cache_name):
    try:
        path = (collect_packages.locate(folder, Path(name), cache_name)
                if cache_name else folder/name)
        if not path or not path.is_file():
            return 'missing'
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                return 'wrong SHA-256'
    except OSError:
        return 'unreadable'


def main():
    groups, cache_names = inventory()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group', nargs='?', choices=sorted(groups), help='default: list all groups')
    parser.add_argument('--check', metavar='DIR', type=Path, help='check one group in this directory')
    args = parser.parse_args()
    if args.check and not args.group:
        parser.error('--check requires one group')
    failures = 0
    for group in ([args.group] if args.group else groups):
        for name, digest in sorted(groups[group].items()):
            label = group+'/'+name
            if not args.check:
                print(digest, label, sep='  ')
                continue
            problem = check(args.check, name, digest, cache_names.get((group, name)))
            if problem:
                print(f'{problem}: {label}', file=sys.stderr)
                failures += 1
    if args.check:
        total = len(groups[args.group])
        print(f'{args.group}: {total-failures}/{total} verified')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
