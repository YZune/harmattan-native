"""Read-only, strictly paired summary and A/B comparison for 7.3.9 captures."""
import argparse
import json
from pathlib import Path
import re
import sys

import replay_trace

LAUNCH_RE = re.compile(
    r'^WM launch n=(\d+) cold=(\d+) resume=(\d+) switch=(\d+) '
    r'active_p50=(\d+) flip_p50=(\d+) settle_p50=(\d+)(?: incomplete=(\d+))?$', re.M)
LAUNCH_MS_RE = re.compile(
    r'^WM launch_ms k=([crw,]+) a=([0-9,]+) f=([0-9,]+) s=([0-9,]+)$', re.M)
RESPONSE_RE = re.compile(
    r'^WM response n=(\d+) p50=(\d+) p95=(\d+) max=(\d+)$', re.M)
BOOST_RE = re.compile(
    r'^WM boost idle=(\d+) act=(\d+) launch=(\d+) tr=(\d+) pro=(\d+) dem=(\d+) '
    r'qos=(\d+) gpu=(\d+) err=(\d+) off=(\d+)$', re.M)
KEY_ORIGIN_RE = re.compile(r'^WM key_map (?:window=\S+ )?ms=(\d+)', re.M)
KEY_PAINT_RE = re.compile(r'^WM key_paint ms=(\d+) ', re.M)
KEY_SETTLE_RE = re.compile(r'^WM key_settled ms=(\d+) ', re.M)


