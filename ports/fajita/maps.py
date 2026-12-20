"""PR1.3 Nokia Maps application, QML modules and offline resources."""
import json
from pathlib import Path
import re
import stat
import statistics

import probe_groups
from image import require, sha
import maps_globe as globe

_LOCK = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
FILES = _LOCK['maps_pack']
LATE = {name: dict(size=pin['size'], sha256=pin['sha256'])
        for name, pin in FILES.items() if name.startswith('lib/')}
ASSETS = {
    'usr/lib/qt4/imports/MapsPlugin/libMapsPlugin.so':
        'cbc0e0e1b965400cc74c2265c75acd38c01c7feb8ec7afdb6d325f71361f6157',
    'usr/lib/qt4/imports/odml/libODML.so':
        '14c8782f45baa49437980a24f4534d831053b4424c7e621e867e546cc4ad9706',
    'usr/lib/qt4/imports/com/nokia/meego/libmeegoplugin.so':
        '8120b0856f9ea38a9942259e3aa8955ddb6d8099008bb4853e91adc8fe17be39',
    'usr/lib/qt4/imports/com/nokia/extras/libmeegoextrasplugin.so':
        '31001bbf099073a4cf5ff81464f818cb37bfa9e5eca30b1d01b85c07cb39f37c',
    'usr/lib/qt4/imports/noasso/libqmlplugin-noa.so':
        '4155bbc7c6830618aa81ab822d294fef5e8d7d2fb5e0c11798cf436422d1154f',
    'usr/lib/qt4/imports/QtComponents/libqtcomponentsplugin.so':
        'e59124bcadada13d35c8d340270e7f901c5e4ef672f3045feec5106f02a58e54',
    'usr/lib/syncshareplugin/imports/libqtsyncshareplugin.so':
        'c540637982b76ece2223b54253465085e71588303f7d884f7412afa32aa86cd3',
    'usr/share/maps/images/maps_splash.png':
        'ce5591757e0e47e5e8687b8c50df39284685dc4cb016877a2c151afe7447f50e',
    'usr/share/maps/qml/MapsMain.qml':
        'd1be404fe41b57c5e009e4d55f17c19b3431e7ec7e019d93ba1083ae932657b2',
}
TREES = (
    '/usr/share/maps', '/usr/share/geoengine', '/usr/share/geoengine-mapwidget',
    '/usr/share/ovi/connector', '/usr/lib/qt4/imports/MapsPlugin',
    '/usr/lib/qt4/imports/odml', '/usr/lib/qt4/imports/com/nokia/meego',
    '/usr/lib/qt4/imports/com/nokia/extras', '/usr/lib/qt4/imports/com/nokia/odml',
    '/usr/lib/qt4/imports/noasso', '/usr/lib/qt4/imports/ovi/connector',
    '/usr/lib/qt4/imports/QtComponents', '/usr/lib/qt4/imports/QtMobility/location',
    '/usr/lib/syncshareplugin',
)


def _include_tree(retail, directory):
    for name, (_, mode, _) in sorted(retail.listing(directory).items()):
        path = directory.rstrip('/') + '/' + name
        if stat.S_ISDIR(mode):
            _include_tree(retail, path)
        elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            retail.include(path, executable=path.endswith('.so'))


def select(retail, chinese):
    for name, pin in FILES.items():
        retail.include(pin['source'], name, executable=not name.startswith('usr/lib/nokia-maps/'))
    for directory in TREES:
        _include_tree(retail, directory)


def verify(tree, meta, late):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    for name, pin in FILES.items():
        delayed = name in LATE
        present = (name in late) if delayed else (name in tree.rows)
        require(present == enabled, 'unexpected Maps input '+name)
        if not enabled:
            continue
        data = late[name] if delayed else tree.resolve(name)
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']) and
                len(data) == pin['size'] and sha(data) == pin['sha256'],
                'changed PR1.3 Maps input '+name)
    for name, digest in ASSETS.items():
        require((name in tree.rows) == enabled, 'unexpected Maps asset '+name)
        if enabled:
            require(meta['sources'].get(name) == dict(source='/'+name, sha256=digest) and
                    sha(tree.resolve(name)) == digest, 'changed PR1.3 Maps asset '+name)
    if not enabled:
        return
    probe = 'maps' in probe_groups.members(meta.get('probe')) or meta.get('probe') == 'maps_clean'
    require((b'WM maps=' in tree.resolve('bin/xbridge')) ==
            (b'/run/maps-viewed' in tree.resolve('init')) == probe, 'wrong Maps inspection')


