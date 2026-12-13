"""Numeric samples from the paired 6T desktop. No device access or third-party dependencies."""
import csv
import json
import re
import zlib

from image import require
from thread_metrics import Threads

ROLES = ('home', 'xvfb', 'bridge', 'sysuid')
LIMIT = 4096
MARK = b'---PERF '
STATES = ('unlocked', 'locked', 'dim_clock')


def load(before, after):
    """Return the busy and total tick deltas for one continuously observed CPU."""
    if before is None or -1 in before[:3] or -1 in after[:3]:
        return None
    delta = [new - old for old, new in zip(before[:3], after[:3])]
    if min(delta) < 0 or not sum(delta):
        return None
    return delta[0], sum(delta)


def percent(deltas):
    if not deltas:
        return None
    return round(100 * sum(d[0] for d in deltas) / sum(d[1] for d in deltas), 2)


def describe(row):
    def val(key, unit):
        return '—' if row[key] is None else str(row[key])+unit
    return (f"CPU {val('cpu_pct', '%')}  ·  GPU (xbridge) {val('bridge_gpu_pct', '%')}  ·  "
            f"RAM {val('used_mib', ' MiB')}  ·  BAT {val('battery_mw', ' mW')}  ·  {val('battery_c', ' °C')}")


def metric(rows, key):
    duration = key.endswith('_pct') and key != 'battery_pct'
    pairs = [(r[key], r['interval_ms'] if duration else 1) for r in rows if r[key] is not None]
    if not pairs:
        return None
    values, weights = zip(*pairs)
    stats = dict(count=len(pairs), min=min(values), max=max(values),
                 mean=round(sum(v*w for v, w in pairs) / sum(weights), 6))
    if duration:
        stats['observed_ms'] = sum(weights)
    return stats


