#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Measure successive live edits to the actual panel implementation."""
import argparse
import csv
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

import driver_update
from image import require, sha
from live_benchmark import ROUNDS, summary, timing
from live_session import clock, write_json
from live_update import active, read

SRC = Path(__file__).resolve().parent


def revision(body, nonce, seq, cycle):
    """Cumulative changes, preserving the fixed timing, voltage and DCS data."""
    require(len(nonce) == 16 and 1 <= seq <= ROUNDS, 'invalid driver edit sequence')
    require(sha(body) == read(SRC/'inputs.json')['panel_driver']['implementation'],
            'use the unmodified driver from the pinned owner build')
    source = body.decode()

    def edit(old, new):
        nonlocal source
        require(source.count(old) == 1, 'unrecognized panel source')
        source = source.replace(old, new)

    if cycle:
        edit('s6e3fc2x01_off(ctx);\n\n\treturn 0;', 'return s6e3fc2x01_off(ctx);')
        if seq >= 2:
            edit('ret = regulator_bulk_enable(',
                 'if (!ctx->reset_gpio || !ctx->dsi->attached)\n\t\treturn -ENODEV;\n\t'
                 'ret = regulator_bulk_enable(')
        if seq >= 3:
            on = 's6e3fc2x01_test_key_on_lvl1(&dsi_ctx);\n\tmipi_dsi_dcs_set_display_on_multi(&dsi_ctx);'
            edit(on, 'if (!panel->prepared)\n\t\treturn -EINVAL;\n\t'+on)
        if seq >= 4:
            off = 'regulator_bulk_disable(ARRAY_SIZE(s6e3fc2x01_supplies), ctx->supplies);'
            edit(off+'\n\n\treturn 0;', 'return '+off)
        if seq >= 5:
            edit('return drm_connector_helper_get_modes_fixed(',
                 'if (connector->dev != to_samsung_s6e3fc2x01(panel)->display)\n\t\treturn -EINVAL;\n\t'
                 'return drm_connector_helper_get_modes_fixed(')
        step = seq-5
    else:
        step = seq
    if step > 0:
        decl = 'int err;\n\n\tdsi->mode_flags &= ~MIPI_DSI_MODE_LPM;'
        checks = 'if (brightness > 1023)\n\t\treturn -ERANGE;'
        if step >= 3:
            checks += '\n\tif (bl->props.max_brightness != 1023)\n\t\treturn -EINVAL;'
        if step >= 4:
            checks += '\n\tif (!dsi->attached)\n\t\treturn -ENODEV;'
        if step >= 5:
            checks += '\n\tif (!dsi->lanes || dsi->lanes > 4)\n\t\treturn -EINVAL;'
        if step >= 6:
            checks += '\n\tif (dsi->channel > 3)\n\t\treturn -EINVAL;'
        if step >= 7:
            checks += '\n\tif (!dsi->host)\n\t\treturn -ENODEV;'
        if step >= 8:
            checks += '\n\tif (!dsi->host->ops || !dsi->host->ops->transfer)\n\t\treturn -EIO;'
        declaration = 'int err;'
        if step >= 2:
            declaration += '\n\t__be16 payload = cpu_to_be16(brightness);'
            edit('err = mipi_dsi_dcs_set_display_brightness_large(dsi, brightness);',
                 'err = mipi_dsi_dcs_write(dsi, MIPI_DCS_SET_DISPLAY_BRIGHTNESS,\n'
                 '\t\t\t\t &payload, sizeof(payload));\n\tif (err >= 0)\n\t\terr = 0;')
        edit(decl, decl.replace('int err;', declaration+'\n\n\t'+checks))
    stamp = '/* paired revision '+sha(nonce+bytes([seq]))+' */'
    anchor = 'static unsigned int prepared, enabled;'
    edit(anchor, stamp+'\n'+anchor)
    data = source.encode()
    driver_update.review(data)
    return data