MAPS_SHOTS = ('maps',)
# The original PR1.3 globe uses the same geography and chroma under its
# UTC-dependent lighting (a pinned 01:51 UTC run reproduced v113 exactly).
# The surrounding page stays byte-identical; the globe is checked with the
# pinned silhouette, spatial chroma reference, dynamic illumination model
# and the original 50% locked-account overlay.
MAPS_GLOBE = (95, 305, 385, 595)
PAGES = {
    'maps': '663c0e3e6cfc69743c17048c45b7445afdf97ba45839b4d2e928843e748e439a',
}
GLOBE_MASK = 'f27e79b2d88e84ef69fec52b013564e1dc7a8d1995e3bb45ec54c6eb77ba7177'
# Clean ordinary desktop first launch shows the original Ovi account page.
# Cancelling leaves the original 50% SSO overlay over the Home globe view.
ACCOUNT_BODY = 'bc5489bfb65a7d986ceaaa330bc82e3c385d0f0d6d0fa12fdb6b259254ad49b1'
LOCKED_PAGE = 'bbc5f2a51325d787069ccdf3f94217ef52b4d6151d44f124cb1d5dfe2a3874da'
CLEAN_SHOTS = ('maps_account', 'maps_cancelled', 'maps_resume', 'maps_relaunch')

# Local consistency bounds derived from every verified PR1.3 Maps capture:
# normalized cell residuals stay in [0.796, 1.535] and adjacent-cell median
# deviations stay below 0.132 over the full UTC range. Real saturated pixels
# and sparse limb cells remain governed by the existing mask/chroma checks.
CELL_RESIDUAL_MIN = 0.76
CELL_RESIDUAL_MAX = 1.60
NEIGHBOR_DEVIATION_MAX = 0.22
SATURATION_LEVEL = 250
SATURATION_MODEL_MIN = 200


