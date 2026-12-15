"""Index an isolated UI replay, including incomplete captures. Only verify.py accepts a run."""
import argparse
from collections import Counter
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
}
KINDS = list(FIELDS)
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


def check(session, text, *, retain=None):
    raw = read(session)
    events = decode(raw)
    require(events and events[0]['seq'] == 1 and
            re.findall(r'^UI_TRACE .+$', text, re.M) ==
            [f'UI_TRACE v=1 count={len(events)} hash={checksum(raw)}'], 'incomplete UI trace receipt')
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
    require(all(e['us'] and e['serial'] and
                (not i or (swaps[i-1]['us'] <= e['us'] and swaps[i-1]['serial'] < e['serial']))
                for i, e in enumerate(swaps)), 'invalid compositor sequence')
    require([(e['index'], e['hash']) for e in events if e['kind'] == 'image'] ==
            [(int(i), int(digest, 16)) for i, _, _, _, digest in SHOTS.findall(text)],
            'trace image mismatch')
    if retain is not None:
        retain.extend(events)
    return dict(counts)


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
        events = info['events'] = decode(read(session))
        info['counts'] = Counter(e['kind'] for e in events)
        last = {}
        for event in events:
            # Correlate matching samples without assuming a 1:1 swap-to-flip path.
            if event['kind'] == 'swap':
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
        check(session, text)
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
