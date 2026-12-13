"""Decode frame submission timings. These are not measurements of panel light."""
import re
from image import require

COSTS = r'source_us=(\d+) scale_us=(\d+) write_us=(\d+) check_us=(\d+)'
STAGES = ('source_us', 'scale_us', 'write_us', 'check_us')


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
        elif match := re.fullmatch(r'encoder=(lock|home) vsync=(\d+) window_us=([1-9]\d*)', row):
            require(match[1] not in counters, 'duplicate encoder counter')
            counters[match[1]] = dict(vsync=int(match[2]), window_us=int(match[3]))
        elif match := re.fullmatch(r'motion=(lock|home) frames=(\d+) span_us=(\d+) p95_ms=(\d+) '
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
    require(list(motion) == (['lock', 'home'] if replay else []) and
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
