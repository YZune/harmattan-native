"""Index an isolated UI replay, including incomplete captures. Only verify.py accepts a run."""
import argparse
from collections import Counter
from itertools import pairwise
import json
from pathlib import Path
import re
import struct

from image import require

ROW = struct.Struct('<6I')
CAP = 16384
LIMIT = 4 + CAP * ROW.size
FIELDS = {
    'swap': ('serial', 'grid', 'sum'),
    'page': ('update', 'read_us', 'grid'),
    'map': ('window',), 'unmap': ('window',), 'destroy': ('window',),
    'front': ('window', 'role', 'previous'),
    'step': ('step', 'action', 'window'),
    'image': ('index', 'update', 'hash'),
    'finish': ('status', 'update', 'errors'),
    'source': ('started_us', 'x_begin_us', 'scaling_us'),
    'submit': ('published_us', 'claimed_us', 'fence_us'),
    'flip': ('request_us', 'update', 'checked'),
}
KINDS = list(FIELDS)
SCANOUT = ('source', 'submit', 'flip')
COSTS = ('prepare', 'pace', 'x_read', 'process', 'submit', 'publish',
         'queue', 'fence', 'compare', 'copy', 'flip')
SHOTS = re.compile(r'^UI_TEST image=(\d+) label=(\S+) front=(\S+) window=([0-9a-f]+) '
                   r'lock=[0-9a-f]+ phase=\d+ hash=([0-9a-f]{8})$', re.M)


def checksum(data):
    value = 2166136261
    for byte in data:
        value = (value ^ byte) * 16777619 & 0xffffffff
    return f'{value:08x}'


def decode(data):
    require(4 <= len(data) <= LIMIT, 'invalid UI trace size')
    count, = struct.unpack_from('<I', data)
    require(len(data) == 4+min(CAP, count)*ROW.size, 'truncated UI trace')
    events = []
    # A wrapped trace keeps the most recent complete rows in observation order.
    # Swap, X read and KMS completion times come from different threads.
    for i in range(max(0, count-CAP), count):
        seq, kind, us, *values = ROW.unpack_from(data, 4+(i % CAP)*ROW.size)
        require(seq == i+1 and 1 <= kind <= len(KINDS), 'invalid UI trace sequence')
        name = KINDS[kind-1]
        events.append(dict(seq=seq, kind=name, us=us, **dict(zip(FIELDS[name], values))))
    return events


def read(session):
    with (session/'trace.bin').open('rb') as stream:
        return stream.read(LIMIT+1)


