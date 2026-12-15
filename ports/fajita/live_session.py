# SPDX-License-Identifier: GPL-2.0-only
"""A bounded, authenticated exchange inside the one-use paired USB receiver."""
import hmac
import json
import os
import re
import secrets
import struct
import time

from image import require, sha

import transport_dev

MODES = ('link', 'kernel', 'display', 'driver', 'desk', *transport_dev.MODULES)
DRIVERS = ('driver', 'desk')
TYPES = {2: 'cpu', 3: 'memory', 4: 'backlight', 5: 'driver', 6: 'touch', 7: 'speaker', 8: 'gauge'}
HEADER = struct.Struct('<4s16sBBH32s')
OPEN = re.compile(r'opened=(\w+) nonce=([0-9a-f]{32}) us=(\d+)')
ACK = re.compile(r'ack=(\d+) type=(\d+) bytes=(\d+) first=(\d+) verified=(\d+) done=(\d+) tag=([0-9a-f]{64})')


def kind(target):
    return next(k for k, v in TYPES.items() if v == target)


def stage(tree, build, mode):
    key = secrets.token_bytes(32)
    with (build/'live.key').open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(key)
    tree.file('etc/live-auth', key, 0o400)
    return dict(mode=mode, key=sha(key))


def session_key(build, meta):
    path = build/'live.key'
    info = path.lstat()
    require(path.is_file() and not path.is_symlink() and info.st_uid == os.getuid() and
            info.st_mode & 0o777 == 0o600, 'private live key required')
    key = path.read_bytes()
    require(len(key) == 32 and sha(key) == meta['live_session']['key'], 'wrong live session key')
    return key


def verify_image(tree, meta, build):
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    enabled = 'live_session' in meta
    require((b'LIVE opened=' in init) == (b'/etc/live-auth' in init) ==
            (b'/run/live-done' in bridge) == ('etc/live-auth' in tree.rows) == enabled,
            'unexpected live session')
    modules = enabled and meta['live_session']['mode'] != 'link'
    mode = meta.get('live_session', {}).get('mode')
    device = mode in transport_dev.MODULES
    require((b'/fajita_amp.ko' in init) == (mode == 'speaker'), 'wrong speaker status image')
    require((b'TRANSPORT ' in init) == device, 'unexpected transport receiver')
    for target, name in transport_dev.MODULES.items():
        path = ('/sys/module/'+name.replace('-', '_')+'/parameters/').encode()
        require((path+b'sample' in init) == (path+b'select' in init) == (mode == target),
                'wrong transport owner')
    driver = enabled and meta['live_session']['mode'] in DRIVERS
    desk = driver and meta['live_session']['mode'] == 'desk'
    require((b'DRIVER_DESK paired=1' in init) == (b'DRIVER_PAGE page=' in bridge) ==
            (b'DRIVER_END us=' in bridge) == desk, 'unexpected interactive driver code')
    require((b'DRIVER_REV ' in init) == (b'/sys/module/fajita_ams641rw/parameters/select' in init) ==
            driver and (not driver or meta.get('panel_driver') == 'split'), 'unpaired driver session')
    restart = 'driver_cycle' in meta
    require((b'DRIVER_REV cycle=' in init) == (b'/run/live-modes' in init) ==
            (b'/run/live-modes' in bridge) == restart and
            (not restart or driver and not desk and meta['driver_cycle'] is True), 'mixed driver cycle')
    require((b'/run/live-refresh' in bridge) == (b'/run/live-refresh' in init) ==
            modules and (b'MODULE live=' in init) == (modules and not driver and not device) and
            (b'/run/live-sample' in bridge) == (b'/run/live-sample' in init) == driver, 'mixed live module loader')
    require((b'BACKLIGHT %s=%u start=' in init) == (b'backlight seq=%u us=' in init) == (enabled and meta['live_session']['mode'] == 'display'),
            'unexpected live panel dispatcher')
    if not enabled:
        return
    plan, hw = meta['live_session'], meta.get('hardware') or {}
    if desk:
        require(meta['mode'] == 'panel' and 150 <= hw['seconds'] <= 1800 and
                'trace_version' not in meta and 'probe' not in meta and meta.get('chinese') is True,
                'use an isolated driver desktop')
    else:
        require(meta.get('mode') == 'ui-check' and meta.get('probe') == 'launch' and
                meta.get('trace_version') == 1, 'missing live replay')
    require(set(plan) == {'mode', 'key'} and plan['mode'] in MODES and
            ('LIVE opened='+plan['mode']+' ').encode() in init and
            meta.get('ams641rw') is True and
            hw.get('mcompositor') is True and hw.get('wifi') is False and
            not set(hw).intersection(('resident', 'rom', 'embedded', 'usb_network', 'modem_check')) and
            not set(meta).intersection(('module_trials', 'hot_time', 'performance', 'threads',
                                        'motion_check', 'power_check', 'apps_check', 'desktop_check')) and
            tree.rows['etc/live-auth'].mode == 0o100400 and
            tree.resolve('etc/live-auth') == session_key(build, meta), 'mixed or unpaired live session')


