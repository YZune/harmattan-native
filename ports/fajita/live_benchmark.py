#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Historical offline checks for the eight-edit display benchmark. No device commands."""
import csv
from pathlib import Path
import statistics
import struct

import hot_modules
from image import require, sha
from live_session import write_json
from live_update import read, review

SRC = Path(__file__).resolve().parent
ROUNDS = 8


def revision(nonce, seq):
    """Select a permutation from the phone's freshly generated challenge."""
    require(len(nonce) == 16 and 1 <= seq <= ROUNDS, 'bad benchmark window or round')
    index = (seq-1)//2
    lock = read(SRC/'inputs.json')
    if seq % 2:
        target = 'cpu'
        i = (nonce[0]+index) % 4 + 1
        original = hot_modules.source(lock, 'hot-kernel/fajita_trial.c')
        old = b'cpufreq_quick_get(0), cpufreq_quick_get(4)'
        new = f'cpufreq_quick_get({i % 4}), cpufreq_quick_get({4 + i//4})'.encode()
    else:
        target = 'backlight'
        original = hot_modules.source(lock, 'live-display/fajita_trial.c')
        high, low = b'out[0] = level >> 8;', b'out[1] = level & 255;'
        old = high+b'\n\t'+low
        saved = b'volatile u16 snapshot = level;\n\t'
        new = (low+b'\n\t'+high, b'*(volatile __be16 *)out = cpu_to_be16(level);',
               saved+b'out[0] = snapshot >> 8;\n\tout[1] = snapshot & 255;',
               saved+b'out[1] = snapshot & 255;\n\tout[0] = snapshot >> 8;')[(nonce[1]+index) % 4]
    require(original.count(old) == 1, 'unrecognized benchmark source')
    # Bind the source itself to this boot. Machine code uniqueness is
    # verified separately, since a comment alone cannot prove a new build.
    stamp = ('/* paired revision '+sha(nonce+bytes([seq]))+' */ ').encode()
    data = original.replace(old, stamp+new)
    review(target, data)
    return target, data


def text_section(module):
    """Compare executable bytes independently of filenames and module metadata."""
    require(module.startswith(b'\x7fELF\x02\x01\x01') and len(module) >= 64, 'expected ELF64 LE')
    table, = struct.unpack_from('<Q', module, 40)
    stride, count, names = struct.unpack_from('<HHH', module, 58)
    require(stride == 64 and 0 < names < count and table+count*stride <= len(module),
            'invalid benchmark section table')

    def section(i):
        name, kind, flags, _, offset, size = struct.unpack_from('<IIQQQQ', module, table+i*stride)
        return name, kind, flags, module[offset:offset+size], size

    strings = section(names)[3]
    text = [data for name, kind, flags, data, size in map(section, range(count))
            if strings[name:name+6] == b'.text\0' and kind == 1 and flags & 4 and size == len(data)]
    require(len(text) == 1 and text[0], 'no unique executable .text')
    return text[0]


def text_digest(module):
    return sha(text_section(module))


def timing(edit, host, ack, previous, build_us):
    begin, saved, returned = (edit[k] for k in ('begin', 'saved', 'returned'))
    receipt = ack['received']
    require(previous <= begin <= saved <= host['start'] < host['queued'] <= ack['start'] <=
            ack['sent'] < receipt <= returned and 0 < build_us <= host['queued']-host['start'],
            'overlapping edit, compile or USB acknowledgement')
    return dict(edit_us=saved-begin, dispatch_us=ack['start']-saved-build_us,
                host_write_us=ack['sent']-ack['start'], save_to_ack_us=receipt-saved,
                edit_to_ack_us=receipt-begin, edit_to_return_us=returned-begin)


def check(session, result):
    rows = result['live_session']
    require(len(rows) == ROUNDS and result['hardware']['presentation']['checks'] == 10+ROUNDS,
            'incomplete benchmark or missing active page checks')
    window = read(session/'window.json')
    nonce, last = bytes.fromhex(window['token']), window['opened']
    seen = set()
    edits = []
    for seq, row in enumerate(rows, 1):
        target, data = revision(nonce, seq)
        require(row['seq'] == seq and row['target'] == target and row['source'] == sha(data),
                'missing in-session source edit')
        folder = session/f'update-{seq}'
        module = (folder/'build'/(target+'.ko')).read_bytes()
        digest = text_digest(module)
        require(sha(module) == row['module'] and digest not in seen, 'stale executable or repeated .text')
        seen.add(digest)
        edit = read(session/'benchmark'/f'edit-{seq}.json')
        host = read(folder/'host.json')
        ack = read(session/f'ack-{seq}.json')
        row.update(timing(edit, host, ack, last, row['build_us']), text_sha256=digest)
        require(row['edit_us']+row['dispatch_us']+row['build_us']+row['exchange_us'] ==
                row['edit_to_ack_us'], 'inconsistent benchmark totals')
        edits.append(edit['begin'])
        last = edit['returned']
    require(last <= read(session/'ack-9.json')['start'], 'close preceded final return')
    stats = {target: summary([r for r in rows if target == 'all' or r['target'] == target])
             for target in ('cpu', 'backlight', 'all')}
    # Include all intervening CLI exits and handoffs in the continuous run.
    stats['all'].update(first_edit_to_last_ack_us=edits[-1]-edits[0]+rows[-1]['edit_to_ack_us'],
                        first_edit_to_last_return_us=last-edits[0])
    return stats


def summary(rows):
    values = [row['edit_to_ack_us'] for row in rows]
    return dict(rounds=len(rows), min_us=min(values), median_us=statistics.median(values),
                max_us=max(values), sum_us=sum(values))


def export(folder, result):
    folder.mkdir(mode=0o700, parents=True)
    rows = result['live_session']
    fields = ('seq', 'target', 'edit_us', 'dispatch_us', 'build_us', 'exchange_us', 'host_write_us',
              'verify_us', 'load_us', 'resident_us', 'unload_us', 'page', 'save_to_ack_us',
              'edit_to_ack_us', 'edit_to_return_us', 'source', 'module', 'text_sha256')
    with (folder/'timings.csv').open('x', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    write_json(folder/'summary.json', result['live_benchmark'])


if __name__ == '__main__':
    raise SystemExit('live_benchmark.py: live submission is retired; '
                     'use verify.py --live-report for offline historical validation')
