# SPDX-License-Identifier: GPL-2.0-only
"""Reconcile the resident's kernel clock with PID 1, provider and KMS records."""
import re

from image import require


def desktop(text, opened, revisions):
    """Only timing and page numbers leave the interactive desktop."""
    end = re.findall(r'^DRIVER_END us=(\d+)$', text, re.M)
    reports = list(re.finditer(r'^DRIVER_PAGE (.*)$', text, re.M))
    require(text.count('DRIVER_DESK paired=1\n') == len(end) == 1 and
            1 <= revisions <= 8 and len(reports) == 2*revisions+1 and
            text.index('DCS phase=settled ') < text.index('LIVE opened=desk '),
            'unpaired interactive driver records')
    total = re.findall(r'^END status=0 updates=(\d+) ', text, re.M)
    require(len(total) == 1, 'missing desktop completion')
    pages = {}
    for line in reports:
        m = re.fullmatch(r'page=(\d+) read=(\d+) done=(\d+) clock=([01])', line[1])
        require(m, 'malformed desktop page')
        n, begin, completed, clock = map(int, m.groups())
        transitions = re.findall(r'^(?:STANDBY visible=([01])|LOCK visible=[01] .*)$', text[:line.start()], re.M)
        require(clock == int(bool(transitions) and transitions[-1] == '1'), 'wrong clock check mode')
        require(max(pages, default=0) < n <= int(total[0]) and opened <= begin < completed < int(end[0]),
                'bad interactive page order')
        pages[n] = dict(read_us=begin, us=completed, standby=bool(clock))
        opened = completed
    return pages, int(end[0])


def check(text, history, rows, finish, events, restart=False, desk=False):
    lines = iter(re.findall(r'^DRIVER_REV (.*)$', text, re.M))
    pages = events if desk else {i: e for i, e in enumerate((v for v in events if v['kind'] == 'page'), 1)}
    levels = iter(map(int, re.findall(r'^DCS phase=driver .* level=(\d+)$', text, re.M))) if desk else None
    require(history and [r['id'] for r in history] == [0, *range(1, len(rows)+1), 0],
            'missing panel activation or rollback')

    def take(pattern):
        m = re.fullmatch(pattern, next(lines, ''))
        require(m, 'missing driver handoff')
        return tuple(map(int, m.groups()))

    def proof(label, index, lower, upper):
        if index:
            vals = take(rf'{label}={index} page=(\d+) us=(\d+) proof={index},(\d+),(\d+),(\d+),(\d+),0,(\d+),(\d+)')
            page, time, first, last, count, external, level, middle = vals
        else:
            page, time = take(r'accepted=0 page=(\d+) us=(\d+)')
        require(page in pages, 'missing independent page')
        expected = next(levels, None) if desk else 384
        require(expected in (128, 256, 384, 512, 640) and (not index or expected == level),
                'driver and panel brightness differ')
        e = pages.pop(page)
        require(lower <= e['read_us'] <= e['us'] <= time <= upper, 'driver readback outside activation')
        if not index:
            return time
        a = history[index]
        require(a['first'] <= first <= last <= a['last'] and
                lower <= last <= e['read_us'] and 0 < external <= count <= a['brightness'] and
                external <= a['external'] and (not middle or first+250000 <= middle <= last), 'missing live backlight callback')
        row = rows[index-1]
        if desk:
            row[label+'_standby'] = e['standby']
        if label == 'accepted':
            row.update(first_us=first, first_count=count, calls_at_ack=external, page=page)
        else:
            require(first == row['first_us'] and count > row['first_count'] and
                    external > row['calls_at_ack'] and page > row['page'] and
                    row['done'] < last, 'version did not survive its receipt')
            require(a['level'] == level and count == a['brightness'] and external == a['external'],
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
    if desk:
        require(not pages and next(levels, None) is None, 'unexpected interactive samples')
    require(next(lines, None) is None and not re.search(r'^(?:MODULE|BACKLIGHT) ', text, re.M),
            'unexpected driver record')
