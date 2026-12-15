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


def split_source(raw):
    """Extract real Linux driver operations, keeping device ownership fixed."""
    def offset(token):
        require(raw.count(token) == 1, 'unexpected panel source boundary')
        return raw.index(token)

    params = offset('static unsigned int prepared, enabled;')
    context = offset('struct samsung_s6e3fc2x01 {')
    methods = offset('static inline\nstruct samsung_s6e3fc2x01 *to_samsung')
    mode = offset('static const struct drm_display_mode ams641rw_mode =')
    get_modes = offset('static int s6e3fc2x01_get_modes(')
    registration = offset('static struct backlight_device *\ns6e3fc2x01_create_backlight')
    common = raw[:params] + raw[context:methods].replace(
        'struct gpio_desc *reset_gpio;', 'struct gpio_desc *reset_gpio;\n\tstruct drm_device *display;\n\tunsigned int restarts;')
    body = '#include "panel_context.h"\n\n' + raw[params:context] + raw[methods:registration]
    binding = '#include "panel_context.h"\n\n' + raw[mode:get_modes]
    binding += ('extern const struct drm_panel_funcs samsung_s6e3fc2x01_panel_funcs;\n'
                'extern const struct backlight_ops s6e3fc2x01_panel_bl_ops;\n'
                '#include "panel_owner.h"\n\n')
    binding += raw[registration:].replace('&samsung_s6e3fc2x01_panel_funcs,', '&bound_ops,').replace(
        '&s6e3fc2x01_panel_bl_ops,', '&bound_light,')
    anchor = '\tdrm_panel_add(&ctx->panel);'
    require(binding.count(anchor) == 1, 'missing panel registration')
    binding = binding.replace(anchor, '\tret = devm_add_action_or_reset(dev, forget_display, ctx);\n'
                              '\tif (ret)\n\t\treturn ret;\n'
                              '\tret = devm_device_add_group(dev, &restart_group);\n'
                              '\tif (ret)\n\t\treturn ret;\n\n'+anchor)
    return common, body, binding


TABLES = (b'struct drm_panel_funcs samsung_s6e3fc2x01_panel_funcs',
          b'struct backlight_ops s6e3fc2x01_panel_bl_ops')


def link_tables(body):
    for field in TABLES:
        table = 'const '+field.decode()
        require(body.count('static '+table) == 1, 'unexpected panel operations')
        body = body.replace('static '+table, table)
    return body


def owner(folder, raw):
    common, body, binding = split_source(raw)
    for name in ('panel_owner.h', 'panel_version.h', 'panel_cycle.h'):
        (folder/name).write_bytes((SRC/name).read_bytes())
    (folder/'panel_context.h').write_text(common)
    (folder/'driver.c').write_text(body)
    linked = link_tables(body)
    (folder/'default.c').write_text(linked)
    (folder/'binding.c').write_text(binding)
    (folder/'Kbuild').write_text('obj-m := fajita_ams641rw.o\n'
                                'fajita_ams641rw-y := binding.o default.o\n'
                                'ccflags-y += -DFAJITA_AMS641RW\n')


def build(kit, out):
    require(re.fullmatch(r'[A-Za-z0-9_./-]+', str(out)), 'use a simple Kbuild directory')
    with environment(kit) as (root, make, tools, lock):
        out.mkdir(mode=0o700, parents=True)
        owner(out, base_source(root, lock))
        require(file_sha(out/'driver.c') == lock['panel_driver']['implementation'],
                'driver source split has changed')
        ko = compile_module(root, make, tools, out, 'fajita_ams641rw')
        require(file_sha(ko) == lock['panel_driver']['split'], 'driver does not reproduce')
        print('Verified', ko)


def history(value, cycle=False):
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
    require(not base['id'] and base['prepare'] == base['enable'] == 1 + int(cycle) and
            base['modes'] and base['disable'] == base['unprepare'] == int(cycle) and
            not rows[-1]['end'], 'bad initial or final panel state')
    return rows


def verify_image(tree, meta):
    enabled = 'panel_driver' in meta
    require((b'PANEL_EPOCHS ' in tree.resolve('init')) == enabled, 'wrong panel history mode')
    require((b'PANEL_CYCLE elapsed=' in tree.resolve('init')) == ('panel_cycle' in meta),
            'unexpected panel cycle')
    if 'panel_cycle' in meta:
        require(meta['panel_cycle'] is True and meta.get('panel_driver') == 'split' and
                meta.get('probe') == 'launch', 'unexpected panel exercise')
    if enabled:
        desk = meta.get('live_session', {}).get('mode') == 'desk'
        require((meta['panel_driver'] is True or meta['panel_driver'] == 'split') and
                meta.get('mode') == ('panel' if desk else 'ui-check') and
                (desk or meta.get('probe') == 'launch' or meta.get('motion_check')) and
                meta['hardware']['wifi'] is False and meta['hardware']['mcompositor'] and
                not set(meta).intersection(('module_trials', 'hot_time')) and
                ('live_session' not in meta or (meta['live_session']['mode'] in ('driver', 'desk') and
                 meta['panel_driver'] == 'split' and 'panel_cycle' not in meta)),
                'unexpected panel development image')


def check(text, cycle=False, live=False):
    records = re.findall(r'^PANEL_EPOCHS (.*)$', text, re.M)
    require(len(records) == 1, 'missing panel history')
    receipts = re.findall(r'^PANEL_CYCLE (.*)$', text, re.M)
    require(len(receipts) == int(cycle), 'unexpected panel cycle')
    if cycle:
        m = re.fullmatch(r'elapsed=(\d+) prepared=2 enabled=2', receipts[0])
        require(m and 460 <= int(m[1]) < 3000 and
                text.index('DCS phase=online ') < text.index('PANEL_CYCLE ') <
                text.index('DCS phase=warm ') < text.index('DEVICES_SAMPLED\n'),
                'incomplete panel cycle')
    rows = history(records[0], cycle)
    require((3 <= len(rows) <= 10) if live else len(rows) == 1, 'unexpected version change')
    return rows


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    build(args.kit.resolve(strict=True), args.out.resolve())