def _p50(values):
    """Nearest-rank 50th percentile matching scanout/governor/metrics.rs and replay_trace.p95."""
    return sorted(values)[(len(values) * 50 - 1) // 100] if values else None


def _parse_int_list(raw):
    return [int(x) for x in raw.split(',') if x]


def parse_report(text):
    data = {'launch': None, 'launch_samples': None, 'response': None,
            'boost': None, 'keyboard': None}
    match = LAUNCH_RE.search(text)
    if match:
        n, c, r, w, a, f, s = map(int, match.groups()[:7])
        inc = int(match.group(8)) if match.group(8) is not None else None
        data['launch'] = dict(n=n, cold=c, resume=r, switch=w,
                              active_p50=a, flip_p50=f, settle_p50=s,
                              incomplete=inc)
    match = LAUNCH_MS_RE.search(text)
    if match:
        k = match.group(1).split(',')
        a, f, s = (_parse_int_list(g) for g in match.groups()[1:])
        data['launch_samples'] = dict(kind=k, active=a, flip=f, settle=s)
    match = RESPONSE_RE.search(text)
    if match:
        n, p50, p95, mx = map(int, match.groups())
        data['response'] = dict(n=n, p50=p50, p95=p95, max=mx)
    match = BOOST_RE.search(text)
    if match:
        keys = ('idle', 'act', 'launch', 'tr', 'pro', 'dem', 'qos', 'gpu', 'err', 'off')
        data['boost'] = dict(zip(keys, map(int, match.groups())))
    origin = KEY_ORIGIN_RE.search(text)
    paint = KEY_PAINT_RE.search(text)
    settle = KEY_SETTLE_RE.search(text)
    if origin and paint and settle:
        t0 = int(origin.group(1))
        data['keyboard'] = dict(paint_ms=int(paint.group(1)) - t0,
                                settle_ms=int(settle.group(1)) - t0)
    return data


def _resolve_capture(path):
    """Normalize either a build directory or its exact status/ capture subdirectory."""
    p = Path(path).resolve()
    if (p / 'status' / 'report.txt').is_file():
        return p, p / 'status'
    if p.name == 'status' and (p / 'report.txt').is_file() and (p.parent / 'manifest.json').is_file():
        return p.parent, p
    return p, p


def _infer_case(run_path):
    manifest = run_path / 'manifest.json'
    if manifest.is_file():
        meta = json.loads(manifest.read_bytes())
        if meta.get('power_check'):
            return 'power'
        if meta.get('desktop_check'):
            return 'desktop'
        if meta.get('motion_check'):
            return 'motion'
        if meta.get('apps_check'):
            return 'apps'
        probe = meta.get('probe')
        if probe == 'raster' and meta.get('retina'):
            return 'retina'
        if probe:
            return str(probe)
    if run_path.name == 'status':
        return f'unknown:{run_path}'
    return re.sub(r'-(?:a|b)\d*$', '', run_path.name)


def _check_validity(run_path, session, text, trace_faults):
    reasons = []
    if session != run_path / 'status':
        reasons.append('capture directory is not build status/')
    if not (run_path / 'manifest.json').is_file():
        reasons.append('missing manifest.json')
    meta = json.loads((run_path / 'manifest.json').read_bytes()) if (run_path / 'manifest.json').is_file() else {}
    boot_log = run_path.parent / (run_path.name + '.boot.log')
    cap_log = run_path.parent / (run_path.name + '.capverify.log')
    has_boot = boot_log.is_file()
    has_cap = cap_log.is_file()
    boot_verified = False
    cap_verified = False
    if not has_boot and not has_cap:
        reasons.append('missing acceptance verification log')
    if has_boot:
        log_text = boot_log.read_text(errors='replace')
        stopped = re.findall(r'^Stopped without retry\.\s*(.*)$', log_text, re.M)
        if stopped:
            reasons.append(stopped[-1].strip() or 'Stopped without retry')
        if 'Verified A/B return' not in log_text:
            reasons.append('missing Verified A/B return in boot log')
        boot_verified = 'Offline hardware counters verified.' in log_text
    if has_cap:
        cap_text = cap_log.read_text(errors='replace')
        stopped = re.findall(r'^Stopped without retry\.\s*(.*)$', cap_text, re.M)
        if stopped:
            reasons.append(stopped[-1].strip() or 'Stopped without retry (capverify)')
        if 'Traceback' in cap_text:
            reasons.append('capverify traceback')
        cap_verified = 'Offline hardware counters verified.' in cap_text
        if not cap_verified:
            reasons.append('capverify did not verify offline hardware counters')
    if (has_boot or has_cap) and not (boot_verified or cap_verified):
        reasons.append('missing offline hardware counter verification')
    if 'END status=0 ' not in text:
        reasons.append('missing END status=0')
    if 'VIEWER_EXIT=finished' not in text:
        reasons.append('missing VIEWER_EXIT=finished')
    if re.search(r'^UI_TEST failed=', text, re.M):
        reasons.append('UI_TEST failed')
    bad_exit = re.findall(r'^EXIT (\S+=(?!0$)\S+)', text, re.M)
    if bad_exit:
        reasons.append('EXIT ' + bad_exit[0])
    if trace_faults:
        reasons.append(trace_faults[0])
    import linux739
    if 'WM launch ' in text:
        try:
            linux739.check_launch_metrics(text)
        except ValueError as exc:
            reasons.append(str(exc))
    if 'WM boost ' in text:
        import launcher
        try:
            standby = launcher.standby_only(meta)
            if standby:
                launcher.check_runtime(text, meta)
            linux739.check_boost(text, replay=True, standby_only=standby)
        except ValueError as exc:
            reasons.append(str(exc))
    return reasons


def summarize_capture(path):
    run_path, session = _resolve_capture(path)
    report_path = session / 'report.txt'
    text = report_path.read_text(errors='replace')
    info = parse_report(text)
    info['name'] = run_path.name
    info['case'] = _infer_case(run_path)
    info['glides'] = {}
    info['report_bytes'] = report_path.stat().st_size
    trace_faults = []
    if (session / 'trace.bin').is_file():
        traced = replay_trace.index(session)
        trace_faults = [f for f in traced.get('faults', []) if not f.startswith('EXIT ')]
        by_glide = {}
        for event in traced.get('events', ()):
            gname = event.get('glide')
            if gname:
                by_glide.setdefault(gname, []).append(event)
        for glide, stats in traced.get('scanout', {}).items():
            pages = by_glide.get(glide, [])
            gaps = [e['gap_us'] for e in pages if 'gap_us' in e]
            r2f = [e['age_us'] for e in pages if 'age_us' in e]
            if not r2f:
                r2f = [
                    sum(e['stages_us'].get(k, 0) for k in replay_trace.COSTS[2:])
                    for e in pages if 'stages_us' in e
                ]
            span = sum(gaps)
            frames = stats.get('frames', len(pages))
            fps = ((frames - 1) * 1_000_000.0 / span) if frames > 1 and span > 0 else 0.0
            info['glides'][glide] = dict(
                frames=frames,
                fps=fps,
                p95_gap_ms=replay_trace.p95(gaps) / 1000.0,
                over_25ms=stats.get('over_25ms', 0),
                p95_read_to_flip_ms=replay_trace.p95(r2f) / 1000.0,
            )
    reasons = _check_validity(run_path, session, text, trace_faults)
    if info['launch']:
        n = info['launch']['n']
        samples = info['launch_samples']
        if n == 0 and samples:
            reasons.append('unexpected launch samples')
        elif n > 0:
            if not samples or any(len(samples[k]) != n for k in ('kind', 'active', 'flip', 'settle')):
                reasons.append('launch sample count mismatch')
            elif info['launch']['cold'] + info['launch']['resume'] + info['launch']['switch'] != n:
                reasons.append('launch kind sum mismatch')
    info['valid'] = not reasons
    info['invalid_reasons'] = reasons
    return info


def aggregate(items):
    flip_samples, settle_samples, active_samples = [], [], []
    launch_incomplete = 0
    launch_incomplete_known = True
    launch_seen = 0
    by_kind = {k: dict(flip=[], settle=[]) for k in ('c', 'r', 'w')}
    resp_p50, resp_p95 = [], []
    kb_paint, kb_settle = [], []
    glides = {}
    boost_idle = boost_act = boost_launch = boost_err = boost_off = boost_seen = 0
    for item in items:
        if item['launch']:
            launch_seen += 1
            inc = item['launch'].get('incomplete')
            if inc is None:
                launch_incomplete_known = False
            else:
                launch_incomplete += inc
        if item['launch_samples']:
            ls = item['launch_samples']
            active_samples.extend(ls['active'])
            flip_samples.extend(ls['flip'])
            settle_samples.extend(ls['settle'])
            for k, f, s in zip(ls['kind'], ls['flip'], ls['settle'], strict=True):
                if k in by_kind:
                    by_kind[k]['flip'].append(f)
                    by_kind[k]['settle'].append(s)
        if item['response'] and item['response']['n']:
            resp_p50.append(item['response']['p50'])
            resp_p95.append(item['response']['p95'])
        if item['keyboard']:
            kb_paint.append(item['keyboard']['paint_ms'])
            kb_settle.append(item['keyboard']['settle_ms'])
        if item['boost']:
            boost_seen += 1
            b = item['boost']
            boost_idle += b['idle']
            boost_act += b['act']
            boost_launch += b['launch']
            boost_err += b['err']
            boost_off += b['off']
        for name, stats in item['glides'].items():
            bucket = glides.setdefault(name, dict(fps=[], p95_gap=[], over25=0, p95_rtf=[], frames=0))
            if stats['frames']:
                bucket['fps'].append(stats['fps'])
                bucket['p95_gap'].append(stats['p95_gap_ms'])
                bucket['over25'] += stats['over_25ms']
                bucket['p95_rtf'].append(stats['p95_read_to_flip_ms'])
                bucket['frames'] += stats['frames']
    return dict(
        count=len(items),
        launch_n=len(flip_samples),
        launch_incomplete=(
            launch_incomplete
            if (launch_seen == len(items) and launch_seen > 0 and launch_incomplete_known)
            else None
        ),
        launch_active_p50=_p50(active_samples),
        launch_flip_p50=_p50(flip_samples),
        launch_flip_p95=replay_trace.p95(flip_samples) if flip_samples else None,
        launch_flip_max=max(flip_samples, default=None),
        launch_settle_p50=_p50(settle_samples),
        by_kind={
            k: dict(n=len(v['flip']), flip_p50=_p50(v['flip']),
                    flip_p95=replay_trace.p95(v['flip']) if v['flip'] else None,
                    settle_p50=_p50(v['settle']))
            for k, v in by_kind.items()
        },
        response_p50=_p50(resp_p50),
        response_p95=_p50(resp_p95),
        kb_paint_p50=_p50(kb_paint),
        kb_settle_p50=_p50(kb_settle),
        glides={
            name: dict(
                frames=v['frames'],
                fps=_p50(v['fps']),
                p95_gap_ms=_p50(v['p95_gap']),
                over_25ms=v['over25'],
                p95_read_to_flip_ms=_p50(v['p95_rtf']),
            )
            for name, v in sorted(glides.items())
        },
        boost=dict(seen=boost_seen, idle=boost_idle, act=boost_act, launch=boost_launch,
                   err=boost_err, off=boost_off) if boost_seen else None,
    )


def pair_groups(group_a, group_b, *, include_failed=False):
    map_a = {}
    map_b = {}
    for item in group_a:
        if item['case'] in map_a:
            raise ValueError(f"duplicate case in --a: {item['case']}")
        map_a[item['case']] = item
    for item in group_b:
        if item['case'] in map_b:
            raise ValueError(f"duplicate case in --b: {item['case']}")
        map_b[item['case']] = item
    paired_a, paired_b, excluded = [], [], []
    for case in sorted(set(map_a) | set(map_b)):
        a = map_a.get(case)
        b = map_b.get(case)
        if not a or not b:
            excluded.append((case, 'unpaired (missing on one side)'))
            continue
        if not include_failed and (not a['valid'] or not b['valid']):
            why = []
            if not a['valid']:
                why.append('A: ' + '; '.join(a['invalid_reasons']))
            if not b['valid']:
                why.append('B: ' + '; '.join(b['invalid_reasons']))
            excluded.append((case, ' | '.join(why)))
            continue
        paired_a.append(a)
        paired_b.append(b)
    return paired_a, paired_b, excluded


def _fmt(val, suffix=''):
    if val is None:
        return '-'
    if isinstance(val, float):
        return f'{val:.2f}{suffix}'
    return f'{val}{suffix}'


def _delta(a, b):
    if a is None or b is None:
        return '-'
    diff = b - a
    pct = f' ({diff * 100.0 / a:+.1f}%)' if a else ''
    if isinstance(a, float) or isinstance(b, float):
        return f'{diff:+.2f}{pct}'
    return f'{diff:+d}{pct}'


def format_single(items):
    lines = []
    for item in items:
        status = 'PASS' if item['valid'] else 'FAIL(' + '; '.join(item['invalid_reasons']) + ')'
        parts = [f"{item['name']} [{item['case']} {status}]"]
        if item['launch']:
            l = item['launch']
            inc = f" inc={l['incomplete']}" if l.get('incomplete') else ''
            parts.append(
                f"launch(n={l['n']} c={l['cold']} r={l['resume']} w={l['switch']} "
                f"a={l['active_p50']} f={l['flip_p50']} s={l['settle_p50']}{inc})"
            )
        if item['response']:
            r = item['response']
            parts.append(f"resp(n={r['n']} p50={r['p50']} p95={r['p95']} max={r['max']})")
        if item['keyboard']:
            kb = item['keyboard']
            parts.append(f"kb(paint={kb['paint_ms']} settle={kb['settle_ms']})")
        if item['boost']:
            b = item['boost']
            parts.append(f"boost(idle={b['idle']} act={b['act']} launch={b['launch']} err={b['err']} off={b['off']})")
        lines.append(' | '.join(parts))
        for gname, stats in sorted(item['glides'].items()):
            lines.append(
                f"  glide {gname}: frames={stats['frames']} fps={stats['fps']:.2f} "
                f"p95_gap={stats['p95_gap_ms']:.2f}ms >25ms={stats['over_25ms']} "
                f"p95_r2f={stats['p95_read_to_flip_ms']:.2f}ms"
            )
    return '\n'.join(lines)


def format_ab(group_a, group_b, *, include_failed=False):
    pa, pb, excluded = pair_groups(group_a, group_b, include_failed=include_failed)
    sa = aggregate(pa)
    sb = aggregate(pb)
    rows = [
        ('Metric', f"A (n={sa['count']})", f"B (n={sb['count']})", 'Delta'),
        ('------', '-', '-', '-----'),
        ('launch active_p50 (ms)', _fmt(sa['launch_active_p50']), _fmt(sb['launch_active_p50']),
         _delta(sa['launch_active_p50'], sb['launch_active_p50'])),
        ('launch flip_p50 (ms)', _fmt(sa['launch_flip_p50']), _fmt(sb['launch_flip_p50']),
         _delta(sa['launch_flip_p50'], sb['launch_flip_p50'])),
        ('launch flip_p95 (ms)', _fmt(sa['launch_flip_p95']), _fmt(sb['launch_flip_p95']),
         _delta(sa['launch_flip_p95'], sb['launch_flip_p95'])),
        ('launch flip_max (ms)', _fmt(sa['launch_flip_max']), _fmt(sb['launch_flip_max']),
         _delta(sa['launch_flip_max'], sb['launch_flip_max'])),
        ('launch settle_p50 (ms)', _fmt(sa['launch_settle_p50']), _fmt(sb['launch_settle_p50']),
         _delta(sa['launch_settle_p50'], sb['launch_settle_p50'])),
    ]
    for code, label in (('c', 'cold'), ('r', 'resume'), ('w', 'switch')):
        ka, kb = sa['by_kind'][code], sb['by_kind'][code]
        if ka['n'] or kb['n']:
            rows.append((f"{label} flip_p50 (ms)",
                         f"{_fmt(ka['flip_p50'])} (n={ka['n']})",
                         f"{_fmt(kb['flip_p50'])} (n={kb['n']})",
                         _delta(ka['flip_p50'], kb['flip_p50'])))
            rows.append((f"{label} flip_p95 (ms)",
                         _fmt(ka['flip_p95']), _fmt(kb['flip_p95']),
                         _delta(ka['flip_p95'], kb['flip_p95'])))
            rows.append((f"{label} settle_p50 (ms)",
                         _fmt(ka['settle_p50']), _fmt(kb['settle_p50']),
                         _delta(ka['settle_p50'], kb['settle_p50'])))
    rows.extend([
        ('response p50 (ms)', _fmt(sa['response_p50']), _fmt(sb['response_p50']),
         _delta(sa['response_p50'], sb['response_p50'])),
        ('response p95 (ms)', _fmt(sa['response_p95']), _fmt(sb['response_p95']),
         _delta(sa['response_p95'], sb['response_p95'])),
        ('kb paint (ms)', _fmt(sa['kb_paint_p50']), _fmt(sb['kb_paint_p50']),
         _delta(sa['kb_paint_p50'], sb['kb_paint_p50'])),
        ('kb settle (ms)', _fmt(sa['kb_settle_p50']), _fmt(sb['kb_settle_p50']),
         _delta(sa['kb_settle_p50'], sb['kb_settle_p50'])),
    ])
    for gname in sorted(set(sa['glides']) | set(sb['glides'])):
        ga = sa['glides'].get(gname, {})
        gb = sb['glides'].get(gname, {})
        rows.append((f'{gname} fps', _fmt(ga.get('fps')), _fmt(gb.get('fps')),
                     _delta(ga.get('fps'), gb.get('fps'))))
        rows.append((f'{gname} >25ms', _fmt(ga.get('over_25ms')), _fmt(gb.get('over_25ms')),
                     _delta(ga.get('over_25ms'), gb.get('over_25ms'))))
        rows.append((f'{gname} p95_r2f (ms)', _fmt(ga.get('p95_read_to_flip_ms')),
                     _fmt(gb.get('p95_read_to_flip_ms')),
                     _delta(ga.get('p95_read_to_flip_ms'), gb.get('p95_read_to_flip_ms'))))
    if (sa['launch_incomplete'] or 0) > 0 or (sb['launch_incomplete'] or 0) > 0:
        rows.append(('launch incomplete', _fmt(sa['launch_incomplete']),
                     _fmt(sb['launch_incomplete']),
                     _delta(sa['launch_incomplete'], sb['launch_incomplete'])))
    if sb['boost']:
        b = sb['boost']
        rows.append(('boost B (idle/act/launch ms)', '-',
                     f"{b['idle']}/{b['act']}/{b['launch']}", f"err={b['err']} off={b['off']}"))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    out = [' | '.join(r[i].ljust(widths[i]) for i in range(4)) for r in rows]
    if excluded:
        out.append('Excluded:')
        for case, reason in excluded:
            out.append(f'  {case}: {reason}')
    return '\n'.join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('captures', nargs='*', type=Path)
    parser.add_argument('--a', nargs='+', type=Path, help='baseline capture directories')
    parser.add_argument('--b', nargs='+', type=Path, help='candidate capture directories')
    parser.add_argument('--include-failed', action='store_true',
                        help='include failed captures for diagnostics only')
    args = parser.parse_args(argv)
    if args.a or args.b:
        if not (args.a and args.b):
            parser.error('--a and --b must both be supplied')
        print(format_ab([summarize_capture(p) for p in args.a],
                        [summarize_capture(p) for p in args.b],
                        include_failed=args.include_failed))
        return 0
    if not args.captures:
        parser.error('supply capture directories or --a/--b groups')
    print(format_single([summarize_capture(p) for p in args.captures]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