def _expected_max(baseline, light, factor, cell_x, cell_y, width):
    luma = baseline * light * factor
    cell = ((cell_y // 2) * (width // 2) + cell_x // 2) * 2
    red, green = globe.CHROMA_REF[cell], globe.CHROMA_REF[cell + 1]
    blue = max(0, 63 - red - green)
    total = red + green + blue or 1
    scale = luma * 3 / total
    return min(255, max(0, round(scale * max(red, green, blue))))


def _saturated_area(marked, width, height):
    seen = bytearray(width * height)
    largest = 0
    for start in range(width * height):
        if not marked[start] or seen[start]:
            continue
        stack = [start]
        seen[start] = 1
        area = 0
        while stack:
            index = stack.pop()
            area += 1
            x, y = index % width, index // width
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    other = ny * width + nx
                    if marked[other] and not seen[other]:
                        seen[other] = 1
                        stack.append(other)
        largest = max(largest, area)
    return largest


def check_flow(text):
    require(re.findall(r'^\[OK\] PR1\.3 maps sso rc=0$', text, re.M) == ['[OK] PR1.3 maps sso rc=0'],
            'missing Maps SSO configuration')
    owners = re.findall(r'^OWNER Maps pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Maps owner')
    pid = owners[0]
    require(re.findall(r'^PROCESS Maps /usr/bin/maps pid=([1-9]\d*) QtGui=1 '
                       r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M) == [pid],
            'wrong PR1.3 Maps process')
    require(re.findall(r'^WM maps=(\S+) pid=([1-9]\d*)$', text, re.M) == [('maps', pid)],
            'wrong Maps window owner')
    return dict(maps=int(pid))


def _check_local_lighting(cells, locked):
    factor = 0.5 if locked else 1.0
    normalized = {index: (ratio / factor, count) for index, ratio, count in cells}
    anomalies = set()
    for index, (value, count) in normalized.items():
        if not (CELL_RESIDUAL_MIN <= value <= CELL_RESIDUAL_MAX):
            anomalies.add(index)
            continue
        if count < 32:
            continue
        col = index % globe.GRID_COLS
        row = index // globe.GRID_COLS
        neighbors = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if not dr and not dc:
                    continue
                other = (row + dr) * globe.GRID_COLS + col + dc
                if other in normalized and normalized[other][1] >= 32:
                    neighbors.append(normalized[other][0])
        if len(neighbors) >= 3:
            median = statistics.median(neighbors)
            if median <= 0 or abs(value - median) / median > NEIGHBOR_DEVIATION_MAX:
                anomalies.add(index)
    # Any connected anomalous region is rejected; its grid area is reported.
    seen = set()
    max_area = 0
    for index in anomalies:
        if index in seen:
            continue
        stack = [index]
        seen.add(index)
        area = 0
        while stack:
            item = stack.pop()
            col = item % globe.GRID_COLS
            row = item // globe.GRID_COLS
            bx = col * globe.GRID
            by = row * globe.GRID
            if bx < globe.GLOBE_WIDTH and by < globe.GLOBE_HEIGHT:
                area += min(globe.GRID, globe.GLOBE_WIDTH - bx) * min(globe.GRID, globe.GLOBE_HEIGHT - by)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    other = (row + dr) * globe.GRID_COLS + col + dc
                    if other in anomalies and other not in seen:
                        seen.add(other)
                        stack.append(other)
        max_area = max(max_area, area)
    require(not anomalies, f'localized PR1.3 Maps globe lighting anomaly area={max_area}')


def _globe(rgb, page, label, when, locked):
    require(type(when) is int and 1325376000 <= when <= 2147480000,
            'missing PR1.3 Maps capture time')
    x0, y0, x1, y1 = MAPS_GLOBE
    width, height = x1 - x0, y1 - y0
    masked = bytearray(rgb[36*1440:])
    for y in range(y0, y1):
        offset = (y-36)*1440 + x0*3
        masked[offset:offset+(x1-x0)*3] = bytes((x1-x0)*3)
    require(sha(bytes(masked)) == page, 'wrong PR1.3 Maps view '+label)
    mask = bytearray()
    for y in range(y0, y1):
        for x in range(x0, x1):
            offset = (y*480+x)*3
            pixel = rgb[offset:offset+3]
            mask.append(1 if max(pixel) > 16 else 0)
    require(sha(bytes(mask)) == GLOBE_MASK, 'wrong PR1.3 Maps globe silhouette')

    # Invariant spatial chroma map (2x2 cells) rejects inverted/wrong/
    # displaced textures and channel errors without depending on lighting.
    current = bytearray()
    for by in range(0, height, 2):
        for bx in range(0, width, 2):
            sums = [0, 0, 0]
            count = 0
            for yy in range(by, min(height, by+2)):
                for xx in range(bx, min(width, bx+2)):
                    if not mask[yy*width+xx]:
                        continue
                    offset = ((y0+yy)*480 + x0+xx)*3
                    sums[0] += rgb[offset]
                    sums[1] += rgb[offset+1]
                    sums[2] += rgb[offset+2]
                    count += 1
            if not count:
                current += bytes((255, 255))
            else:
                total = sums[0] + sums[1] + sums[2]
                current += bytes((min(63, round(63*sums[0]/total)),
                                  min(63, round(63*sums[1]/total)))) if total else bytes((0, 0))
    reference = globe.CHROMA_REF
    require(len(current) == len(reference), 'wrong PR1.3 Maps chroma grid')
    differences = []
    for i in range(0, len(reference), 2):
        if reference[i] == 255:
            require(current[i] == 255, 'unexpected PR1.3 Maps globe texture')
            continue
        require(current[i] != 255, 'missing PR1.3 Maps globe texture')
        differences.append(abs(reference[i]-current[i]) +
                           abs(reference[i+1]-current[i+1]))
    require(differences and statistics.mean(differences) <= 0.5 and
            max(differences) <= 4, 'wrong PR1.3 Maps globe texture')

    # Validate the multiplicative day/night illumination at the captured
    # UTC and distinguish the original 50% SSO overlay from normal pages.
    sun = globe.sun_at(when)
    factor = 0.5 if locked else 1.0
    ratios = []
    cells = []
    coverage = []
    saturated_bad = bytearray(width * height)
    saturated_bad_count = 0
    for index, baseline in enumerate(globe.LUMA_REF):
        if not baseline:
            continue
        bx = (index % globe.GRID_COLS) * globe.GRID
        by = (index // globe.GRID_COLS) * globe.GRID
        observed = []
        lights = []
        valid_count = saturated_count = bright_count = 0
        for yy in range(by, min(height, by+globe.GRID)):
            for xx in range(bx, min(width, bx+globe.GRID)):
                if not mask[yy*width+xx]:
                    continue
                light = globe.lighting(xx, yy, sun)
                if light is None:
                    continue
                valid_count += 1
                expected_max = _expected_max(baseline, light, factor, xx, yy, width)
                if expected_max >= SATURATION_MODEL_MIN:
                    bright_count += 1
                offset = ((y0+yy)*480 + x0+xx)*3
                pixel = rgb[offset:offset+3]
                if max(pixel) >= SATURATION_LEVEL:
                    saturated_count += 1
                    if expected_max < SATURATION_MODEL_MIN:
                        saturated_bad[yy*width+xx] = 1
                        saturated_bad_count += 1
                    continue
                observed.append((pixel[0] + pixel[1] + pixel[2]) / 3)
                lights.append(light)
        if valid_count:
            coverage.append((valid_count, saturated_count, bright_count, len(observed)))
        if not observed or not lights:
            continue
        expected = baseline * sum(lights) / len(lights)
        if expected > 1:
            ratio = (sum(observed) / len(observed)) / expected
            ratios.append(ratio)
            cells.append((index, ratio, len(observed)))
    if saturated_bad_count:
        area = _saturated_area(saturated_bad, width, height)
        require(False, f'saturated PR1.3 Maps globe lighting anomaly pixels={saturated_bad_count} '
                       f'area={area}')
    for valid, saturated, bright, observed in coverage:
        require(saturated <= bright,
                'PR1.3 Maps globe saturated coverage exceeds lighting model')
        require(observed >= valid - bright,
                'PR1.3 Maps globe brightness evidence is missing')
        require(observed > 0 or bright == valid,
                'PR1.3 Maps globe brightness evidence is missing')
    require(len(ratios) >= 180, 'incomplete PR1.3 Maps globe lighting')
    _check_local_lighting(cells, locked)
    ratios.sort()
    median = statistics.median(ratios)
    low = ratios[len(ratios)//10]
    high = ratios[len(ratios)*9//10]
    if locked:
        require(0.44 <= median <= 0.56 and low >= 0.36 and high <= 0.66,
                'wrong PR1.3 Maps locked overlay')
    else:
        require(0.88 <= median <= 1.12 and low >= 0.78 and high <= 1.28,
                'wrong PR1.3 Maps globe illumination')


def check_frame(key, rgb, when):
    require(len(rgb) == 480*854*3 and key in MAPS_SHOTS, 'unknown Maps view or wrong resolution')
    require(key in PAGES, 'unknown PR1.3 Maps view '+key)
    _globe(rgb, PAGES[key], key, when, False)


def check_account(rgb):
    require(len(rgb) == 480*854*3, 'wrong Nokia account page size')
    require(sha(rgb[36*1440:]) == ACCOUNT_BODY, 'wrong original Nokia account page')


def check_locked(rgb, when):
    require(len(rgb) == 480*854*3, 'wrong locked Maps page size')
    _globe(rgb, LOCKED_PAGE, 'account-locked', when, True)


def check_clean_flow(text):
    owners = re.findall(r'^OWNER Maps pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing PR1.3 Maps owner')
    pid = owners[0]
    require(re.findall(r'^PROCESS Maps /usr/bin/maps pid='+pid+r' QtGui=1 '
                       r'libQtDeclarative\.so\.4=1 emulation=0$', text, re.M) ==
            [f'PROCESS Maps /usr/bin/maps pid={pid} QtGui=1 libQtDeclarative.so.4=1 emulation=0'],
            'wrong PR1.3 Maps process')
    rows = re.findall(r'^WM maps=(\S+) pid=([1-9]\d*)$', text, re.M)
    require(rows == [(key, pid) for key in CLEAN_SHOTS], 'wrong clean Maps window owner')
    windows = re.findall(r'^X_WINDOW [0-9a-f]+ (maps/Maps|oviplugin/Oviplugin) xy=0,0 '
                         r'wh=854x480 depth=[0-9]+ override=0 class=1$', text, re.M)
    require(windows.count('maps/Maps') >= 1 and windows.count('oviplugin/Oviplugin') >= 1,
            'missing original Maps or Ovi account window')
    return dict(maps=int(pid), account=True)