def run(build, session, kit, owner):
    limit = clock()+115_000_000
    while not (session/'window.json').exists():
        require(clock() < limit and not (session/'return.json').exists(), 'no paired window')
        time.sleep(.025)
    mode, _, nonce = active(build, session)
    require(mode == 'driver' and not (session/'update-1').exists(), 'use a fresh driver replay')
    work = session/'driver-run'
    work.mkdir(mode=0o700)
    baseline = (owner/'driver.c').read_bytes()
    (work/'original.c').write_bytes(baseline)
    cycle = read(build/'manifest.json').get('driver_cycle', False)
    client = [sys.executable, '-B', SRC/'live_update.py', build, '--capture', session]
    seen = set()
    for seq in range(1, ROUNDS+1):
        begin = clock()
        data = revision(baseline, nonce, seq, cycle)
        path = work/'driver.c'
        with path.open('wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        saved = clock()
        cmd = [*client, '--kit', kit, '--owner', owner, '--target', 'driver',
               '--source', path, '--sha256', sha(data)]
        result = json.loads(subprocess.check_output(cmd))
        returned = clock()
        require(result['seq'] == seq and result['target'] == 'driver', 'wrong driver receipt')
        write_json(work/f'edit-{seq}.json', dict(begin=begin, saved=saved, returned=returned))
        code = read(session/f'update-{seq}/build/revision.json')['methods']
        require(code not in seen, 'repeated executable driver code')
        seen.add(code)
        print(f'{seq} driver edit to CLI return {(returned-begin)/1e6:.3f} s', flush=True)
    # Give the last implementation the same opportunity for an independent
    # callback. This interval follows the final receipt and is reported apart.
    time.sleep(.8)
    subprocess.run([*client, '--finish'], check=True)


def check(session, result, cycle):
    rows = result['live_session']
    require(len(rows) == ROUNDS and result['hardware']['presentation']['checks'] == 11+2*ROUNDS and
            len(result['panel_driver']) == ROUNDS+2, 'incomplete driver benchmark')
    window = read(session/'window.json')
    work = session/'driver-run'
    baseline = (work/'original.c').read_bytes()
    nonce, last = bytes.fromhex(window['token']), window['opened']
    seen = set()
    first = None
    for seq, row in enumerate(rows, 1):
        data = revision(baseline, nonce, seq, cycle)
        folder = session/f'update-{seq}'
        record = read(folder/'build/revision.json')
        require(row['target'] == 'driver' and row['seq'] == seq and row['source'] == sha(data) and
                record['methods'] not in seen and record['module'] == row['module'] and
                (folder/'build/driver.c').read_bytes() == data, 'missing new executable implementation')
        seen.add(record['methods'])
        edit = read(work/f'edit-{seq}.json')
        ack = read(session/f'ack-{seq}.json')
        row.update(timing(edit, read(folder/'host.json'), ack, last, row['build_us']),
                   methods_sha256=record['methods'])
        if first is None:
            first = edit['begin']
        last = edit['returned']
        require(row['edit_us']+row['dispatch_us']+row['build_us']+row['exchange_us'] ==
                row['edit_to_ack_us'] and row['external'] >= 3 and
                row['done'] < row.get('middle_us', 0) < row['held_us'] and
                ('cycle_us' in row) == cycle, 'incomplete live execution or inconsistent time')
        row.update(ack_to_middle_us=row['middle_us']-row['done'],
                   ack_to_held_us=row['held_us']-row['done'],
                   held_to_switch_us=row['selected_us']+row['resident_us']-row['held_us'])
    close = read(session/f'ack-{ROUNDS+1}.json')
    require(last <= close['start'] and (work/'driver.c').read_bytes() == data, 'premature finish')
    stats = summary(rows)
    stats.update(cycle=cycle, first_edit_to_last_ack_us=ack['received']-first,
                 first_edit_to_last_return_us=last-first, last_return_to_close_ack_us=close['received']-last,
                 first_edit_to_close_ack_us=close['received']-first)
    for key in ('edit_us', 'dispatch_us', 'build_us', 'exchange_us', 'verify_us', 'insert_us',
                'commit_us', 'save_to_ack_us', 'edit_to_return_us', 'cycle_us'):
        if key in rows[0]:
            stats['median_'+key] = statistics.median(row[key] for row in rows)
    return stats


def export(folder, result):
    folder.mkdir(mode=0o700, parents=True)
    fields = ('seq', 'edit_us', 'dispatch_us', 'build_us', 'exchange_us', 'host_write_us',
              'verify_us', 'insert_us', 'commit_us', 'cycle_us', 'save_to_ack_us',
              'edit_to_ack_us', 'edit_to_return_us', 'resident_us', 'ack_to_middle_us',
              'ack_to_held_us', 'held_to_switch_us', 'page', 'held_page', 'calls', 'external',
              'source', 'module', 'methods_sha256')
    with (folder/'timings.csv').open('x', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(result['live_session'])
    write_json(folder/'summary.json', result['driver_benchmark'])


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('build', type=Path)
    p.add_argument('--capture', type=Path, required=True)
    p.add_argument('--kit', type=Path, required=True)
    p.add_argument('--owner', type=Path, required=True)
    a = p.parse_args()
    run(a.build, a.capture, a.kit, a.owner)
