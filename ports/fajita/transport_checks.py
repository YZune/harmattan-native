# SPDX-License-Identifier: GPL-2.0-only
"""Check the bound driver, revision lifetimes and independent KMS observations."""
import re

from image import require


def check(text, rows, finish, events, target):
    loads = re.findall(r'^module /fajita_amp\.ko (.*)$', text, re.M)
    require(loads == (['loaded'] if target == 'speaker' else []), 'wrong speaker status driver')
    if target == 'speaker':
        require(text.index('UI_TEST image=6 label=raised ') < text.index('module /fajita_amp.ko ') <
                text.index('LIVE opened=speaker '), 'wrong speaker status startup order')
    pages = [e for e in events if e['kind'] == 'page']
    lines = iter(re.findall(r'^TRANSPORT (.*)$', text, re.M))
    require(rows and not re.search(r'^(?:MODULE|BACKLIGHT|DRIVER_REV) ', text, re.M), 'mixed revision types')

    def take(pattern):
        m = re.fullmatch(pattern, next(lines, ''))
        require(m, 'missing transport handoff')
        return tuple(map(int, m.groups()))

    def sample(label, index, epoch, minimum, maximum):
        page, stamp, since, last, calls = take(
            rf'{label}={index} page=(\d+) us=(\d+) proof={index},{epoch},(\d+),(\d+),(\d+),0')
        require(0 < since <= last and calls > 0 and minimum <= last <= stamp <= maximum,
                'bad hardware observation')
        if label in ('accepted', 'held'):
            require(1 <= page <= len(pages) and
                    minimum <= pages[page-1]['read_us'] <= pages[page-1]['us'] <= last,
                    'missing verified page for driver read')
        else:
            require(not page, 'unexpected page')
        return since, last, calls, page, stamp

    for seq, current in enumerate([*rows, finish], 1):
        old = seq-1
        new = seq if seq <= len(rows) else 0
        earliest = current['verified']
        if not old:
            *_, earliest = sample('original', 0, 0, earliest, current['done'])
        loaded, = take(rf'loaded={new} prior={old} us=(\d+)')
        require(earliest <= loaded <= current['done'], 'wrong insertion time')
        if old:
            prior = rows[old-1]
            start, last, calls, page, held = sample('held', old, old, loaded, current['done'])
            require(prior['selected_us'] == start and prior['done'] < last and
                    calls > prior['calls'] and page > prior['page'], 'revision did not survive acknowledgement')
            prior.update(held_us=last, held_page=page, held_calls=calls)
        selected, = take(rf'selected={new} us=(\d+)')
        start, first, count, _, observed = sample('begin', new, seq, selected, current['done'])
        require((held if old else loaded) <= start <= selected, 'early activation')
        if old:
            prior['resident_us'] = start-prior['selected_us']
        since, last, calls, page, accepted = sample('accepted', new, seq, observed, current['done'])
        retired, = take(rf'retired={old} current={new} us=(\d+)')
        require(since == start and calls > count and first < last and
                (not old or page > prior['held_page']) and accepted <= retired <= current['done'],
                'incomplete transport confirmation')
        if new:
            require(current['target'] == target and current['seq'] == seq, 'unexpected driver target')
            current.update(calls=calls, selected_us=start, page=page, first_us=first, last_us=last)
    require(next(lines, None) is None, 'extra driver records')
