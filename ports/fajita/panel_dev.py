#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read-only panel development report and image checks."""
import re

from image import require

FIELDS = ('id', 'start', 'end', 'first', 'last', 'prepare', 'enable', 'disable', 'unprepare',
          'modes', 'brightness', 'external', 'failed', 'level')

TABLES = (b'struct drm_panel_funcs samsung_s6e3fc2x01_panel_funcs',
          b'struct backlight_ops s6e3fc2x01_panel_bl_ops')


def link_tables(body):
    for field in TABLES:
        table = 'const '+field.decode()
        require(body.count('static '+table) == 1, 'unexpected panel operations')
        body = body.replace('static '+table, table)
    return body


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
    raise SystemExit('panel_dev.py: the legacy 6.16.7 panel development build is retired; '
                     'use build_linux739.py for the 7.3.9 kernel bundle')
