# SPDX-License-Identifier: GPL-2.0-only
"""Reconcile the resident's kernel clock with PID 1, provider and KMS records."""
import re

from image import require


def check(text, history, rows, finish, events, restart=False):
    lines = iter(re.findall(r'^DRIVER_REV (.*)$', text, re.M))
    pages = [e for e in events if e['kind'] == 'page']
    require(history and [r['id'] for r in history] == [0, *range(1, len(rows)+1), 0],
            'missing panel activation or rollback')

    def take(pattern):
        m = re.fullmatch(pattern, next(lines, ''))
        require(m, 'missing driver handoff')
        return tuple(map(int, m.groups()))

    def proof(label, index, lower, upper):
        if index:
            vals = take(rf'{label}={index} page=(\d+) us=(\d+) proof={index},(\d+),(\d+),(\d+),(\d+),0,384,(\d+)')
            page, time, first, last, count, external, middle = vals
        else:
            page, time = take(r'accepted=0 page=(\d+) us=(\d+)')
        require(0 < page <= len(pages), 'missing independent page')
        e = pages[page-1]
        require(lower <= e['read_us'] <= e['us'] <= time <= upper, 'driver readback outside activation')
        if not index:
            return time
        a = history[index]
        require(a['first'] <= first <= last <= a['last'] and
                lower <= last <= e['read_us'] and 0 < external <= count <= a['brightness'] and
                external <= a['external'] and (not middle or first+250000 <= middle <= last), 'missing live backlight callback')
        row = rows[index-1]
        if label == 'accepted':
            row.update(first_us=first, first_count=count, calls_at_ack=external, page=page)
        else:
            require(first == row['first_us'] and count > row['first_count'] and
                    external > row['calls_at_ack'] and page > row['page'] and
                    row['done'] < last, 'version did not survive its receipt')
            require(a['level'] == 384 and count == a['brightness'] and external == a['external'],
                    'unaccounted callback after last check')
            if middle and middle < lower:
                require(row['done'] < middle and first+250000 <= middle and external >= 3,
                        'invalid intermediate callback')
                row['middle_us'] = middle
            row.update(held_us=last, held_count=count, held_page=page, resident_us=a['end']-a['start'],
                       calls=a['brightness'], external=a['external'])
        return time

    for i, row in enumerate([*rows, finish], 1):
        n = i if i <= len(rows) else 0
        old, new = history[i-1:i+1]
        loaded, = take(rf'loaded={n} prior={i-1} us=(\d+)')
        require(row['verified'] <= loaded <= old['end'] == new['start'], 'bad panel staging time')
        if i > 1:
            proof('held', i-1, loaded, old['end'])
        selected, = take(rf'selected={n} us=(\d+)')
        require(new['start'] <= selected <= row['done'], 'bad panel selection time')
        ready = selected
        cycle = int(restart and bool(n))
        require(all(new[op] == cycle for op in ('prepare', 'enable', 'disable', 'unprepare', 'modes')),
                'unexpected panel lifecycle')
        if cycle:
            start, ready = take(rf'cycle={n} start=(\d+) end=(\d+)')
            require(selected <= start <= new['first'] < ready <= row['done'] and
                    260000 <= ready-start <= 3000000, 'invalid driver restart')
            row.update(cycle_us=ready-start)
        accepted = proof('accepted', n, ready, row['done'])
        retired, = take(rf'retired={i-1} current={n} us=(\d+)')
        require(accepted <= retired <= row['done'], 'unconfirmed panel retirement')
        if n:
            require(row['seq'] == i and row['target'] == 'driver', 'different source target')
            row.update(insert_us=loaded-row['verified'], selected_us=new['start'],
                       commit_us=row['done']-new['start'])
    require(next(lines, None) is None and not re.search(r'^(?:MODULE|BACKLIGHT) ', text, re.M),
            'unexpected driver record')
