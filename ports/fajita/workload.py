"""Counter windows bounded by the actual offline replay, on the device clock."""
import re

from image import require
from performance import load, percent

DESKTOP = ('unlocked book_intro contact_resume faces picture next guide scrolled after_pan '
           'switcher switch_to_contacts').split()
APPS = ('unlocked early zero clock notes candidates calendar_intro fast_resume switcher '
        'web camera music playing advanced paused resumed').split()
GLIDES = {'unlocked', 'early', 'after_pan'}


def interval(label, point, start, stop):
    begin, frames, checks, client, ns, total, available, *old = start
    end, new_frames, new_checks, new_client, new_ns, new_total, new_available, *new = stop
    span = end - begin
    deltas = [load(old[i:i+3], new[i:i+3]) for i in range(0, 24, 3)]
    valid = [d for d in deltas if d]
    gpu = None
    if client >= 0 and client == new_client and 0 <= new_ns - ns <= span * 1000:
        gpu = round((new_ns - ns) / (10 * span), 6)

    def used(size, free):
        return round((size - free) / 1024, 2) if min(size, free) >= 0 else None

    row = dict(label=label, point=point, start_us=begin, span_us=span, updates=new_frames-frames,
               readbacks=new_checks-checks, cpu_count=len(valid), cpu_pct=percent(valid),
               bridge_gpu_pct=gpu, start_mib=used(total, available), end_mib=used(new_total, new_available))
    for i, delta in enumerate(deltas):
        row[f'cpu{i}_pct'] = percent([delta]) if delta else None
    return row


def checked(meta, text, updates):
    if not meta.get('workload'):
        require(not re.search(r'^WORKLOAD', text, re.M), 'unexpected workload data')
        return []
    expected = APPS if meta.get('apps_check') else DESKTOP
    rows = []
    index = 0
    previous = (0, 0, 0)
    last = None
    for line in text.splitlines():
        if line.startswith('UI_TEST image=') and last:
            require(last == 'end' and f' label={expected[index]} ' in line,
                    'workload crosses a screenshot or has the wrong outcome')
            index += 1
            last = None
        if not line.startswith('WORKLOAD'):
            continue
        fields = line.split(' ')
        require(len(line) < 279 and len(fields) == 34 and fields[0] == 'WORKLOAD' and
                all(re.fullmatch(r'-1|0|[1-9][0-9]{0,17}', v) for v in fields[3:]),
                'malformed workload counters')
        label, point = fields[1:3]
        require(index < len(expected) and expected[index] == label and
                ((last is None and point == 'begin') or
                 (last == 'begin' and point == 'first' and label not in GLIDES) or
                 (last in ('begin', 'first') and point == 'end')), 'wrong workload order')
        data = list(map(int, fields[3:]))
        now, frames, checks, client, ns, total, available, *ticks = data
        require(previous[0] < now <= (meta['hardware']['seconds'] + 75) * 1000000 and
                previous[1] <= frames <= updates and previous[2] <= checks <= updates and
                ((client, ns) == (-1, -1) or client >= 0 and ns > 0) and
                (total == -1 or 0 < total <= 16*1024**2) and
                available <= (total if total >= 0 else 16*1024**2) and
                all(min(ticks[i:i+3]) >= 0 or ticks[i:i+3] == [-1]*3 for i in range(0, 24, 3)),
                'inconsistent workload counters')
        if point == 'begin':
            start = data
        else:
            row = interval(label, point, start, data)
            require(point != 'first' or row['span_us'] >= 999000, 'early workload checkpoint')
            require(point != 'end' or label in GLIDES or last == 'first' or row['span_us'] < 1010000,
                    'missing workload checkpoint')
            rows.append(row)
        previous = data[:3]
        last = point
    require(last is None and index == len(expected), 'incomplete workload evidence')
    return rows
