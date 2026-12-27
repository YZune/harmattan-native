"""CPU accounting for known desktop tasks. All wire durations are microseconds."""
from collections import defaultdict
import re

from image import require

ROLES = ('home', 'xorg', 'bridge', 'sysuid', 'player', 'ime', 'calc', 'notes', 'clock',
         'calendar', 'dcp', 'contacts', 'gallery', 'guide', 'music', 'phone', 'messaging', 'camera', 'browser', 'search',
         'feeds', 'office', 'video', 'accounts')
HINTS = ('none', 'sleep', 'futex', 'poll', 'socket_pipe', 'fence')
STAGES = ('x_read_us', 'gpu_wait_us', 'scale_us', 'write_us')


def counter(fields, now):
    role, pid, tid, born, group, run, queue, slices, cpu, hint = fields
    require(0 <= role < len(ROLES) and 1 < pid < 2**22 and 1 < tid < 2**22 and
            0 <= born <= now + 1000000 and 0 <= run <= now + 1000000 and
            (0 <= group <= 8*(now+1000000) if pid == tid else group == -1) and
            ((queue, slices) == (-1, -1) or 0 <= queue <= now + 1000000 and slices > 0) and
            cpu in range(8) and hint in range(len(HINTS)), 'bad thread counters')
    return (ROLES[role], pid, tid, born), (group, run, queue, slices)


def interval(key, prev, cur, start, end):
    """Do not span gaps, PID reuse, regressing counters or a change of clock source."""
    role, pid, tid, born = key
    if prev is None or (prev[2] < 0) != (cur[2] < 0):
        return None
    span = end - start
    group, run, queue, slices = delta = [b-a for a, b in zip(prev, cur)]
    if min(delta) < 0 or run > span or group > 8*span:
        return None
    measured = cur[2] >= 0
    # Time waiting on the runqueue can be charged when the thread next
    # runs. Avoid claiming an exact breakdown across such a boundary.
    other = span - run - queue
    return dict(role=role, pid=pid, tid=tid, born_us=born, start_us=start, span_us=span,
                process_cpu_pct=round(100*group/span, 3) if pid == tid else None,
                thread_cpu_pct=round(100*run/span, 3), run_ms=run/1000,
                queue_ms=queue/1000 if measured else None,
                other_ms=other/1000 if measured and other >= 0 else None,
                slices=slices if measured else None, source='schedstat' if measured else 'stat')


class Threads:
    def __init__(self, *, retain=True):
        self.previous = {}
        self.rows = []
        self.retain = retain
        self.truncated = self.invalid = 0
        self.roles = set()

    def add(self, values, now, elapsed):
        require(len(values) % 10 == 1 and len(values) <= 641 and values[0] in (0, 1),
                'bad thread sample size')
        self.truncated += values[0]
        leaders, tids, current = {}, set(), {}
        peak = None
        for i in range(1, len(values), 10):
            raw = values[i:i+10]
            key, counters = counter(raw, now)
            role, pid, tid, _ = key
            if pid == tid:
                require(role not in leaders, 'duplicate thread leader')
                leaders[role] = pid
            require(tid not in tids and leaders.get(role) == pid, 'unknown or duplicate thread')
            tids.add(tid)
            current[key] = counters
            row = interval(key, self.previous.get(key), counters, now-elapsed, now)
            if row:
                self.roles.add(role)
                if self.retain:
                    self.rows.append(dict(**row, last_cpu=raw[-2], wait_hint=HINTS[raw[-1]]))
                if peak is None or row['thread_cpu_pct'] > peak['thread_cpu_pct']:
                    peak = row
            elif key in self.previous:
                self.invalid += 1
        self.previous = current
        return peak

    def check(self):
        require(set(ROLES[:3]) <= self.roles, 'missing display thread intervals')

    def summary(self):
        self.check()
        groups = defaultdict(list)
        for r in self.rows:
            groups[r['role'], r['pid'], r['tid'], r['born_us']].append(r)
        tasks = []
        for (role, pid, tid, born), records in groups.items():
            span = sum(r['span_us'] for r in records)
            queue = [r for r in records if r['queue_ms'] is not None]
            tasks.append(dict(role=role, pid=pid, tid=tid, born_us=born, observed_ms=span/1000,
                              mean_pct=round(100000*sum(r['run_ms'] for r in records)/span, 3),
                              peak_pct=max(r['thread_cpu_pct'] for r in records),
                              queue_ms=round(sum(r['queue_ms'] for r in queue), 3) if queue else None,
                              queue_observed_ms=sum(r['span_us'] for r in queue)/1000))
        return dict(tasks=sorted(tasks, key=lambda r: -r['mean_pct']),
                    truncated_samples=self.truncated, invalid_intervals=self.invalid)


