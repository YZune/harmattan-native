"""Compare PR1.3 Home's pinch with both the displayed page and the three applications."""
import math
import re

from image import require, sha

STEPS = ('switcher', 'inward', 'overview', 'outward', 'detail')


def trace(text, window, frames):
    from verify import fnv32

    slots = re.findall(r'^SLOTS (.*)$', text, re.M)
    require(len(slots) == 1 and re.fullmatch(r'count=10 selected=[0-9] held=0', slots[0]),
            'missing, busy or resynchronised 6T panel slots')
    # At each sample, read the actual Home X window independently of the
    # KMS readback. Include the moving hands. Only the status bar is separate.
    records = re.findall(r'^WM (?:switcher|pinch)=.*$', text, re.M)
    times = {}
    for name in STEPS:
        moving = name in ('inward', 'outward')
        body = fnv32(frames[name][36*1440:])
        expected = f'WM switcher={name} window={window} contacts={2 if moving else 0} body={body}'
        require(records and records.pop(0) == expected, 'unmatched Home window or contacts at '+name)
        if moving:
            row = records and re.fullmatch(rf'WM pinch={name} pairs=21 released=1 ms=(\d+) capture_ms=(\d+)',
                                           records.pop(0))
            # 21 intervals of 25 ms. Time the extra nine refresh intervals
            # and synchronous readback separately, before the next step.
            require(row and 525 <= int(row[1]) <= 1050 and 150 <= int(row[2]) and
                    int(row[1])+int(row[2]) < 2400, 'incomplete or stalled pinch '+name)
            times[name] = dict(input_ms=int(row[1]), capture_ms=int(row[2]))
    require(not records, 'unexpected switcher readback')
    return times


def pages(text, tags):
    """Match every submitted pinch frame to the page after the completed flip."""
    records = re.findall(r'^WM task_page=(.*)$', text, re.M)
    result = {}
    previous = 0
    for name in ('inward', 'outward'):
        samples = []
        while records and records[0].startswith(name+' '):
            row = re.fullmatch(rf'{name} pair=(\d+) flip=(\d+) us=(\d+) tag=(\d+) ok=1', records.pop(0))
            require(row, 'stale or unmatched pinch page '+name)
            pair, flip, tick, tag = map(int, row.groups())
            require(1 <= pair <= 21 and flip > previous and 0 <= tick < 2**32 and 0 <= tag < 2**32 and
                    (not samples or (flip == previous+1 and pair >= samples[-1][0] and
                     0 < (tick-samples[-1][1]) % 2**32 < 2400000)), 'discontinuous pinch pages '+name)
            samples.append((pair, tick, tag))
            previous = flip
        early = [tag for pair, _, tag in samples if pair <= 10]
        late = [tag for pair, _, tag in samples if pair > 10]
        require(len(set(early)) >= 3 and samples[len(early)-1][0] == 10 and early[-1] == tags[name] and
                len(set(late)) >= 3 and tags[name] != late[-1],
                'missing pinch movement or unmatched sample '+name)
        span = (samples[-1][1]-samples[0][1]) % 2**32
        result[name] = dict(pages=len(samples), distinct=len(set(early+late)), last_flip=previous, span_us=span)
    require(not records, 'unexpected pinch pages')
    return result


def fixed_body(rgb, cx, cy, radius):
    """Mask only the disc swept by the live Clock hands for cross-run comparisons."""
    body = bytearray(rgb[36*1440:])
    for y in range(cy-radius, cy+radius+1):
        half = math.isqrt(radius**2 - (y-cy)**2)
        start = ((y-36)*480+cx-half)*3
        size = (2*half+1)*3
        body[start:start+size] = bytes(size)
    return sha(body)


def preview(page, source, x, cut):
    """Reconstruct SwipeOverviewButton.Portrait from the full-size window."""
    # Qt 4 raster samples with four-bit fractional weights. Home crops
    # the 36 px status bar on Contacts and Clock, then blends white at 20/255.
    height = 854-cut
    for v in range(235):
        fy = (height*32768//235 + v*(height*65536//235))//4096 - 8 + cut*16
        j, ry = divmod(fy, 16)
        for u in range(138):
            if (v < 7 or v >= 228) and (u < 7 or u >= 131):
                continue  # Rounded corners are included in the full body check.
            if x == 171 and (u-69)**2+(v-72)**2 <= 56**2:
                continue
            i, rx = divmod(((16*u+8)*480+137)//138-8, 16)
            src = (j*480+i)*3
            dst = ((v+60)*480+x+u)*3
            for k in range(src, src+3):
                top = source[k]*(16-rx) + source[k+3]*rx
                bottom = source[k+1440]*(16-rx) + source[k+1443]*rx
                value = (top*(16-ry)+bottom*ry) >> 8
                expected = 20+(235*value+127)//255
                actual = page[dst+k-src]
                if actual != expected:
                    raise ValueError(f'wrong overview card at {x}, pixel=({x+u},{v+60}) '
                                     f'source=({i},{j}) channel={"RGB"[k-src]} '
                                     f'expected={expected} actual={actual}')


def check_pinch_pixels(frames, *, overlay):
    # Pair ten with both contacts held and the settled overview. Include
    # every shadow, overlap and gutter in both font configurations.
    for name, rect, selected, retail in (
            ('inward', (298, 297, 79),
             'fdbc9c10a1e9920013325df28de3df0c7dbe67507acc150a070ac75e14488976',
             '941b3233965beede6f6eee72be0b85476ac8368ac96589cc11baebc950650177'),
            ('overview', (240, 132, 56),
             '6f827f5276f03afd209a481904982894e4495d48972aaeff54ea51291e704b14',
             '6e7d889a97a3afc4ed688828746fc2235d772f489d9327f70df392bd13989c28'),
            ('outward', (231, 275, 62),
             '21755168093e77e52dcf72602157c669417475a84b21955e969524d2cf527b1f',
             'de8f20be564a5f714c0d6c0be8456db2cc58fb81def4d1a7391664844878221d')):
        require(fixed_body(frames[name], *rect) == (retail if overlay else selected),
                'wrong Home pinch frame '+name)


def check(text, window, frames, grid_tag, *, overlay=False):
    times = trace(text, window, frames)
    for name, counts in pages(text, {k: grid_tag(frames[k]) for k in times}).items():
        require(counts['span_us'] <= (times[name]['input_ms']+times[name]['capture_ms']+1)*1000,
                'pinch flips exceed the recorded gesture '+name)
        times[name].update(counts)
    check_pinch_pixels(frames, overlay=overlay)
    for app, x, cut in (('contacts', 14, 36), ('clock', 171, 36), ('resumed_calc', 328, 0)):
        preview(frames['overview'], frames[app], x, cut)
    require(fixed_body(frames['switcher'], 358, 172, 86) == fixed_body(frames['detail'], 358, 172, 86),
            'pinch did not restore all three task cards')
    return times
