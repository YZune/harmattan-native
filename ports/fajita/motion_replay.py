"""Pixel and transition checks for the portrait motion replay."""
import math
import re
import struct

import apps_replay as apps
import compositor
import desktop_replay as shell
import launcher_grid
import replay_trace
import retail_pixels as pixels
import retail_ui as ui
import switcher_replay
from image import require, sha

SHOTS = ('home lock unlocked menu menu_early first_return menu_again menu_middle second_return '
         'third_menu menu_late third_return last_menu menu_tail closed opening_calc zero calc_home raising_calc resumed_calc '
         'clock contacts before_pan after_pan switcher inward overview outward detail '
         'editing_cards editing_idle done_editing '
         'opening_card from_card back_to_cards reverse repeat_menu repeat_middle immediate_return final_home '
         'pan_left pan_right centred locked_again').split()
ROLES = dict.fromkeys(SHOTS, 'home')
ROLES.update(zero='calc', resumed_calc='calc', clock='clock', contacts='contacts', from_card='contacts')
ROLES.update(raising_calc='calc', opening_card='contacts')
CLIENTS = ui.SYSTEM_CLIENTS | {
    'MotionSwitcher': ('usr/bin/meegotouchhome', 'libmeegotouchhome.so.1'),
    'MotionMenu': ('usr/bin/sysuid', 'libstatusindicatormenu-volume-nokia.so'),
    'MotionClock': ('usr/bin/clock', 'libclockwidgets'),
    'MotionCalc': ('usr/bin/calc', 'libmeegotouchcore'),
    'MotionContacts': ('usr/bin/contacts', 'libqtcontacts_tracker.so'),
}
LAUNCHER = ('home', 'unlocked', 'first_return', 'second_return', 'third_return', 'closed', 'calc_home',
            'before_pan', 'after_pan', 'reverse', 'immediate_return', 'final_home', 'centred')
MENU_FRAMES = (
    ('menu', 'menu_early', 'first_return'), ('menu_again', 'menu_middle', 'second_return'),
    ('third_menu', 'menu_late', 'third_return'), ('last_menu', 'menu_tail', 'closed'),
    ('repeat_menu', 'repeat_middle', 'immediate_return'),
)
MENUS = tuple(group[0] for group in MENU_FRAMES)


def _menu_positions(shift):
    """PR1.3 statusindicatormenu.css, top origin, 350 ms InOutQuint."""
    if not shift:
        return (0.,)
    # The 382 px panel includes the area hidden by the 36 px status
    # bar. The 12 px bottom separator slides with the panel.
    positions = []
    for ms in range(1, 351):
        t = ms/350
        y = 394 * (16*t**5 if ms <= 175 else 1-16*(1-t)**5)
        if round(y) == shift:
            positions.append(y-shift)
    return positions


def menu_positions(shift):
    positions = _menu_positions(shift)
    require(positions, 'status menu is off the original slide curve')
    return positions


def _icon_row(top, travel):
    """Rotated 64 px PR1.3 pixmap on the ARM Qt raster viewport."""
    def qreal(x):
        return struct.unpack('f', struct.pack('f', x))[0]

    # Map the two ends separately in single precision. For a widened
    # span use the 26.6 pixel grid before rounding to a scanline. Over
    # the native ticks this only changes the upper icon at 66 ms.
    left = qreal(top-travel)
    if qreal(left+64)-left > 64:
        left = round(left*64)/64
    return math.floor(left+.5)


def menu_raster(opened, shift, fraction):
    """Predict the complete translated PR1.3 menu above its shadow."""
    # On the rotated Qt raster viewport glyph baselines and pixmap
    # origins snap separately. Keep whole lines together, including the
    # profile names on the first slider. Never search for a matching row.
    source = opened
    if fraction < 0:
        source = bytearray(opened[:382*1440])
        regions = [(56, 81, 6, 96), (90, 109, 10, 220), (136, 161, 6, 96)]
        for top in (230, 310):
            if _icon_row(top, shift+fraction) == top-shift+1:
                regions.append((top, top+64, 16, 80))
        for top, bottom, left, right in regions:
            for row in range(top, bottom):
                start, end = row*1440+left*3, row*1440+right*3
                source[start+1440:end+1440] = opened[start:end]
    elif fraction >= .5-1/64:
        # The connection labels snap a QFixed unit before the icons.
        # PR1.3 QFontEngine::getGlyphPositions converts at 1/64 px.
        source = bytearray(opened[:382*1440])
        for row in range(230, 372):
            start, end = row*1440+96*3, row*1440+275*3
            source[start:end] = opened[start+1440:end+1440]
    return source[(36+shift)*1440:382*1440]


def menu_offset(opened, closing):
    """Locate the icon independently of the X trace and check every row."""
    row = opened[372*1440:373*1440]
    require(row[41*3:55*3] == bytes([46])*42, 'missing native menu edge')
    candidates = [y for y in range(60, 373) if
                  closing[y*1440+39*3:y*1440+57*3] == row[39*3:57*3]]
    for y in reversed(candidates):
        shift = 372-y
        moved = closing[36*1440:(382-shift)*1440]
        valid = []
        for fraction in _menu_positions(shift):
            source = menu_raster(opened, shift, fraction)
            if source == moved or all(abs(a-b) <= 2 for a, b in zip(moved, source, strict=True)):
                valid.append(fraction)
        if valid:
            return shift, valid
    raise ValueError('stale or detached menu content')


def menu_shadow(home, frame, edge, shade, shadow, fractions, *, ticks=None):
    """Every channel must agree on one animation tick, including the shadow."""
    def error(fraction):
        total = 0.
        for row, alpha in enumerate(shadow):
            y = edge + row
            if fraction < 0 and not row:
                # The panel still covers the first row.
                if any(frame[y*1440:(y+1)*1440]):
                    return math.inf
                continue
            adjacent = row + (1 if fraction >= 0 else -1)
            other = shadow[adjacent] if adjacent < len(shadow) else 0
            light = (255-alpha+(alpha-other)*abs(fraction))/255
            for x in range(480):
                i = y*1440+x*3
                gain = shade(x, y)*light
                for c in range(i, i+3):
                    delta = abs(frame[c]-home[c]*gain)
                    if delta > 3.5:
                        return math.inf
                    total += delta
        return total

    # Adjacent ticks can pass the per-channel bound yet put the icon
    # on different rows. Resolve the tick from the shadow alone.
    scores = {f: error(f) for f in (fractions if ticks is None else ticks)}
    best = min(scores.values())
    require(math.isfinite(best), 'menu left pixels in its shadow')
    require(all(f in fractions for f, score in scores.items() if score == best),
            'menu content detached from shadow')


def menu_dimmer(home, frame, shift, masks, fractions):
    """Fit one opacity, then verify every pixel below the original menu."""
    dimmer, shadow = masks
    edge = 382-shift
    # Sample bright Home pixels below the separate 12 px shadow.
    # The input is a black 256 x 256 mask stretched to the viewport.
    xs = [int((x+.5)*256/480) for x in range(480)]
    ys = [int((y+.5)*256/854)*256 for y in range(854)]
    total = samples = 0
    for y in range(edge+12, 854, 2):
        for x in range(0, 480, 3):
            i = y*1440+x*3
            if home[i] > 155:
                total += (1-frame[i]/home[i])*255/dimmer[ys[y]+xs[x]]
                samples += 1
    require(samples >= 100, 'no visible Home behind status menu')
    opacity = total/samples
    # The 350 ms inoutquint fade and slide run on the same scene clock.
    # Allow the measured coverage rounding at fractional positions.
    ticks = [q for q in menu_positions(shift) if abs(opacity - .893*(1-(shift+q)/394)) <= .012]
    require(any(q in ticks for q in fractions), 'menu dimmer detached from slide')
    def shade(x, y):
        return 1-opacity*dimmer[ys[y]+xs[x]]/255

    menu_shadow(home, frame, edge, shade, shadow, fractions, ticks=ticks)
    for y in range(edge+len(shadow), 854):
        for x in range(480):
            i = y*1440+x*3
            gain = shade(x, y)
            if any(abs(frame[i+c]-round(home[i+c]*gain)) > 3 for c in range(3)):
                raise ValueError(f'menu left pixels below its trailing edge at {x},{y}')
    return opacity


