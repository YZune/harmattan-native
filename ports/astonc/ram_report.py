# SPDX-License-Identifier: GPL-2.0-only
"""Check sanitized stock observations and one fixed-format USB record offline."""
import json
import re
import struct

import ram
import desktop_report
import usb_identity
from tools.host.checks import require, sha

PAGE = 4096
PAGING = (1 << 43) | (1 << 9) | 1  # MSM paging attached, MDSS group and SMMU driver
ARMED = 1 << 45  # PMK8550 bootloader request read back
FAULT = 1 << 47  # unhandled context fault
ADRENO = ('ASTONC13', 'ASTONC14', 'ASTONC15')
DESKTOP = ('ASTONC10', 'ASTONC11', 'ASTONC12')  # Home, physical edge, isolated replay
BLOCK = 128 * 1024**2  # Candidate block size, checked against every Android memory index.
# Hash of sorted big-endian (address, length, no-map byte) records from both
# 23801 overlays at OnePlusOSS 3825cc10, independently checked on this phone.
FIXED_23801 = 'd73a017c6c24b389704fb3048e0bc22d922066fe222b0e350130e1c57c8874e0'
PANEL = ('unknown', 'AA551', 'VTDR6130')
# Each surveyed Android build is paired with the slot and DTBO index from that session.
STOCK = {
    'PJE110_16.0.5.1301(CN01)': dict(android='16', slot='_a', dtbo_indices='5'),
    'PJE110_17.0.1.200(CN01)': dict(android='17', slot='_b', dtbo_indices='8'),
}
SLOTS = (
    dict(current='a', successful=('yes', 'no'), unbootable=('no', 'no'), retry=('7', '7')),
    dict(current='b', successful=('yes', 'yes'), unbootable=('yes', 'no'), retry=('7', ('6', '7'))),
)


def pairs(data):
    require(len(data) % 16 == 0, 'incomplete address or size')
    regions = list(struct.iter_unpack('>QQ', data))
    require(all(a + n < 2**64 for a, n in regions), 'address overflow')
    return regions


def banks(reg):
    ranges = []
    for base, length in pairs(reg):
        if not length:
            continue
        require((base | length) % PAGE == 0, 'unaligned RAM')
        if ranges:
            first, end = ranges[-1]
            require(end <= base, 'overlapping or unordered RAM')
            if end == base:
                ranges[-1] = first, base+length
                continue
        ranges.append((base, base+length))
    require(bool(ranges), 'empty memory layout')
    return ranges