def encode(key, nonce, seq, kind, data, source=bytes(32)):
    require(len(key) == 32 and len(nonce) == 16 and len(source) == 32 and len(data) <= 32768,
            'invalid live input')
    frame = HEADER.pack(b'L6T1', nonce, seq, kind, len(data), source)+data
    return frame+hmac.digest(key, frame, 'sha256')


def decode(mode, key, nonce, seq, raw):
    require(HEADER.size+32 <= len(raw) <= HEADER.size+32768+32, 'invalid live size')
    magic, token, index, kind, n, source = HEADER.unpack_from(raw)
    require(magic == b'L6T1' and token == nonce and index == seq and 1 <= seq <= 9 and
            len(raw) == HEADER.size+n+32 and hmac.compare_digest(raw[-32:], hmac.digest(key, raw[:-32], 'sha256')),
            'stale or changed live packet')
    if mode == 'link':
        require(source == bytes(32) and
                ((seq <= 3 and kind == 1 and n == 8192) or (seq == 4 and not kind and not n)),
                'unexpected live packet type')
    else:
        require(mode in MODES and
                ((not kind and not n and seq > 1 and source == bytes(32)) or
                 (seq <= 8 and kind in TYPES and n >= 1024 and source != bytes(32) and
                  (kind != 4 or mode == 'display') and (kind == 5) == (mode in DRIVERS) and
                  (TYPES[kind] == mode if mode in transport_dev.MODULES else
                   TYPES[kind] not in transport_dev.MODULES))),
                'invalid module type or close')
    return kind, raw[HEADER.size:-32], source


def write_json(path, obj):
    tmp = path.with_suffix('.tmp')
    with tmp.open('x') as stream:
        json.dump(obj, stream, indent=2)
    os.link(tmp, path)
    tmp.unlink()


def clock():
    return time.monotonic_ns() // 1000


class Exchange:
    """The paired receiver is the sole owner of the serial port."""
    def __init__(self, plan, key, out):
        require(plan['mode'] in MODES and sha(key) == plan['key'], 'unpaired live exchange')
        self.key, self.mode, self.out = key, plan['mode'], out
        self.seq = 1
        self.nonce = self.raw = None
        self.closed = False

    def pending(self, report):
        if self.closed or b'\nEarly return:' in report:
            return False
        lines = re.findall(rb'^LIVE (.*)$', report, re.M)
        if not lines:
            return False
        opened = OPEN.fullmatch(lines[0].decode())
        started = (b'\nDCS phase=settled ' if self.mode == 'desk' else b'\nUI_TEST image=6 label=raised ')
        require(opened and opened[1] == self.mode and b'\nPACK result=0\n' in report and
                started in report, 'unexpected live window')
        token = bytes.fromhex(opened[2])
        if not self.nonce:
            self.nonce = token
            write_json(self.out/'window.json', dict(mode=self.mode, token=opened[2], opened=clock()))
        require(token == self.nonce and len(lines) in (self.seq, self.seq+1), 'reordered live exchange')
        if len(lines) == self.seq+1:
            ack = ACK.fullmatch(lines[-1].decode())
            require(ack and self.raw and self.pos == len(self.raw) and int(ack[1]) == self.seq and
                    int(ack[2]) == self.kind and ack[7] == self.raw[-32:].hex(), 'unmatched live receipt')
            write_json(self.out/f'ack-{self.seq}.json', dict(start=self.start, sent=self.sent,
                       received=clock(), receipt=lines[-1].decode()))
            self.closed = self.kind == 0
            self.raw = None
            if self.closed:
                return False
            self.seq += 1
        if self.raw is None:
            if self.mode == 'link':
                data = secrets.token_bytes(8192) if self.seq <= 3 else b''
                self.raw = encode(self.key, self.nonce, self.seq, int(bool(data)), data)
            else:
                request = self.out/f'update-{self.seq}'/'request.bin'
                if not request.exists():
                    return False
                with request.open('rb') as f:
                    self.raw = f.read(HEADER.size+32768+33)
            self.kind, data, source = decode(self.mode, self.key, self.nonce, self.seq, self.raw)
            if self.kind in TYPES:
                import live_update
                live_update.validate(self.out, self.seq, TYPES[self.kind], data, source)
            with (self.out/f'frame-{self.seq}.bin').open('xb') as f:
                f.write(self.raw)
            self.pos = 0
        return self.pos < len(self.raw)

    def write(self, fd):
        if not self.pos:
            self.start = clock()
        n = os.write(fd, memoryview(self.raw)[self.pos:])
        require(n > 0, 'stalled live transfer')
        self.pos += n
        if self.pos == len(self.raw):
            self.sent = clock()


