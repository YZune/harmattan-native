#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Historical offline checks for the eight-edit driver benchmark. No device commands."""
import csv
from pathlib import Path
import statistics

import driver_update
from image import require, sha
from live_benchmark import ROUNDS, summary, timing
from live_session import write_json
from live_update import read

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
    raise SystemExit('driver_benchmark.py: live submission is retired; '
                     'use verify.py --driver-report for offline historical validation')
