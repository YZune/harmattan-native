"""Decode frame submission timings. These are not measurements of panel light."""
import re
from image import require

COSTS = r'source_us=(\d+) scale_us=(\d+) write_us=(\d+) check_us=(\d+)'
STAGES = ('source_us', 'scale_us', 'write_us', 'check_us')


def screen_sources(text, hardware, checks, *, enabled, replay):
    """An imported source can be discarded without submitting a page."""
    lines = [line for line in text.splitlines() if line.startswith('GPU dma')]
    if not enabled:
        require(not lines, 'unexpected DMA screen evidence')
        return {}
    names = ('published', 'declined', 'imports', 'reads', 'composite', 'raster',
             'checked', 'errors', 'step', 'fences', 'copies', 'reason', 'backing', 'support', 'verified',
             'reused')
    pattern = 'GPU dma ' + ' '.join(name+r'=(\d+)' for name in names)
    row = len(lines) == 1 and re.fullmatch(pattern, lines[0])
    require(row, 'missing or malformed DMA screen evidence')
    stats = dict(zip(names, map(int, row.groups()), strict=True))
    submitted = stats['composite'] + stats['raster']
    require(stats['support'] <= 1 and stats['backing'] <= 1 and
            stats['step'] <= 5 and stats['reason'] <= 6 and
            stats['imports'] <= stats['reads'] + stats['errors'] and
            stats['reused'] <= stats['published'] + stats['declined'] and
            stats['reads'] + hardware.get('shared_reads', 0) <= hardware['x_reads'] and
            stats['fences'] == submitted <= min(stats['reads'], hardware['turnip_frames']) and
            stats['verified'] <= 3 and stats['verified'].bit_count() <= stats['checked'] <= min(checks, submitted) and
            bool(stats['verified']) == bool(stats['checked']) and
            (not (stats['verified'] & 1) or stats['raster']) and
            (not (stats['verified'] & 2) or stats['composite']) and
            (not stats['reads'] or stats['imports'] and hardware.get('shared_surface')) and
            (not stats['composite'] or stats['published'] and stats['copies']) and
            (not stats['raster'] or stats['backing']), 'inconsistent DMA screen counters')
    if replay:
        require(stats['support'] and stats['backing'] and stats['verified'] == 3 and
                stats['composite'] and stats['raster'] and stats['reused'] and
                not stats['errors'] and not stats['step'],
                'incomplete DMA screen replay')
    return stats


def page_flips(text, updates, checks, *, direct_frames=None):
    lines = [s for s in text.splitlines() if s.startswith('KMS ')]
    require(len(lines) == 1, 'missing or duplicate KMS evidence')
    if failed := re.fullmatch(r'KMS unavailable=([1-9]) errno=(\d+)', lines[0]):
        scanout = dict(synchronised=False, step=int(failed[1]), errno=int(failed[2]))
    else:
        row = re.fullmatch(r'KMS flips=([1-9]\d*) readbacks=([1-9]\d*) restored=1', lines[0])
        require(row and int(row[1]) == updates and int(row[2]) == checks, 'incomplete page flips or readback')
        scanout = dict(synchronised=True, flips=updates, readbacks=checks, restored=True)
    direct = [s for s in text.splitlines() if s.startswith('GPU direct')]
    if direct_frames is None:
        require(not direct, 'unannounced direct scanout')
    else:
        require(scanout['synchronised'] and 0 < direct_frames <= updates and
                direct == [f'GPU direct={direct_frames} targets=3'], 'incomplete direct scanout')
        scanout.update(direct_frames=direct_frames, targets=3)
    return scanout