def p95(values):
    return sorted(values)[(len(values)*95-1)//100] if values else 0


def scanout(events, text):
    """Reconstruct GLIDE jobs in completion order. X reads can overlap the previous flip."""
    timed = []
    pages = []
    for i, event in enumerate(events):
        if event['kind'] in SCANOUT:
            offset = i - SCANOUT.index(event['kind'])
            require(offset >= 0 and tuple(e['kind'] for e in events[offset:offset+4]) == (*SCANOUT, 'page'),
                    'incomplete scanout group')
        if event['kind'] != 'page':
            continue
        pages.append(event)
        if not i or events[i-1]['kind'] != 'flip':
            continue
        source, submit, flip = events[i-3:i]
        stamps = [source['us'], source['started_us'], source['x_begin_us'], event['read_us'],
                  source['scaling_us'], submit['us'], submit['published_us'], submit['claimed_us'],
                  submit['claimed_us'] + submit['fence_us'], flip['us'], flip['request_us'], event['us']]
        require(stamps[0] and stamps == sorted(stamps) and flip['update'] == event['update'] and
                flip['checked'] in (0, 1) and
                (len(pages) < 2 or submit['claimed_us'] >= pages[-2]['us'] and
                 source['us'] >= pages[-2]['read_us']) and
                (len(pages) < 3 or source['started_us'] >= pages[-3]['us']),
                'invalid scanout order')
        event['stages_us'] = dict(zip(COSTS, (b-a for a, b in pairwise(stamps)), strict=True))
        if not flip['checked']:
            event['age_us'] = event['us'] - source['started_us']
            event['overlap'] = len(pages) >= 2 and source['started_us'] < pages[-2]['us']
        timed.append((event, source['us'], submit['published_us']))

    reports = re.findall(r'^(?:GPU motion=(\w+)|WM raster_scroll) frames=(\d+) (?:doubled=\d+ )?'
                         r'span_us=(\d+) p95_ms=(\d+) over_25ms=(\d+)\b', text, re.M)
    labels = [name or 'settings' for name, *_ in reports]
    require(labels in (['lock', 'home'], ['lock', 'home', 'settings']), 'unexpected scanout windows')
    summary = {}
    offset = 0
    for name, (_, n, span, high, slow) in zip(labels, reports, strict=True):
        jobs = timed[offset:offset+int(n)]
        frames = [page for page, _, _ in jobs]
        offset += int(n)
        require(len(frames) == int(n) >= 2 and
                frames[-1]['update'] - frames[0]['update'] == len(frames)-1, 'missing timed page')
        for (a, _, published), (b, acquire, _) in pairwise(jobs):
            b['gap_us'] = b['us'] - a['us']
            b['read_gap_us'] = b['read_us'] - a['read_us']
            # Time outside the two changed jobs includes polling, scheduling
            # and any intervening reads which found no new pixels.
            b['between_jobs_us'] = acquire - published
            require(b['between_jobs_us'] >= 0, 'overlapping producer jobs')
        gaps = [f['gap_us'] for f in frames[1:]]
        require(sum(gaps) == int(span) and sum(g > 25000 for g in gaps) == int(slow) and
                min(100, (p95(gaps)+999)//1000) == int(high), 'scanout cadence mismatch')
        for page in frames:
            page['glide'] = name
        summary[name] = dict(frames=len(frames), over_25ms=int(slow),
                             early_over_25ms=sum(g > 25000 for g in gaps[:9]),
                             both_over_25ms=sum(f['gap_us'] > 25000 and f['read_gap_us'] > 25000
                                                for f in frames[1:]),
                             p95_us={key: p95([f['stages_us'][key] for f in frames]) for key in COSTS})
    require(offset == len(timed), 'unexpected timed page')
    return summary


def check_timing(events, timing):
    """Match the per-job data to the producer's independent GLIDE counters."""
    for name, motion in timing['motion'].items():
        frames = [e for e in events if e.get('glide') == name]
        stages = [f['stages_us'] for f in frames]
        live = [f for f in frames if 'age_us' in f]
        ages = [f['age_us'] for f in live]
        queue = timing['queue'][name]
        require(len(frames) == motion['frames'] and
                sum(s['submit']+s['fence'] for s in stages) == motion['scale_us'] and
                sum(s['copy']+s['flip'] for s in stages) == motion['write_us'] and
                sum(s['fence'] for s in stages) == queue['wait_us'] and
                len(live) == queue['live'] and sum(f['overlap'] for f in live) == queue['overlap'] and
                sum(ages) == queue['age_us'] and min(100, (p95(ages)+999)//1000) == queue['p95_ms'],
                'per-frame scanout counters disagree with '+name)


def validate(raw, events, text, version, *, restart=None):
    require(version in (1, 2) and events and events[0]['seq'] == 1 and
            re.findall(r'^UI_TRACE .+$', text, re.M) ==
            [f'UI_TRACE v={version} count={len(events)} hash={checksum(raw)}'], 'incomplete UI trace receipt')
    counts = Counter(e['kind'] for e in events)
    require(all(counts[k] for k in ('map', 'unmap', 'front', 'swap', 'step', 'image')) and
            counts['finish'] == 1 and events[-1] == dict(seq=len(events), kind='finish', us=events[-1]['us'],
                                                        status=0, update=counts['page'], errors=0) and
            re.findall(r'^END status=0 updates=(\d+) ', text, re.M) == [str(counts['page'])],
            'incomplete UI trace')
    pages = [e for e in events if e['kind'] == 'page']
    require(pages and all(e['update'] == i+1 and 0 < e['read_us'] <= e['us'] and
                          (not i or pages[i-1]['us'] <= e['us']) for i, e in enumerate(pages)),
            'invalid X read or page completion')
    swaps = [e for e in events if e['kind'] == 'swap']
    require(all(e['us'] and e['serial'] for e in swaps) and
            all(a['us'] <= b['us'] for a, b in pairwise(swaps)), 'invalid swap timestamp or serial')
    if restart is None:
        require(all(a['serial'] < b['serial'] for a, b in pairwise(swaps)), 'invalid compositor sequence')
    else:
        # egl-window.c owns a process-local serial. The new process must
        # start at one, before the first replay step. Check both streams
        # against their independent worker logs without renumbering the ring.
        first = next(e['seq'] for e in events if e['kind'] == 'step')
        resets = [i for i, e in enumerate(swaps) if i and e['serial'] == 1]
        require(len(resets) == 1 and swaps[resets[0]]['seq'] < first and
                swaps[resets[0]-1]['serial'] >= restart['before_restart']['swaps_at_least'] and
                swaps[-1]['serial'] >= restart['swaps_at_least'] and
                all(b['serial'] == a['serial']+1 or b is swaps[resets[0]] for a, b in pairwise(swaps)),
                'invalid compositor restart sequence')
    require([(e['index'], e['hash']) for e in events if e['kind'] == 'image'] ==
            [(int(i), int(digest, 16)) for i, _, _, _, digest in SHOTS.findall(text)],
            'trace image mismatch')
    if version == 2:
        summary = scanout(events, text)
    else:
        require(not any(counts[k] for k in SCANOUT), 'unexpected scanout group')
        summary = {}
    return dict(counts), summary


def check(session, text, *, version=1, retain=None, restart=None):
    raw = read(session)
    events = decode(raw)
    counts, _ = validate(raw, events, text, version, restart=restart)
    if retain is not None:
        retain.extend(events)
    return counts


def phone_handoff(events, xid, *, desktop=False, home=None):
    """Only the second swipe may unmap Phone. Require the original window on reopen."""
    # ui_check.h inserts VOLUME_KEY before LAUNCH and MINIMIZE in Desktop.
    launch, minimize = (7, 8) if desktop else (6, 7)
    actions = [e for e in events if e['kind'] == 'step' and e['action'] == minimize and e['window'] == xid]
    changes = [e for e in events if e['kind'] in ('map', 'unmap', 'destroy') and e['window'] == xid]
    require(xid and len(actions) == 3 and [e['kind'] for e in changes] == ['map', 'unmap', 'map'],
            'missing Phone close or window replaced')
    first, close, last = actions
    mapped, hidden, reopened = changes
    opens = [e for e in events if e['kind'] == 'step' and close['seq'] < e['seq'] < last['seq']]
    require(len(opens) == 1 and opens[0]['action'] == launch and
            mapped['seq'] < first['seq'] < close['seq'] < hidden['seq'] < opens[0]['seq'] <
            reopened['seq'] < last['seq'], 'wrong Phone close and reopen order')
    if home is not None:
        require(opens[0]['window'] == home and
                close['us'] < hidden['us'] < opens[0]['us'] < reopened['us'] < last['us'],
                'wrong Phone reopen window or timestamps')
    return close, hidden


def index(session):
    text = (session/'report.txt').read_text(errors='replace')
    info = dict(processes=[], faults=[], images=[], events=[])
    for line in text.splitlines():
        if line.startswith(('PROCESS ', 'OWNER ', 'BOOSTED ', 'WM start=', 'X pid=', 'EXIT ')):
            info['processes'].append(line)
        if line.startswith(('UI_TEST failed=', 'Early return:', 'Frame readback failed',
                            'Failed to initialize panel')) or re.match(r'EXIT \S+=(?!0$)', line):
            info['faults'].append(line)
    for i, label, front, window, digest in SHOTS.findall(text):
        info['images'].append(dict(index=int(i), label=label, front=front, window=window,
                                   hash=digest, frame=f'frame-{int(i):02}.png'))
    if not (session/'trace.bin').is_file():
        info['faults'].append('no ring captured')
        return info
    try:
        raw = read(session)
        events = info['events'] = decode(raw)
        info['counts'] = Counter(e['kind'] for e in events)
        last = {}
        restart = None
        if 'REJOIN ready=1' in text:
            # Diagnostic indexing only. verify.py separately checks the paired
            # manifest and the complete Upstart ownership changes.
            import compositor
            restart = compositor.check_runtime(text, True, recovery=True)
        for event in events:
            # Correlate matching samples without assuming a 1:1 swap-to-flip path.
            if event['kind'] == 'swap':
                if restart and event['serial'] == 1:
                    last.clear()
                last[event['grid']] = event
            elif event['kind'] == 'page':
                swap = last.get(event['grid']) if event['grid'] else None
                if swap and swap['us'] <= event['read_us']:
                    event['same_grid_serial'] = swap['serial']
                    event['swap_to_read_us'] = event['read_us'] - swap['us']
                event['read_to_page_us'] = event['us'] - event['read_us']
            elif event['kind'] == 'image' and event['index'] < len(info['images']):
                image = info['images'][event['index']]
                if image['index'] == event['index']:
                    image.update(us=event['us'], update=event['update'])
        version = 2 if re.search(r'^UI_TRACE v=2 ', text, re.M) else 1
        _, summary = validate(raw, events, text, version, restart=restart)
        if summary:
            info['scanout'] = summary
    except ValueError as error:
        info['faults'].append(str(error))
    return info


def save(session):
    with (session/'trace.json').open('x') as stream:
        json.dump(index(session), stream, separators=(',', ':'))
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--label', help='show the interval ending at this screenshot')
    args = parser.parse_args()
    info = index(args.capture)
    for item in info['faults'] + info['processes']:
        print(item)
    for image in info['images']:
        print(image)
    print(info.get('counts', {}))
    for name, sample in info.get('scanout', {}).items():
        print(name, sample)
    if args.label:
        begin = 0
        for image in info['images']:
            end = image.get('us', 0)
            if image['label'] == args.label and end:
                for row in sorted(info['events'], key=lambda e: e['us']):
                    if begin < row['us'] <= end:
                        print(row)
                return
            begin = end
        parser.error('no timed screenshot with this label')


if __name__ == '__main__':
    main()