def check(plan, key, session, text, events, restart=False):
    lines = re.findall(r'^LIVE (.*)$', text, re.M)
    opened = lines and OPEN.fullmatch(lines[0])
    require(key and sha(key) == plan['key'] and opened and opened[1] == plan['mode'] and
            3 <= len(lines) <= 10, 'missing live window or close')
    window = json.loads((session/'window.json').read_bytes())
    require(window['token'] == opened[2] and window['mode'] == opened[1], 'wrong live window')
    last, host = int(opened[3]), window['opened']
    desk = plan['mode'] == 'desk'
    if desk:
        import driver_checks
        events, end = driver_checks.desktop(text, last, len(lines)-2)
    else:
        images = [e['us'] for e in events if e['kind'] == 'image']
        require(len(images) == 7 and images[-1] <= last, 'premature live window')
        end = events[-1]['us']
    rows = []
    for i, line in enumerate(lines[1:], 1):
        ack = ACK.fullmatch(line)
        raw = (session/f'frame-{i}.bin').read_bytes()
        kind, data, source = decode(plan['mode'], key, bytes.fromhex(opened[2]), i, raw)
        require(ack and tuple(map(int, ack.groups()[:3])) == (i, kind, len(data)) and
                ack[7] == raw[-32:].hex() and (kind == 0) == (i == len(lines)-1), 'wrong live receipt')
        first, verified, done = map(int, ack.groups()[3:6])
        record = json.loads((session/f'ack-{i}.json').read_bytes())
        require(last < first <= verified <= done < end and
                host <= record['start'] <= record['sent'] < record['received'] and
                record['receipt'] == line, 'wrong live times or receipt')
        if kind:
            rows.append(dict(seq=i, bytes=len(data), verify_us=verified-first,
                             exchange_us=record['received']-record['start']))
        if kind in TYPES:
            import live_update
            target = TYPES[kind]
            revision = live_update.validate(session, i, target, data, source)
            submission = live_update.read(session/f'update-{i}'/'host.json')
            require(host <= submission['start'] <= submission['queued'] <= record['start'] and
                    revision['build_us'] <= submission['queued']-submission['start'], 'unmatched live build time')
            rows[-1].update(target=target, source=source.hex(), module=sha(data),
                            build_us=revision['build_us'], verified=verified, done=done,
                            elapsed_us=record['received']-submission['start'])
        last, host = done, record['received']
    if plan['mode'] in DRIVERS:
        import driver_checks
        import panel_dev
        driver_checks.check(text, panel_dev.check(text, live=True), rows,
                            dict(verified=verified, done=done), events, restart, desk)
    elif plan['mode'] in transport_dev.MODULES:
        import transport_checks
        transport_checks.check(text, rows, dict(verified=verified, done=done), events, plan['mode'])
    elif plan['mode'] != 'link':
        import live_update
        require(any(row['target'] == 'backlight' for row in rows) == (plan['mode'] == 'display'),
                'missing or unexpected display revision')
        live_update.check_modules(session, text, events, rows)
    else:
        require(not re.search(r'^MODULE ', text, re.M), 'unexpected module on link check')
    return rows
