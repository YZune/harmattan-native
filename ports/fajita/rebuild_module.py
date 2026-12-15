#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Recompile one reviewed source in a trusted private 6T Kbuild tree."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time

import build_panel
from image import file_sha, require, sha

SRC = Path(__file__).resolve().parent
TARGETS = {'cpu': 'kernel', 'memory': 'kernel', 'helper': 'display', 'packet': 'display',
           'backlight': 'live'}
LIMIT = 32768


def private(path):
    s = path.lstat()
    require(path.is_dir() and not path.is_symlink() and s.st_uid == os.getuid() and
            not s.st_mode & 0o077, 'use your own private Kbuild and output directories')


def fingerprints(root, make, tools):
    paths = [make, Path('/usr/bin/clang'), tools/'llvm-strip', tools/'llvm-nm', tools/'llvm-readelf',
             root/'linux/Makefile', root/'host-headers/elf.h', root/'objects/.config',
             root/'objects/include/generated/autoconf.h', root/'objects/include/generated/utsrelease.h',
             root/'objects/scripts/mod/modpost', root/'objects/Module.symvers']
    return {str(p): file_sha(p) for p in paths}


def record(kit, make, tools):
    private(kit)
    info = dict(make=str(make), tools=str(tools), files=fingerprints(kit/'kbuild', make, tools))
    with (kit/'kbuild.json').open('x') as stream:
        json.dump(info, stream, indent=2)


def interface(path, tools, env):
    def run(tool, *options):
        return subprocess.check_output([tools/tool, *options, path], env=env, text=True, timeout=10)
    info = run('llvm-readelf', '--string-dump=.modinfo')
    require('name=fajita_trial\n' in info and 'vermagic=6.16.7-sdm845 ' in info, 'wrong module ABI')
    names = sorted(' '.join(row.split()[:2]) for row in run('llvm-nm', '-g', '-P').splitlines())
    require(names, 'missing module symbols')
    return dict(modinfo=info, symbols=names)


def approved(data, digest):
    require(0 < len(data) <= 65536 and b'\0' not in data and sha(data) == digest,
            'review and pin the exact C source first')


def rebuild(kit, target, out, source=None, digest=None):
    start = time.monotonic_ns()
    require(target in TARGETS and (source is None) == (digest is None), 'bad source or module target')
    kind = TARGETS[target]
    path = 'live-display/fajita_trial.c' if kind == 'live' else 'hot-'+kind+'/fajita_trial.c'
    lock = json.loads((SRC/'inputs.json').read_bytes())['ram_modules']
    data = (source or SRC/path).read_bytes()
    digest = digest if source else lock['sources'][path]
    approved(data, digest)
    kit, out = kit.resolve(strict=True), out.resolve()
    private(kit)
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)), 'Kbuild requires a simple output path')
    root = kit/'kbuild'
    with (kit/'kbuild.json').open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.load(stream)
        make, tools = Path(state['make']), Path(state['tools'])
        base = kit/(target+'.ko')
        require(state['files'] == fingerprints(root, make, tools) and
                file_sha(root/'objects/Module.symvers') == lock['exports'] and
                file_sha(base) == lock[kind][target], 'changed Kbuild kit or reference module')
        out.mkdir(mode=0o700, parents=True)
        env = build_panel.environment(tools, out)
        (out/'fajita_trial.c').write_bytes(data)
        (out/'Kbuild').write_text('obj-m := fajita_trial.o\nccflags-y += -DFAJITA_'+target.upper()+'\n')
        argv = build_panel.kbuild_args(root, make, root/'objects', '/usr/bin/clang', 4)
        module = out/(target+'.ko')
        with (out/'build.log').open('xb') as log:
            for cmd in ([*argv, f'M={out}', 'modules'],
                        [tools/'llvm-strip', '--strip-debug', '--remove-section=.note.gnu.build-id',
                         '-o', module, out/'fajita_trial.ko']):
                subprocess.run(cmd, cwd=out, env=env, stdin=subprocess.DEVNULL, stdout=log,
                               stderr=subprocess.STDOUT, check=True, timeout=40)
        require(0 < module.stat().st_size <= LIMIT and
                interface(module, tools, env) == interface(base, tools, env), 'module interface changed')
        binary = file_sha(module)
        original = digest == lock['sources'][path]
        require((binary == lock[kind][target]) == original,
                'reference did not reproduce or changed source produced identical bytes')
        receipt = dict(target=target, source=digest, module=binary, reference=original,
                       build_us=(time.monotonic_ns()-start)//1000)
        with (out/'revision.json').open('x') as record_file:
            json.dump(receipt, record_file, indent=2)
        return receipt


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--target', choices=TARGETS, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--source', type=Path)
    p.add_argument('--sha256')
    args = p.parse_args()
    print(json.dumps(rebuild(args.kit, args.target, args.out, args.source, args.sha256)))


if __name__ == '__main__':
    main()
