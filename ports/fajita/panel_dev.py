#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the paired, volatile AMS641RW development driver from the locked adaptation."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess

import build_panel
from image import file_sha, require, sha
import rebuild_module

SRC = Path(__file__).resolve().parent
FIELDS = ('id', 'start', 'end', 'first', 'last', 'prepare', 'enable', 'disable', 'unprepare',
          'modes', 'brightness', 'external', 'failed', 'level')


@contextmanager
def environment(kit):
    rebuild_module.private(kit)
    lock = json.loads((SRC/'inputs.json').read_bytes())
    root = kit/'kbuild'
    with (kit/'kbuild.json').open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.load(stream)
        make, tools = Path(state['make']), Path(state['tools'])
        require(state['files'] == rebuild_module.fingerprints(root, make, tools) and
                file_sha(root/'objects/Module.symvers') == lock['ram_modules']['exports'] and
                file_sha(kit/'fajita_ams641rw.ko') == lock['ams641rw']['sha256'],
                'changed Kbuild or base panel')
        yield root, make, tools, lock


def compile_module(root, make, tools, folder, name, *flags):
    env = build_panel.environment(tools, folder)
    argv = build_panel.kbuild_args(root, make, root/'objects', '/usr/bin/clang', 4)
    module = folder/(name+'.ko')
    out = folder/'checked.ko'
    with (folder/'build.log').open('xb') as log:
        for command in ([*argv, 'M='+str(folder), *flags, 'modules'],
                        [tools/'llvm-strip', '--strip-debug', '--remove-section=.note.gnu.build-id',
                         '-o', out, module]):
            subprocess.run(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=40)
    # The bound owner is booted with the image. Only revisions cross the live link.
    require(0 < out.stat().st_size and b'vermagic=6.16.7-sdm845 ' in out.read_bytes(),
            'wrong driver size or ABI')
    return out


def base_source(root, lock):
    raw = (root/'modules/fajita_ams641rw.c').read_bytes()
    require(sha(raw) == lock['ams641rw']['adapted_sha256'], 'unexpected panel adaptation')
    return raw.decode()


def owner(folder, raw):
    marker = 'static struct backlight_device *\ns6e3fc2x01_create_backlight'
    require(raw.count(marker) == 1 and raw.count('&samsung_s6e3fc2x01_panel_funcs,') == 1 and
            raw.count('&s6e3fc2x01_panel_bl_ops,') == 1, 'unexpected registration')
    for file in ('panel_version.h', 'panel_owner.h'):
        (folder/file).write_bytes((SRC/file).read_bytes())
    raw = raw.replace(marker, '#include "panel_owner.h"\n\n'+marker)
    raw = raw.replace('&samsung_s6e3fc2x01_panel_funcs,', '&bound_ops,')
    raw = raw.replace('&s6e3fc2x01_panel_bl_ops,', '&bound_light,')
    (folder/'fajita_ams641rw.c').write_text(raw)
    (folder/'Kbuild').write_text('obj-m := fajita_ams641rw.o\nccflags-y += -DFAJITA_AMS641RW\n')


def build(kit, out):
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)), 'use a simple Kbuild directory')
    with environment(kit) as (root, make, tools, lock):
        out.mkdir(mode=0o700, parents=True)
        owner(out, base_source(root, lock))
        ko = compile_module(root, make, tools, out, 'fajita_ams641rw')
        require(file_sha(ko) == lock['panel_driver']['owner'], 'driver does not reproduce')
        print('Verified', ko)


def history(value):
    rows = []
    for line in value.split(';'):
        fields = line.split(',')
        require(len(fields) == len(FIELDS) and all(re.fullmatch(r'[0-9]{1,16}', x) for x in fields),
                'invalid panel counters')
        r = dict(zip(FIELDS, map(int, fields)))
        require(not r['failed'] and 0 < r['start'] <= r['first'] <= r['last'] and
                0 < r['external'] <= r['brightness'] and r['level'] <= 1023 and
                (not rows or rows[-1]['end'] == r['start'] and rows[-1]['last'] <= r['start']),
                'missing or failed panel callbacks')
        rows.append(r)
    base = rows[0]
    require(not base['id'] and base['prepare'] == base['enable'] == 1 and base['modes'] and
            not (base['disable'] or base['unprepare'] or rows[-1]['end']), 'bad initial or final panel state')
    return rows


def verify_image(tree, meta):
    enabled = 'panel_driver' in meta
    require((b'PANEL_EPOCHS ' in tree.resolve('init')) == enabled, 'wrong panel history mode')
    if enabled:
        require(meta['panel_driver'] is True and meta.get('mode') == 'ui-check' and
                (meta.get('probe') == 'launch' or meta.get('motion_check')) and
                meta['hardware']['wifi'] is False and meta['hardware']['mcompositor'] and
                not set(meta).intersection(('module_trials', 'hot_time', 'live_session')),
                'unexpected panel development image')


def check(text):
    records = re.findall(r'^PANEL_EPOCHS (.*)$', text, re.M)
    require(len(records) == 1, 'missing panel history')
    rows = history(records[0])
    require(len(rows) == 1, 'unexpected version change')
    return rows


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    build(args.kit.resolve(strict=True), args.out.resolve())