def geometry(reg):
    ranges = banks(reg)
    indices = set()
    for start, end in ranges:
        require(end <= 64 * 1024**3, 'unexpected high RAM address')
        indices.update(range(start//BLOCK, (end-1)//BLOCK+1))
    return dict(start_pfn=ranges[0][0]//PAGE, spanned=(ranges[-1][1]-ranges[0][0])//PAGE,
                present=sum(b-a for a, b in ranges)//PAGE, blocks=sorted(indices))


def stock(summary, tree):
    require(isinstance(summary, dict), 'missing Android observations')
    build = summary.get('build')
    profile = STOCK.get(build) if isinstance(build, str) else None
    require(profile is not None, 'unexpected or missing Android field build')
    expected = dict(android=profile['android'], project='23801', build=build, kernel='5.15.197',
                    slot=profile['slot'], flash_locked='0', vbmeta_state='unlocked', dtb_index='1',
                    dtbo_indices=profile['dtbo_indices'], page_bytes='4096', online_cpus='0-7',
                    aarch32_el0='0-2,5-6', arm32_linker_help='verified', arm64_linker_help='verified',
                    physical_size='1264x2780', dsi_driver='msm-dsi-display', iris_driver='pxlw-iris',
                    iris_support='71', memory=geometry(tree.node('/memory').props['reg']),
                    touch_axes=dict(POSITION_X=[0, 20224], POSITION_Y=[0, 44480], SLOT=[0, 9]),
                    kernel_options=dict(COMPAT='y', COMPAT_BINFMT_ELF='y', KUSER_HELPERS='y',
                                        SYSVIPC='n', DEVTMPFS='n', RD_XZ='n'))
    for key, value in expected.items():
        require(summary.get(key) == value, 'unexpected or missing Android field '+key)
    level = summary.get('battery_percent')
    require(isinstance(level, str) and re.fullmatch(r'[5-9][0-9]|100', level), 'battery check failed')


def power(info):
    require(info.get('health') == 2 and info.get('status') in (2, 4, 5)
            and type(info.get('level')) is int and 50 <= info['level'] <= 100
            and type(info.get('temperature')) is int and 100 < info['temperature'] < 395,
            'unexpected power or temperature observation')


def bootloader(values, image_bytes):
    """Validate the two recorded stock Fastboot states, including the restored Android 17 one."""
    expected = {'product': 'kalama', 'is-userspace': 'no', 'unlocked': 'yes',
                'snapshot-update-status': 'none', 'battery-soc-ok': 'yes',
                'slot-count': '2', 'max-download-size': '805306368'}
    kib = dict(boot=192*1024, init_boot=8*1024, vendor_boot=192*1024,
               dtbo=24*1024, recovery=100*1024, vbmeta=64)
    for slot in ('a', 'b'):
        for name, count in kib.items():
            expected['partition-size:'+name+'_'+slot] = '0x%X' % (count * 1024)
    for key, value in expected.items():
        require(values.get(key) == value, 'unexpected bootloader field '+key)
    def slot_state(state):
        allowed = {
            'current-slot': state['current'],
            'slot-successful:a': state['successful'][0],
            'slot-successful:b': state['successful'][1],
            'slot-unbootable:a': state['unbootable'][0],
            'slot-unbootable:b': state['unbootable'][1],
            'slot-retry-count:a': state['retry'][0],
            'slot-retry-count:b': state['retry'][1],
        }
        return all(values.get(k) in ((v,) if isinstance(v, str) else v)
                   for k, v in allowed.items())
    require(any(slot_state(state) for state in SLOTS), 'unexpected bootloader slot state')
    voltage = values.get('battery-voltage')
    require(isinstance(voltage, str) and re.fullmatch('[0-9]{4}', voltage)
            and 7000 <= int(voltage) <= 9000, 'check dual-cell battery')
    require(0 < image_bytes <= ram.ram_image.LIMIT < int(expected['max-download-size']),
            'bad download size')


def boot_observation(loader, image_bytes, *, before=None, stock=None):
    """Require fresh, repeated slot reads, including on a Fastboot return."""
    values = loader.get('values')
    require(isinstance(values, dict), 'missing bootloader fields')
    bootloader(values, image_bytes)
    slots = {k: v for k, v in values.items() if k == 'current-slot' or k.startswith('slot-')}
    require(loader.get('confirmed_ab') == slots, 'inconsistent A/B observations')
    if stock is not None:
        require(isinstance(stock, dict) and stock.get('slot') in ('_a', '_b')
                and values.get('current-slot') == stock['slot'][1:],
                'Android and Fastboot slots differ')
    if before is not None:
        require(before.keys() == values.keys() and
                all(values[k] == before[k] for k in before if k != 'battery-voltage'),
                'bootloader observations changed')
    return values


def session_identity(source):
    require(isinstance(source, dict) and source.get('mode') in ('android', 'bootloader')
            and source.get('same_usb') is True, 'missing session identity check')


def qt_summary(text):
    match = re.fullmatch(r'P([0-5]) T(0|[1-9]\d{0,3}) X(0|[1-9]\d{0,3})', text, re.ASCII)
    require(match, 'malformed PR1.3 report')
    steps, elapsed, error = map(int, match.groups())
    require((steps == 5 and 90 <= elapsed <= 5000 and error == 0)
            or (steps < 5 and elapsed == 0 and 0 < error <= 1104), 'inconsistent PR1.3 report')
    return dict(steps=steps, elapsed_ms=elapsed, error=error)


def touch_summary(text):
    """Check the S3910, translated mtev reports and spontaneous Qt delivery."""
    number = r'(0|[1-9][0-9]{0,3})'
    pattern = (r'U(10|[0-9]) F([0-9a-f]{4}) R#\.# A#\.#\.# Q#\.#\.# C#\.#').replace('#', number)
    extra = {}
    if ' I' in text:
        text, value = text.split(' I', 1)
        require(re.fullmatch(r'-|0|[1-9][0-9]{0,9}', value), 'malformed S3910 IRQ count')
        extra['interrupts'] = None if value == '-' else int(value)
    match = re.fullmatch(pattern, text, re.ASCII)
    require(match, 'malformed touch report')
    stage, flags = int(match[1]), int(match[2], 16)
    reports, peak, down, moves, up, presses, motion, releases, error, travel = map(int, match.groups()[2:])
    # The first four steps identify the SPI client, bind the driver, open
    # evdev and check the device and its axes. Each completed check adds a bit.
    early_flags = ((0,), (0,), (1, 3), (7,), (15, 31))
    expected = early_flags[stage] if stage < len(early_flags) else (63,)
    require(flags in expected, 'unexpected SPI or evdev state')
    require(0 <= peak <= 6 and reports <= 8192 and error <= 853 and travel <= 853
            and down + moves + up <= 8192 and presses + motion + releases <= 8192
            and 0 <= down - up <= 1 and 0 <= presses - releases <= 1
            and down + up <= reports and down + moves + up <= 2*reports,
            'invalid contact or motion counts')
    empty = not any((reports, peak, down, moves, up, presses, motion, releases, error, travel))
    if stage <= 4 or stage == 8:
        require(empty, 'touch events without a ready sensor')
    if stage == 9:
        require(reports, 'no physical reports')
    passed = (reports > 0 and peak >= 1 and down == up == presses == releases > 0
              and moves > 0 and motion > 0 and error <= 1 and travel >= 24)
    if extra:
        irqs = extra['interrupts']
        require(irqs is None or stage >= 8 and irqs < 2**32, 'unexpected S3910 IRQ delta')
        passed &= bool(irqs)
    require(stage != 10 or passed, 'incomplete or mismatched Qt delivery')
    return dict(stage=stage, flags=flags, reports=reports, peak=peak,
                forwarded=[down, moves, up], qt=[presses, motion, releases],
                error=error, travel=travel, **extra)


def touch_fields(stats):
    def counts(key):
        return '.'.join(map(str, stats[key]))

    fields = [f"U{stats['stage']}", f"F{stats['flags']:04x}", f"R{stats['reports']}.{stats['peak']}",
              'A'+counts('forwarded'), 'Q'+counts('qt'), f"C{stats['error']}.{stats['travel']}"]
    if 'interrupts' in stats:
        irqs = stats['interrupts']
        fields.append('I-' if irqs is None else 'I'+str(irqs))
    return fields


def refresh_summary(text):
    """The sender counts only completed, active pages with matching pixels."""
    number = r'(0|[1-9][0-9]{0,5})'
    match = re.fullmatch(r'V#\.# R#\.#\.# J#\.#'.replace('#', number), text, re.ASCII)
    require(match, 'malformed continuous refresh report')
    stage, error, frames, longest, breaks, elapsed, gap = map(int, match.groups())
    require(stage in (0, 1, 2, 3, 5, 6, 7, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20)
            and 0 <= error <= 4095 and (error == 0) == (stage in (0, 20))
            and longest <= frames <= 4096 and breaks <= frames
            and bool(longest) == bool(frames)
            and (stage or not frames) and (frames >= 2 or not (elapsed or gap)),
            'inconsistent scanout counters')
    if stage == 20:
        require(frames == longest >= 106 and breaks == 0 and 0 < gap <= 160
                and 72 <= elapsed // (frames - 1) <= 88,
                'missing, reordered or mistimed active pages')
    return dict(stage=stage, error=error, frames=frames, longest=longest,
                breaks=breaks, elapsed_ms=elapsed, max_gap_ms=gap)


def refresh_fields(stats):
    return [f"V{stats['stage']}.{stats['error']}",
            f"R{stats['frames']}.{stats['longest']}.{stats['breaks']}",
            f"J{stats['elapsed_ms']}.{stats['max_gap_ms']}"]


def gui_summary(text):
    match = re.fullmatch(r'G(10|[0-9]) Y([a-f0-9]{16})', text, re.ASCII)
    require(match, 'malformed QtGui report')
    stage, pixels = int(match[1]), match[2]
    require(pixels == ('d2711b15f6fe1ed1' if stage == 10 else '0000000000000000'),
            'wrong Xorg root pixels')
    return dict(stage=stage, rgb32_fnv1a=pixels)


def display_summary(text):
    match = re.fullmatch(r'D(10|[0-9]) E(0|[1-9]\d{0,3}) K([0-9a-f]{4})(?: B([0-9a-f]{16}))?',
                         text, re.ASCII)
    require(match, 'malformed display report')
    stage, error = map(int, match.groups()[:2])
    flags = int(match[3], 16)
    require((stage == 0 and error == 1000 and flags == 0)
            or (1 <= stage <= 9 and 1 <= error <= 4095)
            or (stage == 10 and error == 0), 'inconsistent display report')
    result = dict(stage=stage, error=error, flags=flags)
    if match[4]:
        result['detail'] = int(match[4], 16)
        require(stage != 0 or not result['detail'], 'unexpected display probe before PR1.3')
    return result


def display_ok(record):
    # CRTC readback, default backlight request, complete kernel log scan,
    # 60 Hz sequence and no display errors. Visibility needs a human.
    return (record['stage'] == 10 and record['error'] == 0 and record['flags'] == 0xff
            and ('detail' not in record or record['detail'] & (PAGING | FAULT) == PAGING))


def report(line, tag, tree):
    require(isinstance(line, str) and len(line) <= 6144 and line.isascii() and
            isinstance(tag, str) and re.fullmatch('[0-9a-f]{16}', tag), 'bad record or tag')
    fields = line.split(' ')
    touch = fields[0] in ('ASTONC7', 'ASTONC8')
    refresh = fields[0] == 'ASTONC9'
    desktop = fields[0] in DESKTOP + ADRENO
    xorg = refresh or touch or desktop or fields[0] == 'ASTONC6'
    panel = xorg or fields[0] in ('ASTONC4', 'ASTONC5')
    retail = panel or fields[0] == 'ASTONC3'
    require(len(fields) == {'ASTONC2': 14, 'ASTONC3': 17, 'ASTONC4': 20, 'ASTONC5': 21,
                            'ASTONC6': 23, 'ASTONC7': 29, 'ASTONC8': 30, 'ASTONC9': 26,
                            **dict.fromkeys(DESKTOP + ADRENO, 29)}.get(fields[0])
            and fields[1:3] == [tag, ram.REV] and fields[-1] == 'END', 'unexpected run or release')
    extras = dict(pr13=qt_summary(' '.join(fields[13:16]))) if retail else {}
    pages, cpus, mask, elf, ipc = fields[3:8]
    require(pages in ('4096', '16384', '65536') and elf in ('0', '1') and ipc in ('0', '1')
            and all(re.fullmatch(r'[0-7,-]{1,30}|unknown', s) for s in (cpus, mask)),
            'unexpected runtime fields')
    require(all(re.fullmatch('(?:[a-f0-9]{2})+', s) for s in fields[8:12])
            and re.fullmatch('(?:[a-f0-9]{2})+|-', fields[12]), 'invalid diagnostic hex')
    info, flags, reserved, memory = (bytes.fromhex(s) for s in fields[8:12])
    header = b'' if fields[12] == '-' else bytes.fromhex(fields[12])
    require(len(info) == 8 and info[0] == 2, 'unknown handoff version')
    _, count, additional, headers, cmd, route, link, timing = info
    require(34 <= count <= 96 and len(flags) == count and len(reserved) == 16*count
            and set(flags) <= {0, 1} and len(header) == 16*headers and headers <= 32
            and max(cmd, route) < len(PANEL) and len(memory) <= 512 and max(link, timing) <= 1,
            'invalid reservation or panel data')
    require(banks(memory) == banks(tree.node('/memory').props['reg']), 'RAM mismatch')
    protected = {n.props.get('reg') for n in tree.node('/reserved-memory').children.values()
                 if n.enabled and 'no-map' in n.props}
    fixed = pairs(reserved)
    require(all(n for _, n in fixed+pairs(header)), 'empty live reservation')
    require(len({struct.pack('>QQ', *p) for p in fixed} - protected) == additional,
            'inconsistent protection count')
    passed = (pages, cpus, mask, elf, ipc) == ('4096', '0-7', '0-2,5-6', '1', '1')
    if retail:
        passed &= extras["pr13"]["steps"] == 5
    if xorg:
        extras['xorg'] = gui_summary(' '.join(fields[20:22]))
        require(passed or extras['xorg']['stage'] == 0, 'Xorg before ABI checks')
        passed &= extras['xorg']['stage'] == 10
    if panel:
        display = display_summary(' '.join(fields[16:20 if xorg else -1]))
        require(info == bytes([2, 43, 19, 0, 1, 1, 1, 1]) and len(memory) == 8*16
                and (display['stage'] != 0) == passed, 'display prerequisites disagree')
        extras['display'] = display
        passed &= display_ok(display)
    if refresh:
        extras['refresh'] = refresh_summary(' '.join(fields[22:-1]))
        require((extras['refresh']['stage'] != 0) == passed, 'flips before display')
        passed &= extras['refresh']['stage'] == 20
    if desktop:
        modes = ADRENO if fields[0] in ADRENO else DESKTOP
        if modes == ADRENO:
            extras['renderer'] = 'FD740'
        stats = desktop_report.summary(' '.join(fields[22:-1]))
        require((stats['stage'] >= 2) == passed and stats['swipe'] == modes.index(fields[0])
                and (stats['stage'] != 1 or not extras['xorg']['stage']), 'desktop prerequisites disagree')
        extras['desktop'] = stats
        passed &= stats['stage'] == 20
    if touch:
        extras['touch'] = touch_summary(' '.join(fields[22:-1]))
        require((extras['touch']['stage'] != 0) == passed, 'physical input before display')
        passed &= extras['touch']['stage'] == 10
    return dict(**extras, release=ram.REV, page_bytes=int(pages), online_cpus=cpus, aarch32_el0=mask,
                arm64_to_armv7=elf == '1', sysvipc=ipc == '1', passed=passed,
                ram=pairs(memory), fixed=fixed, no_map=list(flags), additional=additional,
                header=pairs(header), panel_argument=PANEL[cmd], iris_default=PANEL[route],
                iris_aa551_link=bool(link), aa551_dsc_timing=bool(timing))


def descriptor(name):
    """Decode a status summary, formerly carried by the variable product string."""
    desktop = touch = refresh = None
    if isinstance(name, str) and ' Z' in name:
        name, data = name.split(' Z', 1)
        desktop = desktop_report.summary('Z'+data)
    if isinstance(name, str) and ' V' in name:
        name, data = name.split(' V', 1)
        refresh = refresh_summary('V'+data)
    if isinstance(name, str) and ' U' in name:
        name, data = name.split(' U', 1)
        touch = touch_summary('U'+data)
    match = re.fullmatch(
        r'Ace3 RAM 7\.3\.9 (OK|CHECK) F([1-9]\d?) N(0|[1-9]\d?) H(0|[1-9]\d?) '
        r'DSI-(unknown|AA551|VTDR6130) Iris-(unknown|AA551|VTDR6130) Link([01]) Mode([01])'
        r'(?: (P[0-5] T[0-9]{1,4} X[0-9]{1,4})'
        r'(?: (D\d{1,2} E\d{1,4} K[0-9a-f]{4}(?: B[0-9a-f]{16})?)'
        r'(?: (G\d{1,2} Y[0-9a-f]{16}))?)?)?',
        name, re.ASCII) if isinstance(name, str) else None
    require(match, 'unexpected Ace 3 USB summary')
    status, fixed, added, headers, cmd, route, link, mode, qt, display, gui = match.groups()
    extras = dict(pr13=qt_summary(qt)) if qt else {}
    if desktop:
        require(gui and not touch and not refresh, 'invalid desktop profile')
        extras['desktop'] = desktop
    if refresh:
        require(gui and not touch, 'invalid movie profile')
        extras['refresh'] = refresh
    if touch:
        require(gui, 'touch without a GUI')
        extras['touch'] = touch
    if display:
        extras['display'] = display_summary(display)
        if gui:
            extras['xorg'] = gui_summary(gui)
            require('detail' in extras['display'] and
                    (extras['display']['stage'] != 0) == (extras['xorg']['stage'] == 10),
                    'unexpected display gate for Xorg')
        require((fixed, added, headers, cmd, route, link, mode) == ('43', '19', '0', 'AA551', 'AA551', '1', '1')
                and (not touch or (touch['stage'] != 0) == display_ok(extras['display']))
                and (not refresh or (refresh['stage'] != 0) == display_ok(extras['display']))
                and (not desktop or (desktop['stage'] >= 2) == display_ok(extras['display']))
                and (status == 'OK') == (display_ok(extras['display']) and
                                         (not desktop or desktop['stage'] == 20) and
                                         (not refresh or refresh['stage'] == 20) and
                                         (not touch or touch['stage'] == 10))
                and (not extras['display']['stage'] or extras['pr13']['steps'] == 5),
                'wrong AA551 summary or prerequisites')
    require(34 <= int(fixed) <= 96 and int(added) <= int(fixed) and int(headers) <= 32,
            'bad reservation summary')
    return dict(**extras, passed=status == 'OK', count=int(fixed), additional=int(added),
                header_count=int(headers), panel_argument=cmd, iris_default=route,
                iris_aa551_link=link == '1', aa551_dsc_timing=mode == '1')


def check_descriptor(name, record):
    expected = descriptor(name)
    details = record | dict(count=len(record['fixed']), header_count=len(record['header']))
    require(all((k in record) == (k in expected) for k in ('pr13', 'display', 'xorg', 'touch', 'refresh', 'desktop')) and
            all(details.get(k) == v for k, v in expected.items()), 'USB reports disagree')


def mac_acm(devices, serial, location):
    """Inspect an IOService snapshot. Never select a tty by name alone."""
    stable = isinstance(serial, str) and re.fullmatch(usb_identity.SERIAL, serial)
    require(isinstance(serial, str) and (stable or re.fullmatch(r'[0-9a-f]{16}', serial))
            and type(location) is int and location > 0, 'missing USB identity')
    # IOUSBHostDevice roots also include hubs. Descend only into the matched device.
    matches = [node for node in devices if node.get('USB Serial Number') == serial]
    require(len(matches) <= 1, 'ambiguous Ace 3 USB attachment')
    if not matches:
        return None, None
    dev, = matches
    require(dev.get('locationID') == location and dev.get('idVendor') == 0x1d6b
            and dev.get('idProduct') == 0x0104, 'unexpected USB path or gadget')
    # The CDC driver shortened "USB Product Name" to 31 characters on the Mac.
    # kUSBProductString retained the full status both before and after attachment.
    name = dev.get('kUSBProductString') or dev.get('USB Product Name')
    if stable:
        require(name == usb_identity.PRODUCT and all(
            dev.get(k, name) == name for k in ('kUSBProductString', 'USB Product Name')),
            'unexpected Ace 3 accessory')
    else:
        descriptor(name)
    ports = []

    def visit(node, interface=None):
        kind = node.get('IOObjectClass')
        if kind == 'IOUSBHostInterface':
            interface = node.get('bInterfaceNumber')
        if 'IOCalloutDevice' in node:
            path = node['IOCalloutDevice']
            require(type(interface) is int and interface in (0, 1) and isinstance(path, str)
                    and re.fullmatch(r'/dev/cu\.usbmodem[A-Za-z0-9._-]{1,48}', path),
                    'unexpected ACM interface or device')
            ports.append(path)
        for child in node.get('IORegistryEntryChildren', []):
            require(child.get('IOObjectClass') != 'IOUSBHostDevice', 'nested USB device')
            visit(child, interface)

    visit(dev)
    require(len(ports) <= 1, 'ambiguous ACM interface')
    return name, ports[0] if ports else None


def frame(status, line, tag, tree):
    """Bind both parts to this image even when the USB identity is reused."""
    prefix = f'ASTONC-STATUS {tag} '
    limit = 640 if isinstance(line, str) and line.partition(' ')[0] in DESKTOP + ADRENO else 256
    require(isinstance(status, str) and len(status) <= limit and status.startswith(prefix),
            'missing or stale RAM status')
    summary = status[len(prefix):]
    decoded = report(line, tag, tree)
    check_descriptor(summary, decoded)
    return decoded | dict(summary=summary, sha256=sha((status+'\n'+line).encode('ascii')))


class Frames:
    """The serial stream can start mid-line. Require two complete matching pairs."""
    def __init__(self, tag, tree, resync=False):
        self.tag, self.tree = tag, tree
        self.resync = resync
        self.pending = b''
        self.status = self.first = None

    def feed(self, block):
        self.pending += block
        while b'\n' in self.pending:
            row, self.pending = self.pending.split(b'\n', 1)
            row = row.removesuffix(b'\r')
            require(len(row) <= 6144, 'oversized USB line')
            if self.status is None:
                if row.startswith(b'ASTONC-STATUS '):
                    try:
                        self.status = row.decode('ascii')
                    except UnicodeDecodeError:
                        if not self.resync or self.first is not None:
                            raise ValueError('invalid RAM status') from None
                elif row and self.first is not None:
                    raise ValueError('missing RAM status')
                continue
            if self.resync and self.first is None and row.startswith(b'ASTONC-STATUS '):
                # Opening the tty can clip an in-flight report. Start over
                # instead of binding the next report to the broken line.
                try:
                    self.status = row.decode('ascii')
                except UnicodeDecodeError:
                    self.status = None
                continue
            try:
                current = frame(self.status, row.decode('ascii'), self.tag, self.tree)
            except (UnicodeDecodeError, ValueError):
                if not self.resync or self.first is not None:
                    raise
                self.status = None
                continue
            self.status = None
            if self.first is not None:
                require(self.first == current, 'conflicting USB reports')
                return current | dict(matches=2)
            self.first = current
        require(len(self.pending) <= 6145, 'unframed USB data')
        return None


def receipt(saved, name, tag, tree):
    """Reconstruct the wire bytes for a digest check without storing raw USB traffic."""
    require(isinstance(saved, dict) and type(saved.get('matches')) is int and saved['matches'] == 2,
            'expected two matching reports')

    def packed(key):
        return b''.join(struct.pack('>QQ', start, length) for start, length in saved[key])

    try:
        bits = [saved[k] for k in ('arm64_to_armv7', 'sysvipc', 'iris_aa551_link', 'aa551_dsc_timing')]
        require(all(type(v) is bool for v in bits), 'invalid test results')
        fixed = packed('fixed')
        memory = packed('ram')
        header = packed('header')
        info = bytes([2, len(saved['fixed']), saved['additional'], len(saved['header']),
                      PANEL.index(saved['panel_argument']), PANEL.index(saved['iris_default']),
                      *bits[2:]])
        flags = saved['no_map']
        require(isinstance(flags, list) and len(flags) <= 96, 'bad reservation flags')
        suffix = []
        if 'pr13' in saved:
            qt = saved['pr13']
            suffix = ['P'+str(qt['steps']), 'T'+str(qt['elapsed_ms']), 'X'+str(qt['error'])]
        version = 'ASTONC3' if suffix else 'ASTONC2'
        if 'display' in saved:
            display = saved['display']
            suffix.extend(['D'+str(display['stage']), 'E'+str(display['error']), f"K{display['flags']:04x}"])
            version = 'ASTONC4'
            if 'detail' in display:
                version = 'ASTONC5'
                suffix.append(f"B{display['detail']:016x}")
        if 'xorg' in saved:
            version = 'ASTONC6'
            gui = saved['xorg']
            suffix.extend(['G'+str(gui['stage']), 'Y'+gui['rgb32_fnv1a']])
        if 'refresh' in saved:
            version = 'ASTONC9'
            suffix.extend(refresh_fields(saved['refresh']))
        if 'desktop' in saved:
            mode = saved['desktop']['swipe']
            require(type(mode) is int and 0 <= mode < len(DESKTOP), 'invalid desktop mode')
            version = (ADRENO if saved.get('renderer') == 'FD740' else DESKTOP)[mode]
            suffix.extend(desktop_report.fields(saved['desktop']))
        if 'touch' in saved:
            version = 'ASTONC8' if 'interrupts' in saved['touch'] else 'ASTONC7'
            suffix.extend(touch_fields(saved['touch']))
        line = ' '.join((version, tag, saved['release'], str(saved['page_bytes']),
                         saved['online_cpus'], saved['aarch32_el0'], str(int(bits[0])),
                         str(int(bits[1])), info.hex(), bytes(flags).hex(), fixed.hex(),
                         memory.hex(), header.hex() or '-', *suffix, 'END'))
        if name == usb_identity.PRODUCT:
            status = 'ASTONC-STATUS '+tag+' '+saved['summary']
            decoded = frame(status, line, tag, tree)
            expected = decoded.copy() | dict(matches=2)
            del decoded['summary'], decoded['sha256']
        else:
            decoded = report(line, tag, tree)
            check_descriptor(name, decoded)
            expected = decoded | dict(matches=2, sha256=sha(line.encode('ascii')))
        require(json.dumps(expected, sort_keys=True) == json.dumps(saved, sort_keys=True),
                'unexpected saved report fields')
    except (KeyError, TypeError, OverflowError, UnicodeError, struct.error):
        raise ValueError('invalid saved USB record') from None
    return decoded


def check_board_record(record, tree):
    """Compare against the observed 12 GB board and both public 23801 examples."""
    rows = sorted(struct.pack('>QQB', a, n, flag)
                  for (a, n), flag in zip(record['fixed'], record['no_map'], strict=True))
    require(len(rows) == 43 and sha(b''.join(rows)) == FIXED_23801
            and record['additional'] == 19 and not record['header'],
            'the fixed reservations differ from the tested 23801 board')
    memory = b''.join(struct.pack('>QQ', a, n) for a, n in record['ram'])
    require(memory == tree.node('/memory').props['reg'], 'different RAM tuples')
    require(record['panel_argument'] == record['iris_default'] == 'AA551'
            and record['iris_aa551_link'] and record['aa551_dsc_timing'],
            'unexpected AA551 or Iris selection')
    require(record['passed'], 'runtime self-test failed')