class Samples:
    """Use the same decoder for live readings and independent offline validation."""
    def __init__(self, run_id, utc, seconds, *, threads=False, retain=True):
        self.version = 2 if threads else 1
        self.threads = Threads(retain=retain) if threads else None
        self.peak = None
        self.prefix = f'---PERF v{self.version} {run_id} {utc} '.encode('ascii')
        self.seconds = seconds
        self.crc = 0
        self.rows = []
        self.previous = None

    def add(self, line):
        require(len(line) < (LIMIT if self.threads else 1024) and
                line.startswith(self.prefix) and line.endswith(b'\n'),
                'wrong performance sample identity or framing')
        fields = line[len(self.prefix):-1].split(b' ')
        require((len(fields) >= 53 if self.threads else len(fields) == 51) and
                all(re.fullmatch(rb'-?(0|[1-9][0-9]{0,17})', v) for v in fields),
                'malformed performance sample')
        seq, now, *values = map(int, fields)
        cores = [tuple(values[i:i+4]) for i in range(0, 32, 4)]
        client, ns, hz, total, available, *rss = values[32:41]
        power_ms, level, uv, ua, temp, charging = values[41:47]
        screen, read_ms = values[47:49]
        require(screen in (-1, 0, 1, 2) and 0 <= read_ms <= self.seconds*1000, 'bad sampler state')
        require(seq == len(self.rows) + 1 <= self.seconds + 15 and 0 < now <= (self.seconds + 75)*1000,
                'missing or out-of-order performance sample')
        require(all((min(c[:3]) >= 0 or c[:3] == (-1, -1, -1)) and
                    (c[3] == -1 or 0 < c[3] < 10000000) for c in cores), 'bad CPU counters')
        require(((client, ns) == (-1, -1) or client >= 0 and ns > 0) and
                (hz == -1 or 0 < hz < 3000000000), 'bad GPU reading')
        require((total == -1 or 0 < total <= 16*1024**2) and
                all(v == -1 or 0 <= v <= (total if total > 0 else 16*1024**2)
                    for v in (available, *rss)), 'bad memory reading')
        require(0 < power_ms <= now and 9 <= level <= 100 and 3500000 <= uv <= 4500000 and
                -2**31 <= ua < 2**31 and 50 <= temp < 420 and charging in (0, 1), 'bad battery reading')
        if self.previous:
            old_ms, old_cores, old_client, old_ns, power = self.previous
            require(now - old_ms >= 1000 and (power_ms > power[0] or power == values[41:47]),
                    'non-monotonic device or battery sample')
        else:
            old_ms, old_cores, old_client, old_ns = now, [None]*8, -1, -1
        elapsed = now - old_ms
        deltas = [load(a, b) for a, b in zip(old_cores, cores)]
        valid = [v for v in deltas if v]
        gpu = None
        if client >= 0 and client == old_client and 0 <= ns - old_ns <= elapsed*1000000:
            gpu = round((ns - old_ns) / (elapsed * 10000), 6)
        row = dict(uptime_ms=now, interval_ms=elapsed, read_ms=read_ms, screen=screen,
                   cpu_pct=percent(valid), cpu_count=len(valid),
                   bridge_gpu_pct=gpu, gpu_mhz=hz / 1000000 if hz >= 0 else None,
                   total_mib=total / 1024 if total >= 0 else None,
                   available_mib=available / 1024 if available >= 0 else None,
                   used_mib=round((total-available)/1024, 2) if min(total, available) >= 0 else None,
                   battery_ms=power_ms, battery_pct=level, voltage_mv=uv/1000, current_ma=ua/1000,
                   battery_mw=round(uv * ua / 1e9, 2), battery_c=temp/10, charging=charging)
        for i, core in enumerate(cores):
            row[f'cpu{i}_pct'] = percent([deltas[i]]) if deltas[i] else None
            row[f'cpu{i}_mhz'] = core[3] / 1000 if core[3] >= 0 else None
        for name, value in zip(ROLES, rss):
            row[name+'_rss_mib'] = value / 1024 if value >= 0 else None
        if self.threads:
            require(read_ms <= values[-1] <= self.seconds*1000, 'bad thread poll duration')
            row['read_ms'] = values[-1]
            row['thread_read_ms'] = values[-1] - read_ms
            self.peak = self.threads.add(values[49:-1], now*1000, elapsed*1000)
            row['thread_count'] = len(self.threads.previous)
        # A transient regression can catch up later. Keep the high-water
        # mark for this DRM client so that interval is never counted twice.
        self.previous = now, cores, client, max(old_ns, ns) if client == old_client else ns, values[41:47]
        self.crc = zlib.crc32(line, self.crc)
        self.rows.append(row)
        return row

    def check_receipt(self, report):
        expected = f'PERFORMANCE v={self.version} samples={len(self.rows)} crc32={self.crc:08x}'
        require(len(self.rows) >= 2 and re.findall(r'^PERFORMANCE.*$', report, re.M) == [expected],
                'incomplete or damaged performance stream')
        if self.threads:
            self.threads.check()

    def summary(self):
        """Weight interval counters by elapsed time. Count each gauge reading once."""
        rows = self.rows
        require(len(rows) >= 2, 'insufficient performance samples')
        battery = {r['battery_ms']: r for r in rows}.values()
        stats = {}
        for key in rows[0]:
            if key in ('uptime_ms', 'interval_ms', 'cpu_count', 'battery_ms', 'charging', 'screen'):
                continue
            source = battery if key in ('battery_pct', 'voltage_mv', 'current_ma', 'battery_mw', 'battery_c') else rows
            stats[key] = metric(source, key)
        # Assign only intervals with the same confirmed state at both ends.
        screens = {}
        for state, name in enumerate(STATES):
            stable = [r for prev, r in zip(rows, rows[1:]) if prev['screen'] == r['screen'] == state]
            if stable:
                screens[name] = dict(span_ms=sum(r['interval_ms'] for r in stable),
                                     cpu_pct=metric(stable, 'cpu_pct'),
                                     bridge_gpu_pct=metric(stable, 'bridge_gpu_pct'),
                                     used_mib=metric(stable, 'used_mib'))
        result = dict(samples=len(rows), span_ms=rows[-1]['uptime_ms'] - rows[0]['uptime_ms'],
                      longest_interval_ms=max(r['interval_ms'] for r in rows),
                      battery_samples=len(battery), metrics=stats, screens=screens)
        if self.threads:
            result['threads'] = self.threads.summary()
        return result


def checked(meta, session, text):
    path = session/'performance.txt'
    if not meta.get('performance'):
        require(not re.search('^PERFORMANCE', text, re.M) and not path.exists(), 'unexpected performance data')
        return None
    clock = re.findall(r'^CLOCK source=host sample=([0-9]{10}) realtime=\d+$', text, re.M)
    require(len(clock) == 1 and path.is_file() and not path.is_symlink(), 'missing performance data or clock')
    samples = Samples(meta['run_id'], clock[0], meta['hardware']['seconds'], threads=meta.get('threads'))
    with path.open('rb') as f:
        while line := f.readline(LIMIT):
            samples.add(line)
    samples.check_receipt(text)
    return samples


def export(out, rows, summary, meta, *, threads=None):
    """The caller has checked the full capture, including paired return."""
    from performance_report import render
    out.mkdir(mode=0o700, exist_ok=False)
    for name, data in [('samples', rows), ('workloads', summary.get('workloads')),
                       ('threads', threads), ('action_threads', summary.get('action_threads'))]:
        if data:
            with (out/(name+'.csv')).open('x', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=data[0])
                writer.writeheader()
                writer.writerows(data)
    with (out/'summary.json').open('x') as f:
        json.dump(summary, f, indent=2, allow_nan=False)
        f.write('\n')
    with (out/'index.html').open('x', encoding='utf-8') as f:
        f.write(render(rows, summary, chinese=meta['chinese'], replay=meta['mode'] == 'ui-check',
                       threads=threads))
