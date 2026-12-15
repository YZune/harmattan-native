# SPDX-License-Identifier: GPL-2.0-only
"""Only the pinned, unloadable components of a paired launch replay."""
from pathlib import Path
import re

from image import require, sha

SRC = Path(__file__).resolve().parent
PATHS = ('trial-1.ko', 'trial-2.ko')
KINDS = ('kernel',)


def source(lock, name):
    data = (SRC/name).read_bytes()
    require(sha(data) == lock['ram_modules']['sources'][name], 'changed module source '+name)
    return data


def prepare_kernel(key, folder, lock):
    require(key in ('cpu', 'memory'), 'unexpected kernel trial')
    (folder/'fajita_trial.c').write_bytes(source(lock, 'hot-kernel/fajita_trial.c'))
    (folder/'Kbuild').write_text('obj-m := fajita_trial.o\nccflags-y += -DFAJITA_'+key.upper()+'\n')


def pins(lock, plan):
    require(isinstance(plan, dict) and set(plan) == {'kind', 'order'} and
            plan['kind'] in KINDS, 'unknown RAM module trial')
    allowed = lock['ram_modules'][plan['kind']]
    order = plan['order']
    require(isinstance(order, list) and len(order) == 2 and order[0] != order[1] and
            all(isinstance(k, str) and k in allowed for k in order), 'expected two distinct RAM modules')
    return {path: allowed[key] for path, key in zip(PATHS, order, strict=True)}


def label(plan):
    return plan['kind']+':'+','.join(plan['order'])


def stage(tree, lock, kind, paths):
    require(kind in KINDS and len(paths) == 2, 'expected one pair of modules')
    allowed = lock['ram_modules'][kind]
    order = []
    for dest, path in zip(PATHS, paths, strict=True):
        with path.open('rb') as stream:
            data = stream.read(32769)
        digest = sha(data)
        require(0 < len(data) <= 32768 and digest in allowed.values(), 'unrecognized RAM module')
        order.append(next(k for k, v in allowed.items() if v == digest))
        tree.file(dest, data, 0o600)
    plan = dict(kind=kind, order=order)
    a, b = pins(lock, plan).values()
    return plan, [f'-DHOT_{kind.upper()}=1', f'-DTRIAL_ORDER="{label(plan)}"',
                  f'-DTRIAL_A="{a}"', f'-DTRIAL_B="{b}"']


def verify(tree, meta, lock):
    init = tree.resolve('init')
    enabled = 'module_trials' in meta
    require((b'KMOD plan=' in init) == (b'/sys/module/fajita_trial/' in init) ==
            (b'/trial-1.ko' in init) == (b'/trial-2.ko' in init) == enabled,
            'unexpected RAM module loader')
    if not enabled:
        return
    hw = meta.get('hardware') or {}
    require(meta.get('probe') == 'launch' and meta.get('mode') == 'ui-check' and
            meta.get('trace_version') == 1 and meta.get('ams641rw') is True and
            hw.get('mcompositor') is True and hw.get('wifi') is False and
            not set(hw).intersection(('resident', 'rom', 'embedded', 'usb_network', 'modem_check')) and
            not set(meta).intersection(('hot_time', 'performance', 'threads', 'motion_check', 'power_check',
                                        'apps_check', 'desktop_check')), 'unpaired or mixed RAM module trial')
    plan = meta['module_trials']
    expected = pins(lock, plan)
    require(('KMOD plan='+label(plan)+'\n').encode() in init and
            all(digest.encode()+b'\0' in init and path in tree.rows and
                tree.rows[path].mode == 0o100600 and sha(tree.rows[path].data) == digest
                for path, digest in expected.items()), 'RAM module order or bytes changed')


def kernel_sample(key, value, seq, start, end):
    fields = ('little', 'big') if key == 'cpu' else ('total', 'free')
    row = re.fullmatch(rf'{key} seq={seq} us=(\d+) {fields[0]}=(\d+) {fields[1]}=(\d+)', value)
    require(row, 'missing live kernel sample')
    us, a, b = map(int, row.groups())
    require(start <= us <= end and 0 < a <= 4_000_000 and 0 < b <= 4_000_000 and
            (key == 'cpu' or b <= a), 'bad kernel counter or time')
    return dict(us=us, **{fields[0]: a, fields[1]: b})


def check(plan, text, events):
    """Match the two module lifetimes with the independent bridge clock."""
    rows = re.findall(r'^KMOD (.*)$', text, re.M)
    require(len(rows) == 10 and rows[0] == 'plan='+label(plan) and rows[-1] == 'restored=1' and
            'KMOD failed' not in text, 'missing RAM module lifecycle')
    shots = [e['us'] for e in events if e['kind'] == 'image']
    pages = [e['us'] for e in events if e['kind'] == 'page']
    require(len(shots) == 7 and shots == sorted(shots), 'wrong trial replay')
    cycles = []
    last = 0
    for i, key in enumerate(plan['order'], 1):
        begin, first, second, end = rows[4*i-3:4*i+1]
        load = re.fullmatch(rf'live={i} us=(\d+) load_us=(\d+)', begin)
        gone = re.fullmatch(rf'absent={i} us=(\d+) unload_us=(\d+)', end)
        require(load and gone, 'missing live or unloaded module')
        start, insert = map(int, load.groups())
        finish, remove = map(int, gone.groups())
        require(0 < insert <= 1_000_000 and 0 < remove <= 1_000_000 and
                last <= start-insert < start < finish-remove < finish < shots[4],
                'overlapping or delayed module transition')
        a, b = [kernel_sample(key, row, seq, start, finish-remove)
                for seq, row in enumerate((first, second), 1)]
        changes = sum(a['us'] < t < b['us'] for t in pages)
        require(shots[i] <= start-insert and a['us'] < shots[i+1] <= b['us'] and changes and
                (key != 'memory' or a['total'] == b['total']), 'trial did not span the planned interaction')
        cycles.append(dict(module=key, load_us=insert, unload_us=remove,
                           samples=[a, b], flips=changes))
        last = finish
    return cycles