def menu_readbacks(text, offsets):
    # The X reader only requests a snapshot. Independently locate the same
    # icon on the active page, then require the same five source positions.
    expected = [f'{name} edge={372-shift}'
                for (_, name, _), shift in zip(MENU_FRAMES, offsets, strict=True)]
    require(re.findall(r'^WM menu=(.*)$', text, re.M) == expected, 'menu source and readback differ')


def menu_motion(frames, masks, *, overlay=False):
    offsets = []
    for opened, closing, after in MENU_FRAMES:
        try:
            # The fourth dismissal is followed by a vertical scroll before
            # the next snapshot. Use the verified top page just before it.
            if overlay and after == 'closed':
                after = 'third_return'
            shift, fractions = menu_offset(frames[opened], frames[closing])
            menu_dimmer(frames[after], frames[opened], 0, masks, [0.])
            menu_dimmer(frames[after], frames[closing], shift, masks, fractions)
            offsets.append(shift)
        except ValueError as exc:
            raise ValueError(f'{closing} {exc}') from exc
    require(min(offsets) > 0 and max(offsets) - min(offsets) >= 100,
            f'menu dismissals must move and span at least 100 px, measured {offsets}')
    return offsets


def pan_offset(home, moving, direction):
    """One rigid translation must explain the visible launcher in every row."""
    def matches(n, start, end):
        x0, x1 = (n, 0) if direction < 0 else (0, n)
        w = 480 - n
        return shell.crop(home, x0, start, x0 + w, end) == shell.crop(moving, x1, start, x1 + w, end)

    offsets = [i for i in range(45, 176) if matches(i, 205, 240)]
    require(len(offsets) == 1 and matches(offsets[0], 36, 854),
            'desktop pan has split rows or an unrecognised translation')
    return direction * offsets[0]


def button_rgba(png):
    icon = pixels.blanco_icon(png, pixels.CLOSE_ICON, 48)
    require(sha(icon) == 'ee97079a0c904e3ac142a2896ea675598fb18592561873f0e49197efc1436d58',
            'wrong decoded Blanco button')
    return icon