def observations(text, updates, gpu_frames, *, required=False):
    rows = re.findall(r'^GPU ((?:source_us|partial_frames|motion|encoder)=.*)$', text, re.M)
    if not rows and not required:
        return {}
    totals = {}
    motion = {}
    counters = {}
    partial = None
    for row in rows:
        if match := re.fullmatch(COSTS+r' checks=(\d+) written=(\d+)', row):
            require(not totals, 'duplicate frame totals')
            totals = dict(zip((*STAGES, 'checks', 'written'), map(int, match.groups()), strict=True))
        elif match := re.fullmatch(r'partial_frames=(\d+)', row):
            require(partial is None and int(match[1]) <= gpu_frames, 'wrong partial GPU count')
            partial = int(match[1])
        elif match := re.fullmatch(r'encoder=(lock|home|scroll|scroll_back) vsync=(\d+) window_us=([1-9]\d*)', row):
            require(match[1] not in counters, 'duplicate encoder counter')
            counters[match[1]] = dict(vsync=int(match[2]), window_us=int(match[3]))
        elif match := re.fullmatch(r'motion=(lock|home|scroll|scroll_back) frames=(\d+) span_us=(\d+) p95_ms=(\d+) '
                                   r'over_25ms=(\d+) '+COSTS, row):
            label = match[1]
            count, span, p95, slow, *times = map(int, match.groups()[1:])
            require(label not in motion and 2 <= count <= updates and span > 0 and
                    1 <= p95 <= 100 and slow < count and
                    (p95 > 25) == (slow * 20 > count - 1), 'inconsistent motion sample')
            motion[label] = dict(frames=count, span_us=span, p95_ms=p95, over_25ms=slow,
                                 submissions_per_second=round((count - 1) * 1000000 / span, 2),
                                 **dict(zip(STAGES, times, strict=True)))
        else:
            raise ValueError('malformed frame timing')
    require(totals and 1 <= totals['checks'] <= updates and
            4320 * updates <= totals['written'] <= 4608 * 2340 * updates,
            'inconsistent framebuffer counters')
    replay = 'UI_CHECK isolated=1' in text.splitlines()
    sequence = list(motion)
    require((sequence in (['lock', 'home'], ['lock', 'scroll', 'scroll_back', 'home']) if replay else
             not sequence) and
            sum(m['frames'] for m in motion.values()) <= updates and
            all(sum(m[key] for m in motion.values()) <= totals[key] for key in STAGES),
            'wrong replay timing sequence')
    for label, data in counters.items():
        require(label in motion and data['window_us'] >= motion[label]['span_us'], 'wrong encoder interval')
        motion[label]['encoder'] = data
    if partial is not None:
        totals['partial_frames'] = partial
    if motion:
        totals['motion'] = motion
    return totals


def queue_observations(text, timing, gpu_frames):
    """One aggregate plus a pair of motion samples in the isolated replay."""
    lines = [s for s in text.splitlines() if s.startswith('GPU queue')]
    motion = timing.get('motion', {})
    require(len(lines) == len(motion)+1, 'missing or duplicate display queue statistics')
    stats = {}
    for name, line in zip([*motion, 'all'], lines, strict=True):
        aggregate = name == 'all'
        prefix = r' slots=2 peak=([012])' if aggregate else ''
        limit = 'max_us' if aggregate else 'p95_ms'
        row = re.fullmatch('GPU queue='+name+prefix+r' live=(\d+) overlap=(\d+) age_us=(\d+) '+
                           limit+r'=(\d+) wait_us=(\d+) block_us=(\d+)', line)
        require(row, 'malformed display queue counters')
        *peak, live, overlap, age, high, wait, block = map(int, row.groups())
        times = timing if aggregate else motion[name]
        require(overlap <= live <= (gpu_frames if aggregate else times['frames']) and
                wait <= times['scale_us'] and bool(age) == bool(live), 'inconsistent queue measurements')
        stats[name] = dict(live=live, overlap=overlap, age_us=age, wait_us=wait, block_us=block,
                           mean_us=round(age/live, 2) if live else None)
        if aggregate:
            require((not gpu_frames or peak[0]) and high <= age <= high*live, 'wrong slot or age counters')
            stats[name].update(slots=2, peak=peak[0], max_us=high)
        else:
            require(high <= 100 and bool(live) == bool(high), 'bad frame age percentile')
            stats[name]['p95_ms'] = high
    for key in ('live', 'overlap', 'age_us', 'wait_us', 'block_us'):
        require(sum(stats[name][key] for name in motion) <= stats['all'][key], 'queue totals smaller than motions')
    return stats
