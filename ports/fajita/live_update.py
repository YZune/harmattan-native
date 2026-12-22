#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Historical live revision review and report validation. No device access."""
import json
from pathlib import Path
import re

import hot_modules
from image import require, sha
import live_session as live

SRC = Path(__file__).resolve().parent
TARGETS = {'cpu': 'kernel', 'memory': 'kernel', 'helper': 'display', 'packet': 'display',
           'backlight': 'live'}


def read(path):
    return json.loads(path.read_bytes())


def review(target, data):
    """Keep device selection, module lifetime and the public interface pinned.
    This is a review boundary, not a sandbox for untrusted C.
    """
    kind = TARGETS[target]
    lock = read(SRC/'inputs.json')
    if kind == 'live':
        baseline = hot_modules.source(lock, 'live-display/fajita_trial.c')
        prefix = baseline[:baseline.index(b'{')+1]
        suffix = baseline[baseline.index(b'}'):]
        body = data[len(prefix):-len(suffix)]
        require(data.startswith(prefix) and data.endswith(suffix) and 0 < len(body) < 4096 and
                not any(t in body for t in (b'#', b'{', b'}')), 'edit only the encode_level body')
        return
    baseline = hot_modules.source(lock, 'hot-'+kind+'/fajita_trial.c')
    first, last = b'#ifdef FAJITA_CPU\n', b'#endif\n}'
    prefix, region = baseline.split(first, 1)
    region, suffix = region.split(last, 1)
    a, b = region.split(b'#else\n', 1)
    if target == 'cpu':
        prefix, suffix = prefix+first, b'#else\n'+b+last+suffix
    else:
        prefix, suffix = prefix+first+a+b'#else\n', last+suffix
    require(data.startswith(prefix) and data.endswith(suffix) and
            len(prefix)+len(suffix) < len(data) <= 65536 and b'#' not in data[len(prefix):-len(suffix)],
            'edit only the selected implementation within the pinned trial')


def validate(session, seq, target, data, source):
    if target in live.transport_dev.MODULES:
        return live.transport_dev.validate(session, seq, target, data, source)
    if target == 'driver':
        import driver_update
        return driver_update.validate(session, seq, data, source)
    folder = session/f'update-{seq}'/'build'
    src = (folder/'fajita_trial.c').read_bytes()
    review(target, src)
    receipt = read(folder/'revision.json')
    require(sha(src) == source.hex() == receipt['source'] and receipt['target'] == target and
            receipt['module'] == sha(data) and (folder/(target+'.ko')).read_bytes() == data and
            receipt['build_us'] > 0 and data.startswith(b'\x7fELF\x02\x01\x01') and
            b'name=fajita_trial\0' in data, 'missing matching live build')
    return receipt


def check_backlight(pair, i, count, first, second, page, ready, unload, finish, done):
    matches = []
    for label, value in zip(('trial', 'restored'), pair, strict=True):
        r = re.fullmatch(rf'{label}={i} start=(\d+) read=(\d+) trials={count} failed=0 normal_us=(\d+) level=384',
                         value)
        require(r, 'missing successful bound backlight transfer')
        matches.append(tuple(map(int, r.groups())))
    (start, read_us, old), (restore, confirm, normal) = matches
    a = re.fullmatch(rf'sample={i} backlight seq=1 us=(\d+) calls=0 at=0 level=0 status=0', first)
    b = re.fullmatch(rf'sample={i} backlight seq=2 us=(\d+) calls=1 at=(\d+) level=384 status=0', second)
    require(a and b and 0 < old < ready <= int(a[1]) <= start <= int(b[2]) <= read_us <=
            page['read_us'] <= page['us'] <= int(b[1]) <= unload and
            finish <= restore <= normal <= confirm <= done, 'incorrect backlight write or restore time')
    return dict(written_us=int(b[2]), restored_us=normal, level=384)


def check_modules(session, text, events, rows):
    records = re.findall(r'^MODULE (.*)$', text, re.M)
    pages = [e for e in events if e['kind'] == 'page']
    writes = re.findall(r'^BACKLIGHT (.*)$', text, re.M)
    count = 0
    require(len(writes) == 2*sum(r['target'] == 'backlight' for r in rows), 'wrong backlight count')
    require(len(records) == 4*len(rows), 'missing or duplicate module records')
    for i, row in enumerate(rows, 1):
        target = row['target']
        start, first, second, stop = records[i*4-4:i*4]
        active = re.fullmatch(rf'live={i} us=(\d+)', start)
        absent = re.fullmatch(rf'absent={i} page=(\d+) stop=(\d+) us=(\d+)', stop)
        require(active and absent, 'incomplete live module lifetime')
        ready = int(active[1])
        page, unload, finish = map(int, absent.groups())
        require(row['verified'] <= ready < unload < finish <= row['done'] and
                1 <= page <= len(pages), 'bad live module clock or page')
        row.update(load_us=ready-row['verified'], unload_us=finish-unload, page=page, resident_us=unload-ready)
        if target == 'backlight':
            count += 1
            row.update(check_backlight(writes[count*2-2:count*2], i, count, first, second,
                                       pages[page-1], ready, unload, finish, row['done']))
            continue
        samples = []
        for idx, value in enumerate((first, second), 1):
            prefix = f'sample={i} '
            require(value.startswith(prefix), 'wrong live module sample')
            samples.append(hot_modules.kernel_sample(target, value[len(prefix):], idx, ready, unload))
        a, b = samples
        require(a['us'] <= pages[page-1]['read_us'] <= pages[page-1]['us'] <= b['us'] and
                (target != 'memory' or a['total'] == b['total']), 'missing live page or changed total')
        row['samples'] = samples


if __name__ == '__main__':
    raise SystemExit('live_update.py: live submission is retired; '
                     'use verify.py for offline historical live report validation')