def action_counters(meta, text, windows):
    """Join bridge readings to verified begin/first/end markers before any screenshot."""
    lines = [s for s in text.splitlines() if s.startswith(('TASK ', 'STAGES '))]
    if not (meta.get('threads') and meta.get('workload')):
        require(not lines, 'unexpected thread markers')
        return []
    expected = {r['start_us'] for r in windows} | {r['start_us']+r['span_us'] for r in windows}
    asynchronous = meta.get('frame_slots') == 2
    fields = STAGES + (('producer_block_us',) if asynchronous else ())
    samples, tasks, previous, last = {}, {}, [0]*len(fields), 0
    compact = None
    for line in lines:
        parts = line.split(' ')
        if parts[0] == 'TASK':
            # Older reports repeat the full timestamp on every row. Never
            # mix formats or carry the short form across a STAGES record.
            if compact is None:
                compact = parts[1].startswith('@')
            if compact and not tasks:
                require(parts[1].startswith('@'), 'missing thread snapshot time')
                parts[1] = parts[1][1:]
            elif compact:
                require(parts[1] == f'+{len(tasks)}', 'out-of-order thread marker')
                parts[1] = str(next(iter(tasks.values()))[0])
        require(len(line) < 279 and len(parts) == (9 if parts[0] == 'TASK' else 4 + len(fields)) and
                all(re.fullmatch(r'-1|0|[1-9][0-9]{0,17}', v) for v in parts[1:]),
                'malformed thread marker')
        now, *values = map(int, parts[1:])
        require(now in expected and now not in samples and (not samples or now > next(reversed(samples))),
                'unpaired thread marker')
        if parts[0] == 'TASK':
            role, pid, *rest = values
            key, counters = counter([role, pid, pid, *rest, 0, 0], now)
            require(all(k[0] != key[0] and k[1] != pid for k in tasks), 'duplicate task marker')
            tasks[key] = (now, counters)
        else:
            count, *stages, cost = values
            read, wait, scale, write, *block = (v-p for p, v in zip(previous, stages))
            # In a two-slot build X reads and preparation run on the producer,
            # while fence waits and writes run serially on the consumer.
            span = now-last
            bounded = (read+scale+write <= span if not asynchronous else
                       block[0] >= 0 and read+scale-wait+block[0] <= span and wait+write <= span)
            require(count == len(tasks) and all(v[0] == now for v in tasks.values()) and
                    set(ROLES[:3]) <= {k[0] for k in tasks} and 0 <= cost < 1000000 and
                    min(read, write) >= 0 and 0 <= wait <= scale and bounded,
                    'inconsistent thread or stage counters')
            samples[now] = ({k: v[1] for k, v in tasks.items()}, stages, cost)
            previous, tasks, last = stages, {}, now
    require(not tasks and samples.keys() == expected, 'missing thread markers')
    rows = []
    for w in windows:
        start = w['start_us']
        end = start+w['span_us']
        before, s0, cost0 = samples[start]
        after, s1, cost1 = samples[end]
        w.update(zip(fields, (b-a for a, b in zip(s0, s1))))
        w.update(begin_read_us=cost0, end_read_us=cost1)
        for key, counters in after.items():
            prev = before.get(key)
            # If a newly launched task is known to have been born inside
            # the window, its lifetime counters cover only that window.
            created = prev is None and start <= key[3] <= end
            if created:
                prev = (0, 0, 0, 0) if counters[2] >= 0 else (0, 0, -1, -1)
            row = interval(key, prev, counters, start, end)
            if key[0] in ROLES[:3]:
                require(row and not created, 'discontinuous display thread counters')
            if row:
                rows.append(dict(label=w['label'], point=w['point'], created=created, **row))
    return rows