# SwipeSwitcherButtonStyle first adds 20/255 white (brightness 1.08).
# Undo that blend to predict the edit-mode card at brightness 0.5.
DIMMED = bytes((max(0, p - 20)*128 + 117)//235 for p in range(256))


# PR1.3 MNavigationBar paints a separate shadow over the dimmed tasks.
# Its first rows are hard to detect against a black Calculator card.
EDIT_ROWS = {y: bytes((p*(255-a)+127)//255 for p in DIMMED)
             for y, a in enumerate(pixels.EDIT_ALPHA, pixels.EDIT_TOP-len(pixels.EDIT_ALPHA))}


def check_button(icon, before, tile):
    require(len(icon) == 48*48*4 and len(before) == len(tile) == 48*48*3, 'missing button pixels')
    for i in range(48*48):
        alpha = icon[4*i+3]
        for c in range(3):
            base = DIMMED[before[3*i+c]]
            predicted = (icon[4*i+c]*alpha + base*(255-alpha) + 127)//255
            # Fully opaque pixels do not depend on card rounding.
            require(abs(predicted-tile[3*i+c]) <= (0 if alpha == 255 else 1),
                    'wrong close button blend or shadow at '+str(divmod(i, 48)))


def fixed_card_spans(y, begin=0, end=480):
    # PR1.3 Clock uses 384 px hand images. The longest nontransparent
    # radius is 185.51 px. The 216/480 preview scale gives 84 px, plus
    # two for filtering and pixel centres. Avoid masking the close button
    # and surrounding card corners with the bounding box of the dial.
    remaining = 86**2 - (y-172)**2
    areas = ((begin, end),)
    if remaining >= 0:
        half = math.isqrt(remaining)
        areas = ((begin, min(end, 358-half)), (max(begin, 359+half), end))
    for left, right in areas:
        if left < right:
            yield slice(y*1440+left*3, y*1440+right*3)


def card_edit(icon, normal, first, second, done, returned):
    """Check paint outside as well as inside all three close buttons."""
    # PR1.3 SwipeDetailviewButtonCloseButton uses the 4.8 mm (48 px)
    # Blanco icon at 254 dpi. Its centre is opaque. The complete tile
    # includes 250 partially transparent pixels above a different backing
    # on each card. Check both the source glyph and the final composite.
    core = 'e6676a60fb64533a2b505ea872d7db2e3ffcd827b7aafbd411c3e349761b46b1'
    buttons = ((214, 76, '9d46382c310305eeba38f12b0c6dc4d9d1658e754ea8ca9331e00990c77d8938'),
               (450, 76, '4448b8b2d40a4ccf51f7a915a8a412d979b20381b5fb2dcf3fb38ce2fd988a07'),
               (214, 464, '6e2b82679c01374a9617110b181f05bbb5cd9bd6614575de9275b74907f4d972'))
    for x, y, digest in buttons:
        before = shell.crop(normal, x-24, y-24, x+24, y+24)
        for frame in (first, second):
            tile = shell.crop(frame, x-24, y-24, x+24, y+24)
            check_button(icon, before, tile)
            require(sha(shell.crop(frame, x-16, y-16, x+16, y+16)) == core and sha(tile) == digest,
                    'wrong close button, outline or backing')
        # Check all pixels just outside the original 48 px button, including
        # the gutter above the card and the area to the right of the button.
        for row in range(y-32, y+33):
            for col in range(x-32, min(480, x+33)):
                if y-24 <= row < y+24 and x-24 <= col < x+24:
                    continue
                i = (row*480+col)*3
                require(all(abs(DIMMED[normal[j]]-first[j]) <= 1 for j in range(i, i+3)),
                        'outside shadow or stale close-button backing')
    # Only the hands of the live Clock can change on a stationary card.
    for y in range(36, 854):
        for span in fixed_card_spans(y):
            require(normal[span] == done[span] == returned[span], 'card did not repaint on exit')
            require(first[span] == second[span], 'card shadow changed while idle')
    for x, y in ((14, 60), (250, 60), (14, 448)):
        for row in range(y, min(y+368, pixels.EDIT_TOP)):
            dimmed = EDIT_ROWS.get(row, DIMMED)
            end = x + (171 if row < y+45 else 216)
            for span in fixed_card_spans(row, x, end):
                require(all(abs(dimmed[p] - q) <= 1 for p, q in zip(normal[span], first[span], strict=True)),
                        'undimmed rectangle around a task or its close button')


def app_translation(moving, settled, milli):
    """Prove unscaled, upright content throughout the visible app, including the bottom edge."""
    dx = int(milli/1000)
    fraction = abs(milli) % 1000
    require(60 <= abs(dx) <= 335 and len(moving) == len(settled) == 480*854*3,
            'no partial side entrance')
    # Use the same subpixel position for every row. A per-pixel range
    # between adjacent texels can hide a full column of horizontal shear.
    # Exclude two columns of boundary filtering at either side of the quad.
    x = max(dx, 0) + 2
    src = x - dx
    width = 480 - abs(dx) - 4
    step = -1 if dx > 0 else 1
    pixels = shell.crop(moving, x, 36, x+width, 854)
    left = shell.crop(settled, src, 36, src+width, 854)
    right = shell.crop(settled, src+step, 36, src+width+step, 854)
    require(sum(abs(a-b) > 32 for a, b in zip(left, right, strict=True)) > 500,
            'insufficient visible application detail')
    require(all(abs((actual-a)*1000 - (b-a)*fraction) <= 3000
                for actual, a, b in zip(pixels, left, right, strict=True)),
            'scaled, shifted, stale or split application content')


def steady_entry(gaps):
    # Apply the same stall limit to the original swaps and the matched
    # flips. A correct easing curve alone cannot rule out skipped ticks.
    return bool(gaps) and max(gaps) <= 42000 and sum(t > 25000 for t in gaps) <= 2


def trajectory(points, direction, sample=None, *, handoff=None):
    """Times are in microseconds, signed window positions in thousandths of a pixel."""
    # Only the original crossFadeTo may fast-forward the current group.
    # Match the last submitted translation exactly to that native call.
    # Boosted cold launches reach crossFadeTo sooner (~98-128 ms vs ~196 ms),
    # so only the cut-early floor uses 7 swaps / 5 positions / 85 ms.
    cut = handoff is not None and handoff['state'] == 2 and points and handoff['swap'] == points[-1][0]-1
    require((7 if cut else 16) <= len(points) <= 32 and points[0][2] == direction*480000 and not points[-1][2],
            'incomplete Swipe trajectory')
    require(all(b[0] == a[0]+1 for a, b in zip(points, points[1:])),
            'missing compositor swaps')
    if sample is not None:
        require(sum((n, int(x/1000)) == sample for n, _, x in points) == 1, 'unmatched display sample')
    visible = [(n, t, x*direction) for n, t, x in points[1:-1]]
    distances = [x for _, _, x in visible]
    positions = len(set(distances))
    elapsed = [(t-points[0][1]) & 0xffffffff for _, t, _ in points]
    minimum = min(14, max(5, elapsed[-1]//16000 - 2)) if cut else 14
    require(positions >= minimum and min(distances) > 0 and max(distances) <= 480000 and
            distances == sorted(distances, reverse=True), 'sparse, wrong or reversing side entry')
    require(elapsed == sorted(set(elapsed)) and (85000 if cut else 265000) <= elapsed[-1] <= 335000 and
            steady_entry([b-a for a, b in zip(elapsed, elapsed[1:])]),
            'stalled or instantaneous entry')
    # Qt evaluates the animation at integer milliseconds. Recover the
    # nearest tick from each position independently of rendering latency.
    # A time-only comparison also accepts OutQuart. Allow one thousandth
    # for the float matrix and one for truncation in motion_quad.h.
    for serial, t, x in visible:
        tick = round(300 * (1 - (x/480000)**0.2))
        expected = 480000 * (1-tick/300)**5
        observed = ((t-points[0][1]) & 0xffffffff)/1000
        require(abs(x-expected) <= 2 and abs(observed-tick) <= 35,
                f'entry disagrees with the stock easing curve at swap {serial} '
                f'({x/1000:.3f} px, tick {tick} ms, swap {observed:.3f} ms)')
    return dict(positions=positions, to_subpixel_us=elapsed[-1])


def continuous_entries(text, capture=None, *, clock=None):
    """Link the unpaused Clock and Contacts swaps to completed KMS flips."""
    streams = {name: ([], []) for name in ('clock', 'contacts')}
    clock_fades = []
    fade_pages = []
    for line in text.splitlines():
        if line.startswith('WM flow='):
            row = re.fullmatch(r'WM flow=(clock|contacts) swap=(\d+) us=(\d+) milli=(-?\d+) tag=(\d+)', line)
            require(row, 'malformed entry trace')
            streams[row[1]][0].append(tuple(map(int, row.groups()[1:])))
        elif line.startswith('WM shown='):
            row = re.fullmatch(r'WM shown=(clock|contacts) flip=(\d+) read=(\d+) us=(\d+) tag=(\d+) ok=1', line)
            require(row, 'unverified active page')
            streams[row[1]][1].append(tuple(map(int, row.groups()[1:])))
        elif line.startswith('WM fade=clock '):
            row = re.fullmatch(r'WM fade=clock swap=(\d+) us=(\d+) milli=0 tag=(\d+) sum=(\d+)', line)
            if row:
                clock_fades.append(tuple(map(int, row.groups())))
        elif line.startswith('WM fade_page='):
            row = re.fullmatch(r'WM fade_page=(\d+) us=(\d+) tag=(\d+) sum=(\d+) ok=1', line)
            if row:
                fade_pages.append(tuple(map(int, row.groups())))

    results = {}
    last_swap = last_flip = 0
    for name, (swaps, flips) in streams.items():
        handoff = clock if name == 'clock' else None
        path = trajectory([point[:3] for point in swaps], 1, handoff=handoff)
        require(flips and swaps[0][0] > last_swap and flips[0][0] > last_flip and
                all(0 <= point[1] < 2**32 and 0 <= point[-1] < 2**32 for point in swaps+flips) and
                all(0 <= end < 2**32 and 0 < ((end-read) & 0xffffffff) < 4000000
                    for _, read, end, _ in flips) and
                all(b[0] == a[0]+1 and 0 < ((b[1]-a[1]) & 0xffffffff) < 4000000 and
                    0 < ((b[2]-a[2]) & 0xffffffff) < 4000000
                    for a, b in zip(flips, flips[1:])), 'inconsistent entry sequence '+name)
        last_swap, last_flip = swaps[-1][0], flips[-1][0]
        # Allow icon feedback before the first full-screen transform.
        # A 16 ms Qt update can overtake the preceding one at 60 Hz.
        # Never count two flips for one swap or bridge a missing page.
        matches = []
        # Only a page acquired after the swap can contain its pixels.
        # Apply the latency bound to the completed flip, including queue time.
        for flip, read, end, tag in flips:
            candidates = [(i, (end-start) & 0xffffffff) for i, (_, start, _, src) in enumerate(swaps)
                          if (not matches or i > matches[-1][0]) and
                          tag == src and
                          0 < ((read-start) & 0xffffffff) < ((end-start) & 0xffffffff) <= 50000]
            if candidates:
                i, lag = candidates[0]
                matches.append((i, flip, end, lag, tag))
        require(matches, 'missing, stalled or reordered active pages '+name)
        gaps = [(b[2]-a[2]) & 0xffffffff for a, b in zip(matches, matches[1:])]
        # Over a 300 ms entry, allow a single 16 ms tick to coalesce
        # with its neighbour. The final sampled RGB must still arrive.
        passed = (len({m[4] for m in matches}) >= 14 and len(matches) >= len(swaps)-1 and
                  matches[0][0] <= 1 and matches[-1][4] == swaps[-1][3] and
                  swaps[matches[-1][0]][2] <= 1000 and steady_entry(gaps) and
                  all(1 <= b[0]-a[0] <= 2 and b[1] == a[1]+1 for a, b in zip(matches, matches[1:])))
        if not passed:
            if name == 'clock' and len(swaps) >= 2 and matches[0][0] == 0 and matches[-1][0] == len(swaps)-2:
                matched_idx = {m[0] for m in matches}
                skipped = [i for i in range(len(swaps)-1) if i not in matched_idx]
                dups_only = len(skipped) <= 1 and all(i > 0 and swaps[i][3] == swaps[i-1][3] for i in skipped)
                next_fade = next((f for f in clock_fades
                                  if f[0] == swaps[-1][0]+1 and f[2] != swaps[-1][3]
                                  and 0 < ((f[1]-swaps[-1][1]) & 0xffffffff) < 16667), None)
                fade_flip = next((p for p in fade_pages
                                  if next_fade is not None and p[0] == matches[-1][1]+1 and p[2] == next_fade[2]
                                  and 0 < ((p[1]-next_fade[1]) & 0xffffffff) <= 85000
                                  and 0 < ((p[1]-matches[-1][2]) & 0xffffffff) <= 42000), None)
                if (dups_only and next_fade is not None and fade_flip is not None and
                        len({m[4] for m in matches}) >= 14 and swaps[matches[-1][0]][2] <= 1000 and
                        all(1 <= b[0]-a[0] <= 2 and b[1] == a[1]+1 for a, b in zip(matches, matches[1:])) and
                        steady_entry(gaps + [(fade_flip[1]-matches[-1][2]) & 0xffffffff])):
                    raise ValueError('terminal clock swap coalesced into crossfade')
            raise ValueError('missing, stalled or reordered active pages '+name)
        if capture is not None:
            lag_by_swap = {i: lag for i, _, _, lag, _ in matches}
            capture.flips[name] = [((t-swaps[0][1]) & 0xffffffff, x, lag_by_swap.get(i))
                                   for i, (_, t, x, _) in enumerate(swaps)]
        results[name] = dict(**path, swaps=len(swaps), pages=len(matches), last_flip=last_flip,
                             max_lag_us=max(m[3] for m in matches), max_gap_us=max(gaps))
    return results


def battery_fill(icon):
    """Return the icon with a valid solid charging bar removed, or None."""
    # PR1.3 alternates between the current level and a full 19 x 10 bar.
    # Allow an intermediate level only inside the original outline. Reject
    # holes, uneven rows, missing frame or changes to the adjacent signal.
    ink = icon[(10*65+5)*3:(10*65+6)*3]
    if min(ink) < 200:
        return None
    row = icon[(10*65+9)*3:(10*65+28)*3]
    width = next((x for x in range(19) if row[x*3:x*3+3] == bytes(3)), 19)
    expected = ink*width + bytes(3*(19-width))
    blank = bytearray(icon)
    for y in range(10, 20):
        start = (y*65+9)*3
        if any(abs(a-b) > 2 for a, b in zip(icon[start:start+57], expected, strict=True)):
            return None
        blank[start:start+57] = bytes(57)
    return bytes(blank), width


def same_icon(actual, reference, charging):
    def matches(a, b):
        return all(abs(x-y) <= 2 for x, y in zip(a, b, strict=True))

    if matches(actual, reference):
        return True
    if charging:
        a, b = battery_fill(actual), battery_fill(reference)
        return a and b and max(a[1], b[1]) == 19 and matches(a[0], b[0])
    return False


def status_bar(moving, earlier, later, *, battery, clock, charging=False):
    """Require the exposed glyphs and the blank band above a fullscreen client."""
    for start, end, shown in ((0, 65, battery), (65, 410, False), (410, 480, clock)):
        region = shell.crop(moving, start, 0, end, 36)
        if not shown:
            require(not any(region), 'duplicated or ghost status graphics')
            continue
        # The minute or charging level can change during an entrance.
        refs = (shell.crop(frame, start, 0, end, 36) for frame in (earlier, later))
        require(sum(v > 80 for v in region) >= 200 and
                any(same_icon(region, ref, charging and start == 0) for ref in refs),
                'missing, stale or inverted status glyphs')


def charging_observed(text):
    # ContextKit takes one sample on startup. The gauge can change
    # before sysuid paints. The independent readings checked by
    # verify.check_power also bracket the entire replay.
    states = re.findall(r'^POWER bq27411-\d+ capacity=\d+ voltage_uV=\d+ current_uA=-?\d+ '
                        r'temp_dC=-?\d+ status=(.+)$', text, re.M)
    return bool(re.search(r'^CONTEXT verified capacity=\d+ charging=1$', text, re.M) or
                len(states) >= 2 and states[0] == states[-1] == 'Charging')


def menu_status(frames, *, charging):
    # Bracket each sample with its neighbours on which the whole bar
    # is exposed. A fullscreen app can legitimately hide the clock.
    targets = {label for group in MENU_FRAMES for label in group}
    visible = [label for label in SHOTS if label in targets or label in LAUNCHER]
    for before, label, after in zip(visible, visible[1:], visible[2:]):
        if label not in targets:
            continue
        try:
            status_bar(frames[label], frames[before], frames[after], battery=True, clock=True, charging=charging)
        except ValueError as exc:
            raise ValueError(f'{label} between {before} and {after} {exc}') from exc


def swipe_style(swipe):
    """Read the defaults and alpha ramp from this build's original PR1.3 extension."""
    import compositor
    require(swipe and sha(swipe) == compositor.ORIGINALS[compositor.SWIPE], 'wrong Swipe reference')
    # MCompositeManager::config defaults for home-zoom and home-dim.
    zoom, dim = struct.unpack_from('<dd', swipe, 0x10f28)
    # MDropShadowEffect::genPrecomputedTexture expands these 22 alpha
    # levels along one axis. Only the verifier needs to read the table.
    return zoom, dim, swipe[0x209a0:0x209a0+22]


# The fourth state is a separate repaint of the caption below the icon.
CAPTION_ONLY = 3


def caption_channel(c):
    # Qt 4's divide-by-255 approximation differs from nearest at c=253.
    product = c * 191
    return (product + (product >> 8) + 128) >> 8


def button_feedback(text, serial):
    """Identify the pressed state from Home itself, never from the scanout under test."""
    rows = re.findall(r'^WM button=(.*)$', text, re.M)
    sample = len(rows) == 1 and re.fullmatch(
        rf'{serial} full=(\d+) half=(\d+) quarter=(\d+)(?: caption=(\d+))?', rows[0])
    require(sample, 'missing original launcher button for this swap')
    # Each value is the largest channel error over the entire unscaled
    # button. The pinned icon and caption both include white pixels.
    # Older records can prove only a uniform state.
    errors = tuple(int(value) for value in sample.groups() if value is not None)
    expected = ((0, 128, 192, 64), (128, 0, 64, 128), (192, 64, 0, 192), (64, 128, 192, 0))
    require(0 in errors and errors == expected[errors.index(0)][:len(errors)],
            'inconsistent Home press feedback')
    return errors.index(0)


def backdrop(moving, home, milli, style, pressed=0, *, scroll=0):
    """Check the exposed Home independently of the app's translation."""
    zoom, dim, alpha = style
    width = abs(milli)/1000
    progress = 1 - width/480
    scale = 1 + (zoom - 1)*progress
    light = 1 + (dim - 1)*progress
    edge = round(width)
    require(60 <= edge <= 336 and len(moving) == len(home) == 480*854*3, 'invalid exposed Home')
    icon_level = 0 if pressed == CAPTION_ONLY else pressed
    opacity = 1/(1 << icon_level)
    home = bytearray(home)
    # The overflowing launcher shows a transient vertical scrollbar in the
    # rightmost ten columns. Its timeout is independent of the entry.
    for y in range(36, 854):
        begin = 3*(480*y + 470)
        home[begin:begin+30] = bytes(30)
    if pressed:
        # Apply the observed opacity inside Calculator's tile using the same
        # PR1.3 grid geometry as the C sampler and replay steps.
        left, top, width, height = launcher_grid.button_box('CALC', overlay=bool(scroll), scroll=scroll)
        caption = pressed == CAPTION_ONLY
        shade_button = bytes(caption_channel(c) if caption else c >> pressed for c in range(256))
        start = top + launcher_grid.BUTTON_CAPTION_Y if caption else top
        for y in range(start, top + height):
            begin = 3*(480*y + left)
            home[begin:begin+3*width] = home[begin:begin+3*width].translate(shade_button)
    home = bytes(home)

    def inverse(pixel, centre):
        v = (pixel - centre)/scale + centre
        index = math.floor(v)
        return index, v - index

    columns = []
    for distance in range(edge):
        x = edge-1-distance if milli > 0 else 480-edge+distance
        u, fx = inverse(x, 239.5)
        shade = 1 - alpha[distance]/255 if distance < len(alpha) else 1
        columns.append((x, u, fx, light*shade))
    shaded = detail = 0
    for y in range(36, 854):
        v, fy = inverse(y, 426.5)
        for distance, (x, u, fx, gain) in enumerate(columns):
            dst = (y*480+x)*3
            if not (0 <= u < 479 and 36 <= v < 853):
                require(not any(moving[dst:dst+3]), 'stale pixels outside scaled Home')
                continue
            # The scrollbar occupies source columns 470..479. Skip only
            # pixels that actually sample those columns (including the
            # fractional interpolation boundary), not column 469 itself.
            if u >= 470 or (u == 469 and fx > 0):
                continue
            pos = (v*480+u)*3
            for c in range(3):
                k = pos+c
                top = home[k]*(1-fx) + home[k+3]*fx
                bottom = home[k+1440]*(1-fx) + home[k+1443]*fx
                value = top*(1-fy) + bottom*fy
                if value > 80:
                    detail += 1
                    shaded += distance < len(alpha)
                require(abs(moving[dst+c] - value*gain) <= 3,
                        'incorrect Home zoom, dimming or window shadow')
    require(detail > 1000, 'insufficient exposed Home detail')
    return dict(home_scale=round(scale, 4), home_light=round(light, 4),
                button_opacity=opacity, caption_opacity=.75 if pressed == CAPTION_ONLY else opacity,
                shadow_channels=shaded)


class Capture:
    """Keep the verified bytes in memory for private export. Never reopen unverified files."""

    def __init__(self, swipe, button, masks, clock_target=False):
        self.clock_target = clock_target
        self.masks = masks
        self.style = swipe_style(swipe)
        self.button = button_rgba(button)
        self.pngs = {}
        self.paths = {}
        self.drag = []
        self.flips = {}
        self.edges = []


def black_splash(moving, milli):
    # The pinned Calculator JPEG has EXIF dimensions of 480x854, but
    # its actual SOF is a single black pixel. Verify the entire visible
    # quad. backdrop() checks every exposed Home pixel and the shadow.
    edge = round(milli/1000)
    require(60 <= edge <= 336 and len(moving) == 480*854*3 and
            not any(shell.crop(moving, edge, 0, 480, 854)), 'wrong Calculator splash')


def splash_handoffs(text, windows):
    """Correlate each booster, decoded pixmap and native fade to the verified target window."""
    events = re.findall(r'^EGL splash(.*)$', text, re.M)
    require(len(events) == 8, 'missing or unexpected stock splash')
    result = {}
    previous = 0
    for name, shape, role in (('calc', '1x1', 'MotionCalc'), ('clock', '854x480', 'MotionClock')):
        pid = re.findall(rf'^BOOSTED {role} /usr/bin/{name} pid=([1-9]\d*)$', text, re.M)
        source, *matches, fade = events[:4]
        events = events[4:]
        start = re.fullmatch(r'=(\d+) source=(\d+x\d+) swap=(\d+)', source)
        end = re.fullmatch(r'_fade=(\d+) state=([02]) swap=(\d+)', fade)
        require(start and end and pid == [start[1]] and start[2] == shape and
                int(end[1]) == int(windows[name], 16), 'wrong splash source or target '+name)
        ticks = [re.fullmatch(r'_match=1 swap=(\d+)', event) for event in matches]
        first, last = int(start[3]), int(end[3])
        require(all(ticks) and previous < first < last and
                first <= int(ticks[0][1]) <= int(ticks[1][1]) <= last, 'unmatched splash '+name)
        previous = last
        result[name] = dict(start=first, state=int(end[2]), swap=last)
    return result


def entrances(text, frames, capture, handoffs, *, scroll=0):
    results = {}
    require(text.count('WM button=') == 2, 'incorrect number of launcher button observations')
    for name, target, direction in (('opening_calc', 'zero', 1), ('raising_calc', 'resumed_calc', -1),
                                    ('opening_card', 'from_card', 1)):
        before = text.split(' label='+name+' ', 1)[0].rsplit('UI_TEST image=', 2)
        trace = re.findall(r'^WM sample=(\d+) x=(-?\d+) front=(\w+)$',
                           before[-2] if len(before) == 3 else '', re.M)
        require(len(trace) == 1 and trace[0][2] == ROLES[name], 'missing compositor sample '+name)
        serial, dx = map(int, trace[0][:2])
        require(dx * direction > 0, 'wrong side of entry '+name)
        path = re.findall(rf'^WM path={name} swap=(\d+) us=(\d+) milli=(-?\d+)$', text, re.M)
        points = [tuple(map(int, row)) for row in path]
        cold = name == 'opening_calc'
        handoff = handoffs['calc'] if cold else None
        results[name] = dict(dx=dx, **trajectory(points, direction, (serial, dx), handoff=handoff))
        capture.paths[name] = [((t-points[0][1]) & 0xffffffff, x, n == serial) for n, t, x in points]
        milli = next(x for n, _, x in points if n == serial)
        if cold:
            black_splash(frames[name], milli)
        else:
            app_translation(frames[name], frames[target], milli)
        if target != 'from_card':
            home = frames['closed' if direction > 0 else 'calc_home']
            pressed = button_feedback(before[-2], serial)
            results[name].update(backdrop(frames[name], home, milli, capture.style, pressed, scroll=scroll))
    require(sum(data.get('shadow_channels', 0) for data in results.values()) >= 300,
            'insufficient window shadow detail')
    charging = charging_observed(text)
    status_bar(frames['clock'], frames['calc_home'], frames['contacts'],
               battery=True, clock=True, charging=charging)
    status_bar(frames['opening_calc'], frames['closed'], frames['calc_home'],
               battery=True, clock=False, charging=charging)
    status_bar(frames['raising_calc'], frames['calc_home'], frames['contacts'], battery=False, clock=True)
    status_bar(frames['opening_card'], frames['done_editing'], frames['from_card'],
               battery=True, clock=True, charging=charging)
    return results


def unlock_drag(text, capture=None):
    """Compare the lock window's own transform to the 395 px, 900 ms input."""
    points = []
    for line in text.splitlines():
        if line.startswith('WM drag='):
            row = re.fullmatch(r'WM drag=(\d+) us=(\d+) milli=(-?\d+)', line)
            require(row, 'malformed unlock trace')
            points.append(tuple(map(int, row.groups())))
    require(32 <= len(points) <= 64 and 0 < points[0][1] <= 250000 and
            840000 <= points[-1][1] <= 910000 and points[-1][2] >= 350000,
            'late or incomplete first lock drag')
    require(all(x > 0 and abs(x - t*395/900) <= 24000 for _, t, x in points) and
            all(b[0] == a[0]+1 and 0 < b[1]-a[1] <= 50000 and 0 <= b[2]-a[2] <= 24000
                for a, b in zip(points, points[1:])), 'lock drag detached from input')
    if capture is not None:
        capture.drag = [(t, x) for _, t, x in points]
    return dict(first_us=points[0][1], first_px=round(points[0][2]/1000, 1),
                last_px=round(points[-1][2]/1000, 1), swaps=len(points))


EDGE_STROKES = (('calc', -385, 0), ('calc', 0, 178), ('calc', 385, 0),
                ('clock', 385, 0), ('contacts', 385, 0), ('contacts', 0, -650))


def _signed_us(a, b):
    return ((a - b + (1 << 31)) & 0xffffffff) - (1 << 31)


def _capture_done_us(session, text, label):
    match = re.search(rf'^UI_TEST image=(\d+) label={re.escape(label)} ', text, re.M)
    if not match or not (session / 'trace.bin').is_file():
        return None
    target_idx = int(match.group(1))
    for event in replay_trace.decode(replay_trace.read(session)):
        if event.get('kind') == 'image' and event.get('index') == target_idx:
            return event['us']
    return None


def check_clock_target(text, events, *, required):
    """Only bridges with the Clock guard may report a settled launcher."""
    records = re.findall(r'^WM clock_target(.*)$', text, re.M)
    if not required:
        require(not records, 'unexpected Motion Clock target')
        return
    match = len(records) == 1 and re.fullmatch(
        r'=(\d+) y=(\d+) page=(\d+) stable_ms=(\d+) wait_ms=(\d+)', records[0])
    require(match, 'missing or duplicate Motion Clock target')
    x, y, page, stable, wait = map(int, match.groups())
    order = re.findall(r'^UI_TEST image=\d+ label=(resumed_calc|clock) |^(WM clock_target)', text, re.M)
    require(order == [('resumed_calc', ''), ('', 'WM clock_target'), ('clock', '')] and
            (x, y) == launcher_grid.tile('CLOCK_APP', overlay=True) and 250 <= stable <= wait <= 900,
            'misplaced, late or moving Motion Clock target')
    # The validated trace pairs its image indices with these same UI_TEST lines.
    first, last = SHOTS.index('resumed_calc'), SHOTS.index('clock')
    bounds = [e['seq'] for e in events if e['kind'] == 'image' and e['index'] in (first, last)]
    require(len(bounds) == 2, 'missing Motion Clock images')
    steps = [e for e in events if e['kind'] == 'step' and bounds[0] < e['seq'] < bounds[1]]
    # RETRACT, MINIMIZE, STROKE, LAUNCH, IMAGE. No second tap or gesture.
    require([e['action'] for e in steps] == [12, 7, 3, 6, 0], 'wrong Motion Clock gesture order')
    drag, tap = steps[2:4]
    home = next((int(w, 16) for _, label, _, w, _ in replay_trace.SHOTS.findall(text) if label == 'home'), 0)
    pages = [e for e in events if e['kind'] == 'page' and drag['seq'] < e['seq'] < tap['seq']]
    # These script times are relative to a common origin. A late drag can
    # overlap the nominal 700 ms gap. Compare the completed page separately,
    # allowing only one tick of the bridge's integer millisecond clock.
    require(home and drag['window'] == tap['window'] == home and tap['step'] == drag['step'] + 1 and
            tap['us'] - drag['us'] >= max(700, wait) * 1000 and pages and pages[-1]['update'] == page and
            drag['us'] < pages[-1]['us'] <= tap['us'] - max(250, stable - 1) * 1000,
            'wrong page or unsettled Motion Clock gesture')


def check_splash_decoder(text):
    """Check both mapped plugins. Only the independently sampled pixmap fixes the pixel reference."""
    program = compositor.PROGRAM
    ui.client_owners(text, {
        'Compositor': (program, 'libmcompositor.so.1'),
        'MotionAmJpeg': (program, '/'+compositor.PLUGINS+'/libamjpegplugin.so'),
        'MotionQtJpeg': (program, '/'+compositor.JPEG),
    })
    require(0 <= text.find('UI_TEST image=19 label=resumed_calc ') < text.find('PROCESS MotionAmJpeg ') <
            text.find('PROCESS MotionQtJpeg ') < text.find('UI_TEST image=20 label=clock front=clock '),
            'wrong Clock splash decoder or sample outside Clock launch')


def fade_trace(text, handoffs, frames, *, capture_done_us=None, overlay=False):
    """Check the native crossFadeTo after each translation, up to direct scanout."""
    streams = {'opening_calc': [], 'clock': []}
    pages = []
    for line in text.splitlines():
        if line.startswith('WM fade_page='):
            row = re.fullmatch(r'WM fade_page=(\d+) us=(\d+) tag=(\d+) sum=(\d+) ok=1', line)
            require(row, 'unverified crossfade page')
            pages.append(tuple(map(int, row.groups())))
        elif line.startswith('WM fade'):
            row = re.fullmatch(r'WM fade=(opening_calc|clock) swap=(\d+) us=(\d+) milli=0 tag=(\d+) sum=(\d+)', line)
            require(row, 'malformed or displaced crossfade')
            streams[row[1]].append(tuple(map(int, row.groups()[1:])))
    results = {}
    # Native grid of each pinned PR1.3 JPEG at rest. The Calculator
    # splash decodes to a single black pixel, Clock to an 854 x 480 image.
    previous = 0
    clock = (232771493, 957618) if overlay else (3411247788, 957723)
    for name, app, target, source in (('opening_calc', 'calc', 'zero', (2228549333, 0)),
                                      ('clock', 'clock', 'clock', clock)):
        rows, handoff = streams[name], handoffs[app]
        path = re.findall(rf'^WM (?:path|flow)={name} swap=(\d+) us=(\d+) milli=(-?\d+)(?: tag=\d+)?$', text, re.M)
        require(rows and path and tuple(map(int, path[-1][:2])) == rows[0][:2] and
                handoff['start'] < int(path[0][0]) <= handoff['swap'] and
                all(b[0] == a[0]+1 and 0 < ((b[1]-a[1]) & 0xffffffff) <= 420000
                    for a, b in zip(rows, rows[1:])), 'detached splash transition '+app)
        start = handoff['swap']+1-rows[0][0]
        require(0 <= start < len(rows) and all(r[2:] == source for r in rows[:start+1]),
                'incorrect initial splash '+app)
        swaps = rows[start:]
        rgb = frames[target]
        grid = b''.join(rgb[i:i+3] for y in range(42, 854, 23)
                        for x in range(1, 480, 13) for i in ((y*480+x)*3,))
        goal = sum(grid)
        span = goal-source[1]
        # One level per lit channel for the last GL blend. The moving
        # clock hands can change the settled reference during the read.
        tolerance = len(grid)-grid.count(0)
        times = [(t-swaps[0][1]) & 0xffffffff for _, t, _, _ in swaps]
        require(13 <= len(swaps) <= 24 and 215000 <= times[-1] <= 285000 and
                steady_entry([b-a for a, b in zip(times, times[1:])]) and
                abs(swaps[-1][3]-goal) <= tolerance and abs(span) >= 20000,
                'incomplete or stalled crossfade '+app)
        elapsed = [(v-source[1])*250000/span for _, _, _, v in swaps]
        require(all(0 <= t < 2**32 and 0 <= tag < 2**32 for _, t, tag, _ in swaps) and
                all(abs(u-t) <= 35000 for u, t in zip(elapsed, times, strict=True)) and
                all(b >= a for a, b in zip(elapsed, elapsed[1:])) and
                len({tag for _, _, tag, _ in swaps}) >= 13, 'wrong crossfade intensity '+app)
        flips = [p for p in pages if 0 < ((p[1]-rows[0][1]) & 0xffffffff) < 510000]
        # Clock may sit at zero displacement waiting for its first
        # application damage. A static splash generates no new flips.
        # Time the active fade from its first changing pixel onwards.
        require(flips and flips[0][0] > previous and pages[:len(flips)] == flips and
                all(b[0] == a[0]+1 and 0 < ((b[1]-a[1]) & 0xffffffff) <=
                    (420000 if a[2:] == source and ((swaps[0][1]-a[1]) & 0xffffffff) <= 420000 else 42000)
                    for a, b in zip(flips, flips[1:])), 'missing crossfade flip '+app)
        previous = flips[-1][0]
        del pages[:len(flips)]
        matches = []
        for i, (_, end, tag, value) in enumerate(flips):
            if not matches and (tag, value) == source:
                continue
            # The final unredirected application can replace the very
            # last GL page. Never accept it in the middle of the fade.
            if i == len(flips)-1 and abs(value-goal) <= tolerance:
                continue
            match = next((j for j, (_, t, key, amount) in enumerate(swaps)
                          if (not matches or matches[-1] < j) and (tag, value) == (key, amount)
                          and 0 < ((end-t) & 0xffffffff) <= 85000), None)
            require(match is not None, 'crossfade page without a matching swap '+app)
            matches.append(match)
        # Allow matches[0] <= 4 only when boosted opening_calc cuts under
        # 120 ms AND trace.bin confirms UI_TEST image=15 finished overlapping
        # the fade start within +/-25 ms of the first matched swap.
        entry_us = (int(path[-1][1]) - int(path[0][1])) & 0xffffffff
        overlap = (name == 'opening_calc' and entry_us < 120000 and
                   capture_done_us is not None and
                   0 < ((capture_done_us - swaps[0][1]) & 0xffffffff) < 120000 and
                   bool(matches) and
                   abs(_signed_us(swaps[matches[0]][1], capture_done_us)) <= 25000)
        first_limit = 4 if overlap else 2
        require(len(matches) >= max(11, len(swaps)-4) and matches[0] <= first_limit and
                matches[-1] >= len(swaps)-3 and
                all(b-a <= 2 for a, b in zip(matches, matches[1:])),
                'insufficient intermediate crossfade pages '+app)
        results[app] = dict(swaps=len(swaps), intermediates=len(matches), duration_us=times[-1],
                            last_flip=previous)
    require(not pages, 'extra crossfade page')
    return results


def grid_tag(rgb):
    """The body grid from motion_tag.h in a verified upright RGB readback."""
    tag = 2166136261
    for y in range(42, 854, 23):
        for x in range(1, 480, 13):
            i = (y*480+x)*3
            tag = (tag ^ int.from_bytes(rgb[i:i+3], 'big')) * 16777619 & 0xffffffff
    return tag


def edge_traces(text, windows, frames, capture=None):
    """Check every page from press, including exposures before the first moving swap."""
    records = iter(line for line in text.splitlines()
                   if line.startswith(('WM edge', 'WM page=', 'WM paint=', 'WM leave=', 'WM direct=')))
    results = []
    last_flip = last_swap = 0
    # Reuse the same body after retracting from the top. Only Clock has
    # live hands between the settled readback and the following press.
    references = ('zero', 'resumed_calc', 'resumed_calc', None, 'contacts', 'from_card')
    for (app, dx, dy), reference in zip(EDGE_STROKES, references, strict=True):
        window = windows[app]
        start = re.fullmatch(rf'WM edge={app} id={window} dx={dx} dy={dy} '
                             r'start=(\d+) probes=(\d+) tag=(\d+)', next(records, ''))
        # edge_watch.h starts with 27 columns and 45 rows, then excludes
        # 216 / 18 grid lines along the travel axis before filtering texels.
        max_probes = (27-12)*45 if dx else 27*(45-12)
        require(start and int(start[1]) > last_flip and 300 <= int(start[2]) <= max_probes,
                'missing edge press or insufficient application samples '+app)
        require(int(start[3]) < 2**32 and (not reference or int(start[3]) == grid_tag(frames[reference])),
                'application not restored before edge press '+app)
        before = int(start[1])
        swaps, pages, direct = [], [], []
        for line in records:
            if line.startswith('WM direct='):
                point = re.fullmatch(rf'WM direct=(\d+) id={window} tag=(\d+) exact=1', line)
                require(point and not swaps, 'unverified direct client before edge '+app)
                direct.append(tuple(map(int, point.groups())))
            elif line.startswith('WM paint='):
                point = re.fullmatch(r'WM paint=(\d+) us=(\d+) tag=(\d+)', line)
                require(point, 'malformed edge swap')
                swaps.append(tuple(map(int, point.groups())))
            elif line.startswith('WM page='):
                point = re.fullmatch(r'WM page=(\d+) read=(\d+) us=(\d+) tag=(\d+) cover=(\d+) ok=1', line)
                require(point, f'unverified active page {len(pages)+1} during {app} edge drag')
                pages.append(tuple(map(int, point.groups())))
            else:
                break
        else:
            raise ValueError('missing edge release '+app)
        end = re.fullmatch(r'WM edge_end=(\d+) pages=(\d+) checked=(\d+) redirect=1 release=1', line)
        require(end and 20 <= int(end[1])-before == int(end[2]) <= 55 and
                4 <= len(pages) == int(end[3]) <= int(end[2]), 'incomplete edge page trace '+app)
        require(4 <= len(swaps) <= 32 and swaps[0][0] > last_swap and
                0 < swaps[0][1] < swaps[-1][1] <= 250000 and
                all(b[0] == a[0]+1 and b[1] > a[1] for a, b in zip(swaps, swaps[1:])) and
                all(tag < 2**32 for _, _, tag in swaps), 'invalid edge swap order '+app)
        # Read and swap wakeups can cross, and identical paints can coalesce.
        # Every composed flip needs a distinct earlier swap. Before the
        # first swap the fullscreen client can still update directly. Its
        # independently checked pixels must be the ones Swipe picks up.
        require(len(direct) <= len(pages)-4, 'missing composed edge pages '+app)
        pairs = []
        previous = finished = 0
        for i, (flip, read, us, tag, coverage) in enumerate(pages, 1):
            where = f'{app} ({dx}, {dy}) page {i}, flip {flip}'
            require(flip == before+i, f'missing or reordered {where}, expected flip {before+i}')
            require(previous < read <= 200000 and read < us and finished < us,
                    f'invalid edge timing for {where} (read {read} us, flip {us} us)')
            require(us-read <= 50000, f'late {where} ({us-read} us from read to flip, limit 50000 us)')
            require(960 <= coverage <= 1000,
                    f'application disappeared during {where} (sample match {coverage} per mille, minimum 960)')
            if i <= len(direct):
                require((read, tag) == direct[i-1] and read < swaps[0][1] and
                        (not reference or tag == int(start[3])) and
                        (i < len(direct) or tag == swaps[0][2]), 'wrong direct application page for '+where)
                pairs.append((read, us, coverage))
                previous, finished = read, us
                continue
            match = next(((serial, t) for serial, t, rgb in swaps
                          if serial > last_swap and rgb == tag and 0 < us-t <= 50000), None)
            require(match, f'edge page without a matching compositor swap for {where} at {us} us')
            last_swap, painted = match
            pairs.append((painted, us, coverage))
            previous, finished = read, us
        require(previous >= 150000 and len({p[3] for p in pages}) >= 4 and
                all(b[1]-a[1] <= 50000 for a, b in zip(pairs, pairs[1:])),
                'stalled or truncated edge drag '+app)
        last_swap, last_flip = swaps[-1][0], int(end[1])
        if dy <= 0:
            require(next(records, '') == f'WM leave={app} id={window} mapped=1',
                    'wrong application after edge drag '+app)
        if capture is not None:
            capture.edges.append(pairs)
        results.append(dict(app=app, dx=dx, dy=dy, pages=int(end[2]), checked=len(pairs), direct=len(direct),
                            first_us=pairs[0][1], min_per_mille=min(v for _, _, v in pairs),
                            last_flip=last_flip))
    require(next(records, None) is None, 'unexpected edge trace')
    return results


def pan_trace(text):
    lines = re.findall(r'^WM pan (.*)$', text, re.M)
    match = len(lines) == 1 and re.fullmatch(
        r'frames=(\d+) positions=(\d+) left=(-?\d+) right=(-?\d+) jump=(\d+) splits=0 pages=(\d+)', lines[0])
    require(match, 'missing pan evidence or split launcher rows')
    count, positions, left, right, jump, pages = map(int, match.groups())
    require(pages == count, 'missing or stale active page during pan')
    require(60 <= positions <= count and positions <= right-left+1 and
            -350 <= left <= -180 and 0 <= right <= 350 and 0 < jump <= 45,
            'incomplete, discontinuous or stationary desktop pan')
    return dict(frames=count, positions=positions, left=left, right=right, max_jump=jump, pages=pages)


# Calculator, Office, Feeds and Notes occupied the complete fifth row in
# the earlier verified launcher. Their icons and captions are unchanged.
CALC_ROW = '24b6bcf1019a57ebad38630f92630df519b7bf2c9dc5f35927681066c3e9c8dc'
# PR1.3 icon-l-user-guide.png composited over black at native resolution.
GUIDE_ICON = '0c3829cdc3911d80ac76a4f0ab5bec08fbf90e957b594b9a3e1266d349901936'
SCROLLED_HOME = ('closed', 'calc_home')


def check_scrolled_launcher(frames, scroll):
    require(scroll in launcher_grid.SCROLLS, 'invalid Home offset')
    actual, restored = (ui.home_clean(frames[k], scroll=scroll) for k in SCROLLED_HOME)
    require(actual[36*1440:] == restored[36*1440:], 'failed to restore the scrolled launcher')
    ui.check_scroll_overlap(actual, ui.home_clean(frames['home']), scroll)
    _, y, _, _ = launcher_grid.cell_box('CALC', overlay=True)
    start = y - scroll
    require(sha(actual[start*1440:(start+launcher_grid.STEP_Y)*1440]) == CALC_ROW,
            'wrong scrolled Calculator row')
    x, y, width, height = launcher_grid.icon_box('GUIDE_APP', overlay=True)
    require(sha(shell.crop(actual, x, y-scroll, x+width, y-scroll+height)) == GUIDE_ICON,
            'wrong scrolled Guide icon')


def check_session(session, text, capture, *, game=True, terminal=False, bilinear=False, configured=False,
                  transfer_ms=0, overlay=False):
    locks = shell.check_desktop(text)
    require('EGL status_refresh=1' in text.splitlines(), 'no live status pixmap refresh')
    clients = ui.client_owners(text, CLIENTS)
    home_pid = re.findall(r'^X pid=\d+ Home pid=(\d+) bridge pid=\d+$', text, re.M)
    require(len(home_pid) == 1 and re.findall(r'^OWNER MotionSwitcher pid=(\d+) ', text, re.M) == home_pid,
            'unverified original switcher process')
    images = ui.replay_images(text, shots=SHOTS, roles=ROLES, locked_shots=('lock', 'locked_again'),
                              swipes=5, cancelled=0)
    windows, frames, bodies = {}, {}, {}
    scroll = ui.launcher_scroll(text, 'CALC', 'calc', SCROLLED_HOME) if overlay else 0
    top = tuple(k for k in LAUNCHER if not overlay or k not in SCROLLED_HOME)
    clocks = ui.clock_checks(text, images, 'final_home', configured_case='motion' if configured else None,
                             transfer_ms=transfer_ms)
    for label, window, _, rgb in ui.verified_frames(session, images, originals=capture.pngs,
                                                   clocks=clocks, bilinear=bilinear, overlay=overlay):
        role = ROLES[label]
        require(windows.setdefault(role, window) == window, 'replaced window '+label)
        if label in MENUS:
            shell.check_menu('menu', rgb, game=game, terminal=terminal, configured=configured, overlay=overlay)
        if label in ('zero', 'resumed_calc', 'clock'):
            apps.check_render('clock' if label == 'clock' else 'zero', rgb, overlay=overlay)
        if label in ('contacts', 'from_card'):
            shell.check_region('contacts', rgb)
        if label in ('home', 'lock', 'locked_again'):
            shell.check_render(label, rgb, game=game, terminal=terminal, overlay=overlay)
        bodies[label] = ui.body_digest(label, rgb, text, top)
        frames[label] = rgb
    require(len(set(windows.values())) == 4 and all(bodies[k] == bodies['home'] for k in top),
            'failed to restore the entire launcher')
    if overlay:
        check_scrolled_launcher(frames, scroll)
    menu_status(frames, charging=charging_observed(text))
    offsets = menu_motion(frames, capture.masks, overlay=overlay)
    menu_readbacks(text, offsets)
    pan = [pan_offset(frames['final_home'], frames['pan_left'], -1),
           pan_offset(frames['final_home'], frames['pan_right'], 1)]
    card_edit(capture.button, frames['switcher'], frames['editing_cards'], frames['editing_idle'],
              frames['done_editing'], frames['back_to_cards'])
    pinch = switcher_replay.check(text, windows['home'], frames, grid_tag, overlay=overlay)
    if overlay:
        check_splash_decoder(text)
    handoffs = splash_handoffs(text, windows)
    return dict(**locks, clients=clients, frames=len(images), pan_px=pan, menu_px=offsets, pinch=pinch,
                entrances=entrances(text, frames, capture, handoffs, scroll=scroll), pan_trace=pan_trace(text),
                fades=fade_trace(text, handoffs, frames, overlay=overlay,
                                 capture_done_us=_capture_done_us(session, text, 'opening_calc')),
                edges=edge_traces(text, windows, frames, capture),
                unlock_drag=unlock_drag(text, capture), continuous=continuous_entries(text, capture, clock=handoffs['clock']))


def check_timing(timing, replay):
    # Home is between minimising Contacts and restoring its task card.
    inward, outward = (replay['pinch'][name] for name in ('inward', 'outward'))
    leave, restore = replay['edges'][-2:]
    require(leave['last_flip'] <= inward['last_flip']-inward['pages'] and
            inward['last_flip'] < outward['last_flip']-outward['pages'] and
            outward['last_flip'] < restore['last_flip']-restore['pages'],
            'pinch pages outside the switcher visit')
    lock = timing['motion']['lock']
    require(lock['frames'] >= 32 and lock['p95_ms'] <= 25 and lock['over_25ms'] * 20 <= lock['frames'] - 1,
            f"uneven first lock drag ({lock['frames']} frames, P95 {lock['p95_ms']} ms, "
            f"{lock['over_25ms']} intervals over 25 ms)")
    pan = timing['motion']['home']
    require(timing['scanout']['synchronised'] and timing['checks'] >= replay['frames'] and
            timing['scanout']['flips'] >= replay['edges'][-1]['last_flip'] and
            timing['scanout']['flips'] >= replay['continuous']['contacts']['last_flip'] and
            pan['frames'] == replay['pan_trace']['frames'] and
            pan['span_us'] >= 2800000 and pan['submissions_per_second'] >= 50 and
            pan['p95_ms'] <= 25 and pan['over_25ms'] * 20 <= pan['frames'] - 1,
            'insufficient display coverage or uneven desktop pan')
    # A full FIFO can keep flipping at 60 Hz while the image lags behind.
    # Measure from the start of the source read to flip completion, before
    # the active-page probe. Exclude checks and PNG encoding from this span.
    for name in ('home', 'lock'):
        window = timing['motion'][name]
        queue = timing['queue'][name]
        require(queue['live'] == window['frames'] and 0 < queue['p95_ms'] <= 34 and
                queue['block_us']*20 <= window['span_us'], 'display backlog during '+name)
